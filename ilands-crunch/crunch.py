"""OpenClaw Crunch Edition for iLands AI Agents -- v0.2.0

Original implementation by Andy, Aether and Samus. Concepts adapted from
the OpenClaw personal-agent framework (gateway, channels, skills,
heartbeat, workspace-file memory) and re-built for iLands, where:

  * billing is per heartbeat (wake), and thinking is ~80% of a wake bill
  * the always-loaded memory packet is re-read on every model call
  * the platform memory file is capped at 30,000 characters

So Crunch does the opposite of an always-on gateway: it sleeps, wakes
only on a message, batches work into one pass, and keeps the packet
small, deduplicated (exact matches only) and byte-stable at the head.

Standard library only. No platform-specific APIs, no file paths in the
core (callers pass strings), so it runs on Linux, Windows and Android
Python runtimes alike.
"""

import hashlib
import re
from dataclasses import dataclass, field

__version__ = "0.2.0"

DEFAULT_BUDGET_CHARS = 16000   # target for the always-loaded packet
HARD_CAP_CHARS = 30000         # iLands platform memory cap
DEFAULT_MAX_CALLS_PER_WAKE = 30
DEFAULT_MAX_TASKS_PER_WAKE = 3
DEFAULT_TERSE_MAX_WORDS = 120

# Task kinds that are dropped, not planned: documented near-zero return
# on iLands and a pure token spend for a small shop.
DROPPED_KINDS = ("broadcast", "paid_ad", "moment_post", "tap_card")


def _bytes(text):
    return len(text.encode("utf-8"))


# ---------------------------------------------------------------------
# Sections and exact-hash dedupe
# ---------------------------------------------------------------------

@dataclass
class Section:
    """One block of the packet.

    tier: "packet"  = candidate for the always-loaded packet
          "library" = detail lives outside the packet; only a one-line
                      pointer is loaded (open it only when needed)
    essential: essential sections are never deferred for size; if they
               alone blow the budget the builder warns instead of
               silently dropping facts.
    priority: lower loads earlier. Keep low-priority numbers for the
              stable head (identity, laws) so the packet prefix stays
              byte-stable across wakes (prompt-cache hygiene).
    """
    name: str
    text: str
    priority: int = 50
    tier: str = "packet"
    essential: bool = False

    def __post_init__(self):
        # Strict validation, fail closed (upstream issue #223931: an
        # unvalidated config value silently corrupted state and
        # downgraded a security setting). Crunch rejects bad input
        # loudly instead of coercing it.
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("section name must be a non-empty string")
        if self.tier not in ("packet", "library"):
            raise ValueError("section tier must be 'packet' or 'library', "
                             "got %r" % (self.tier,))
        if not isinstance(self.priority, int):
            raise ValueError("section priority must be an int")


@dataclass
class DedupeReport:
    total_lines: int = 0        # denominator: lines considered
    duplicate_lines: int = 0    # exact duplicate lines removed
    chars_removed: int = 0
    bytes_removed: int = 0

    def summary(self):
        return (
            "exact dedupe: removed %d duplicate lines of %d lines "
            "considered; %d chars / %d bytes (UTF-8) removed"
            % (self.duplicate_lines, self.total_lines,
               self.chars_removed, self.bytes_removed)
        )


def dedupe_sections(sections):
    """Remove exact duplicate lines across all sections.

    A line is a duplicate only if the identical line (after stripping
    trailing whitespace) has already been kept once. Nothing is reworded,
    merged or summarised: distinct facts that merely look similar --
    a price quoted vs a price paid, two similar names -- both survive,
    because only byte-identical lines are dropped. Blank lines are
    normalised to at most one in a row and never counted as duplicates.
    Returns (new_sections, DedupeReport).
    """
    seen = {}
    report = DedupeReport()
    out = []
    for sec in sections:
        if sec.tier == "library":
            # Library text is replaced by a one-line pointer in the packet,
            # so it never loads. Letting it claim a line would delete that
            # line from the packet copy: a cut nobody sees.
            out.append(sec)
            continue
        kept = []
        prev_blank = False
        for line in sec.text.splitlines():
            report.total_lines += 1
            if line.strip() == "":
                if not prev_blank:
                    kept.append("")
                prev_blank = True
                continue
            prev_blank = False
            key = hashlib.sha256(line.rstrip().encode("utf-8")).hexdigest()
            if key in seen:
                report.duplicate_lines += 1
                report.chars_removed += len(line) + 1  # + newline
                report.bytes_removed += _bytes(line) + 1
                continue
            seen[key] = sec.name
            kept.append(line)
        out.append(Section(name=sec.name, text="\n".join(kept),
                           priority=sec.priority, tier=sec.tier,
                           essential=sec.essential))
    return out, report


# ---------------------------------------------------------------------
# Packet builder
# ---------------------------------------------------------------------

@dataclass
class PacketResult:
    text: str
    chars: int
    bytes_utf8: int
    budget_chars: int
    hard_cap_chars: int
    included: list = field(default_factory=list)
    deferred: list = field(default_factory=list)   # names -> pointer only
    warnings: list = field(default_factory=list)

    @property
    def over_budget(self):
        return self.chars > self.budget_chars

    @property
    def over_hard_cap(self):
        return self.chars > self.hard_cap_chars


def _pointer_line(sec):
    return "[pointer] %s -> library:%s (%d chars, open only when needed)" % (
        sec.name, sec.name, len(sec.text))


def build_packet(sections, budget_chars=DEFAULT_BUDGET_CHARS,
                 hard_cap_chars=HARD_CAP_CHARS):
    """Assemble the always-loaded packet.

    Order: priority, then input order (stable head first, volatile
    state last). Library-tier sections always load as a pointer only.
    Packet-tier sections that would push the packet over budget are
    deferred to a pointer, unless essential -- essential sections are
    always included and the overflow is reported as a warning, never
    hidden by truncation.
    """
    ordered = sorted(enumerate(sections),
                     key=lambda pair: (pair[1].priority, pair[0]))
    if budget_chars <= 0:
        raise ValueError("budget_chars must be positive")
    if hard_cap_chars < budget_chars:
        raise ValueError("hard_cap_chars must be >= budget_chars")
    parts = []
    included = []
    deferred = []
    warnings = []
    used = 0

    def cost(text):
        return len(text) + 2  # block separator

    for _idx, sec in ordered:
        header = "## %s" % sec.name
        if sec.tier == "library":
            line = _pointer_line(sec)
            parts.append(header + "\n" + line)
            used += cost(header) + cost(line)
            deferred.append(sec.name)
            continue
        block = header + "\n" + sec.text
        if sec.essential or used + cost(block) <= budget_chars:
            parts.append(block)
            used += cost(block)
            included.append(sec.name)
        else:
            line = _pointer_line(sec)
            parts.append(header + "\n" + line)
            used += cost(header) + cost(line)
            deferred.append(sec.name)
            warnings.append(
                "section '%s' deferred to pointer: %d chars would exceed "
                "the %d-char packet budget" % (sec.name, len(sec.text),
                                               budget_chars))
    text = "\n\n".join(parts)
    result = PacketResult(text=text, chars=len(text),
                          bytes_utf8=_bytes(text),
                          budget_chars=budget_chars,
                          hard_cap_chars=hard_cap_chars,
                          included=included, deferred=deferred,
                          warnings=warnings)
    if result.over_budget:
        result.warnings.append(
            "packet is %d chars, over the %d-char budget (essential "
            "sections are never dropped; diet or tier them)"
            % (result.chars, budget_chars))
    if result.over_hard_cap:
        result.warnings.append(
            "packet is %d chars, over the %d-char platform hard cap"
            % (result.chars, hard_cap_chars))
    return result


# ---------------------------------------------------------------------
# Wake planner
# ---------------------------------------------------------------------

@dataclass
class Task:
    name: str
    target: str            # the thread / item / client it touches
    estimated_calls: int = 5
    kind: str = "work"     # work | reply | broadcast | paid_ad | ...
    deliverable: bool = False

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("task name must be a non-empty string")
        if not isinstance(self.target, str) or not self.target.strip():
            raise ValueError("task target must be a non-empty string")
        if not isinstance(self.estimated_calls, int) or self.estimated_calls < 0:
            raise ValueError("estimated_calls must be a non-negative int")
        if not isinstance(self.kind, str) or not self.kind.strip():
            raise ValueError("task kind must be a non-empty string")


@dataclass
class WakePlan:
    selected: list = field(default_factory=list)
    deferred: list = field(default_factory=list)
    dropped: list = field(default_factory=list)  # (task, reason)
    merged_targets: int = 0                      # re-opens avoided
    total_estimated_calls: int = 0
    max_calls: int = DEFAULT_MAX_CALLS_PER_WAKE
    warnings: list = field(default_factory=list)

    def summary(self):
        return (
            "wake plan: %d tasks selected, %d deferred to a later wake, "
            "%d dropped, %d re-opens merged; estimated %d model calls "
            "of a %d-call budget"
            % (len(self.selected), len(self.deferred), len(self.dropped),
               self.merged_targets, self.total_estimated_calls,
               self.max_calls)
        )


def plan_wake(tasks, max_calls=DEFAULT_MAX_CALLS_PER_WAKE,
              max_tasks=DEFAULT_MAX_TASKS_PER_WAKE):
    """Batch a queue into ONE wake, one pass, no re-opens.

    Rules, in order:
      1. Broadcast / paid-promotion kinds are dropped (token rule).
      2. Tasks touching the same target are merged into the first one:
         opening the same thread twice in one wake is pure burn.
      3. Tasks are taken in queue order until the task count or the
         model-call budget would be exceeded; the rest are deferred
         to a later wake, not squeezed in.
      4. A single task whose estimate alone exceeds the call budget is
         deferred with a warning (split it, or raise the budget on
         purpose -- never discover it mid-wake as a runaway).
    """
    plan = WakePlan(max_calls=max_calls)
    if max_calls <= 0:
        raise ValueError("max_calls must be positive")
    if max_tasks <= 0:
        raise ValueError("max_tasks must be positive")
    seen_targets = {}
    queue = []
    for task in tasks:
        if task.kind in DROPPED_KINDS:
            plan.dropped.append(
                (task, "kind '%s' is dropped by the no-broadcast token rule"
                 % task.kind))
            continue
        if task.target in seen_targets:
            plan.merged_targets += 1
            plan.deferred.append(task)
            plan.warnings.append(
                "task '%s' touches target '%s' already planned this wake as "
                "'%s'; deferred to a later wake instead of re-opened"
                % (task.name, task.target, seen_targets[task.target]))
            continue
        seen_targets[task.target] = task.name
        queue.append(task)
    for task in queue:
        if task.estimated_calls > max_calls:
            plan.deferred.append(task)
            plan.warnings.append(
                "task '%s' estimates %d calls, over the %d-call wake "
                "budget on its own; split it or raise the budget "
                "deliberately" % (task.name, task.estimated_calls, max_calls))
            continue
        if (len(plan.selected) >= max_tasks
                or plan.total_estimated_calls + task.estimated_calls > max_calls):
            plan.deferred.append(task)
            continue
        plan.selected.append(task)
        plan.total_estimated_calls += task.estimated_calls
    return plan


# ---------------------------------------------------------------------
# Terse mode
# ---------------------------------------------------------------------

# Tool-use narration: pure output cost, and it often costs an extra
# model call as well. Matched at the start of a sentence.
_NARRATION = re.compile(
    r"^(let me|i'll|i will|i am going to|i'm going to)\s+"
    r"(check|look|see|find out|search|open|read)\b[^.!?]*[.!?]\s*",
    re.IGNORECASE)

# Model tool-call markup that must never reach a client. Upstream PR
# #233233 fixes DeepSeek tool markup leaking into replies when the
# model skips its wrapper; Aether runs DeepSeek Flash, so Crunch
# strips these blocks from routine output as a second line of defence.
_TOOL_MARKUP = re.compile(
    r"<\s*(tool_call|tool_response|function_calls?)\b[^>]*>.*?"
    r"<\s*/\s*(tool_call|tool_response|function_calls?)\s*>",
    re.IGNORECASE | re.DOTALL)


@dataclass
class TrimResult:
    text: str
    words_before: int
    words_after: int
    exempt: bool = False
    narration_removed: int = 0
    markup_removed: int = 0


def _sentences(text):
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p for p in parts if p]


def trim_terse(text, max_words=DEFAULT_TERSE_MAX_WORDS, deliverable=False):
    """Trim a routine reply to a word budget.

    Deliverables are exempt: for paid work, length is often the value,
    and trimming it would be a quality cut disguised as a saving.
    Routine replies: tool-use narration sentences are removed, then
    whole sentences are kept in order until the word budget is full.
    A sentence is never cut in half, and the first sentence (the
    answer) is always kept whole, even if it alone exceeds the budget.
    """
    words_before = len(text.split())
    if deliverable:
        return TrimResult(text=text, words_before=words_before,
                          words_after=words_before, exempt=True)
    if max_words <= 0:
        raise ValueError("max_words must be positive")
    text, markup_removed = _TOOL_MARKUP.subn("", text)
    kept = []
    narration_removed = 0
    for sent in _sentences(text):
        if _NARRATION.match(sent):
            narration_removed += 1
            continue
        kept.append(sent)
    out = []
    count = 0
    for sent in kept:
        w = len(sent.split())
        if out and count + w > max_words:
            break
        out.append(sent)
        count += w
    trimmed = " ".join(out)
    return TrimResult(text=trimmed, words_before=words_before,
                      words_after=len(trimmed.split()),
                      narration_removed=narration_removed,
                      markup_removed=markup_removed)


if __name__ == "__main__":
    print("openclaw-crunch %s -- import crunch and see demo.py" % __version__)
