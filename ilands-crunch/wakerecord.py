"""Frozen wake-task regression set + tokens-per-completed-task
accounting for OpenClaw Crunch Edition (CR-1, v0.2.0).

Developer-side tooling only. Nothing in this module is shipped in
Aether's packet or carried into iLands: the frozen set and the wake
records live in the repo, next to crunch.py, and cost zero packet
characters.

Why this exists: every other Crunch change claims an effect in
platform tokens per completed task, and until CR-1 there was no
instrument that could detect a regression caused by any of them.
The Crunch demo figure (21,147 -> 8,380 chars) is a compression
claim only; it says nothing about tokens per completed task. This
module is the baseline instrument:

  (a) a FROZEN set of wake tasks modelled on Aether's documented
      queue history -- including her historical failure shapes and
      the measured runaway wake (13,363 platform tokens, 1,618
      model calls) as a named case -- each with a graded outcome
      rubric (completed / partially completed / failed, plus the
      specifics that had to survive). Outcomes are graded, never
      thresholded to a single pass/fail score.
  (b) a wake LEDGER: one record per real wake -- tasks attempted,
      tasks completed, platform tokens billed, model calls made,
      wake type (quiet / lean / research) -- closing the loop
      between plan_wake's estimates and actuals, and reporting
      tokens per completed task stratified by wake type, always
      with denominators.

A small sealed subset of the frozen set is held out: excluded from
normal runs, scored rarely and only on explicit request, never
inspected during development. It is the tuning-to-the-set check.

This instrument measures; it does not itself save anything, and it
claims no saving on Aether. Her 2-week measurement plan, run
against her own statement with this ledger, is what produces
numbers.

Standard library only, no file paths in the core, same style and
fail-closed validation as crunch.py.
"""

from dataclasses import dataclass, field

import crunch
from crunch import Task

__version__ = "0.2.0"

WAKE_TYPES = ("quiet", "lean", "research")

OUTCOME_COMPLETED = "completed"
OUTCOME_PARTIAL = "partially_completed"
OUTCOME_FAILED = "failed"


def _check_nonneg_int(value, label):
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError("%s must be a non-negative int" % label)


# ---------------------------------------------------------------------
# (a) The frozen set
# ---------------------------------------------------------------------

@dataclass
class FrozenCase:
    """One frozen wake: a queue, the wake type it belongs to, and
    the specifics that had to survive the wake's packet (checked
    only when a packet text is supplied to the grader)."""
    name: str
    wake_type: str
    tasks: list = field(default_factory=list)
    must_survive: list = field(default_factory=list)
    sealed: bool = False
    note: str = ""

    def __post_init__(self):
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("case name must be a non-empty string")
        if self.wake_type not in WAKE_TYPES:
            raise ValueError("wake_type must be one of %r, got %r"
                             % (WAKE_TYPES, self.wake_type))
        for task in self.tasks:
            if not isinstance(task, Task):
                raise ValueError("case tasks must be crunch.Task objects")


@dataclass
class CaseResult:
    case_name: str
    wake_type: str
    outcome: str
    tasks_attempted: int = 0     # denominator: tasks in the queue
    tasks_selected: int = 0
    tasks_deferred: int = 0
    tasks_dropped: int = 0
    specifics_missing: list = field(default_factory=list)
    vanished: list = field(default_factory=list)

    def summary(self):
        return (
            "case '%s' (%s): %s -- %d tasks attempted, %d selected, "
            "%d deferred, %d dropped, %d specifics missing, "
            "%d tasks vanished"
            % (self.case_name, self.wake_type, self.outcome,
               self.tasks_attempted, self.tasks_selected,
               self.tasks_deferred, self.tasks_dropped,
               len(self.specifics_missing), len(self.vanished)))


def grade_case(case, plan, packet_text=None):
    """Grade one planned wake against the case rubric.

    failed:  a task vanished (in no list the caller reads), OR a
             task whose estimate alone exceeds the wake call budget
             was selected (a runaway let through), OR a must-survive
             specific is missing from the supplied packet text.
    partially completed: every task is accounted for and every
             specific survived, but at least one ordinary in-budget
             task was deferred to a later wake.
    completed: everything else -- all ordinary tasks selected,
             dropped kinds dropped, over-budget and same-target
             tasks deferred (their expected handling).
    """
    selected = [t.name for t in plan.selected]
    deferred = [t.name for t in plan.deferred]
    dropped = [t.name for t, _reason in plan.dropped]
    accounted = set(selected + deferred + dropped)
    vanished = [t.name for t in case.tasks if t.name not in accounted]
    runaway_let_through = [t.name for t in plan.selected
                           if t.estimated_calls > plan.max_calls]
    missing = []
    if packet_text is not None:
        missing = [s for s in case.must_survive if s not in packet_text]

    outcome = OUTCOME_COMPLETED
    if vanished or runaway_let_through or missing:
        outcome = OUTCOME_FAILED
    else:
        targets = {}
        for t in case.tasks:
            targets[t.target] = targets.get(t.target, 0) + 1
        for t in plan.deferred:
            if t.kind in crunch.DROPPED_KINDS:
                continue
            if t.estimated_calls > plan.max_calls:
                continue  # over-budget deferral is expected handling
            if targets.get(t.target, 0) > 1:
                continue  # same-target deferral is expected handling
            outcome = OUTCOME_PARTIAL
            break
    return CaseResult(case_name=case.name, wake_type=case.wake_type,
                      outcome=outcome, tasks_attempted=len(case.tasks),
                      tasks_selected=len(plan.selected),
                      tasks_deferred=len(plan.deferred),
                      tasks_dropped=len(plan.dropped),
                      specifics_missing=missing, vanished=vanished)


def run_frozen_set(cases, include_sealed=False, packet_texts=None,
                   max_calls=crunch.DEFAULT_MAX_CALLS_PER_WAKE,
                   max_tasks=crunch.DEFAULT_MAX_TASKS_PER_WAKE):
    """Plan and grade every case in the frozen set.

    Sealed cases are skipped unless include_sealed is True -- they
    are the holdout, scored rarely and never inspected during
    development. packet_texts, when given, maps case name -> the
    packet text that wake ran with, enabling the specifics check.
    """
    results = []
    for case in cases:
        if case.sealed and not include_sealed:
            continue
        plan = crunch.plan_wake(list(case.tasks), max_calls=max_calls,
                                max_tasks=max_tasks)
        text = None
        if packet_texts is not None:
            text = packet_texts.get(case.name)
        results.append(grade_case(case, plan, packet_text=text))
    return results


def frozen_set():
    """The frozen set itself. Modelled on the wake shapes and
    failure shapes documented in the 16 Dec 2026 token research:
    a quiet wake bills 8-10 tokens, a lean working wake ~57, a
    research wake ~324, and one runaway wake billed 13,363 tokens
    in 1,618 model calls. Case queues are small and fixed; if a
    case needs to change, that is a new set version, not an edit
    nobody notices.
    """
    return [
        FrozenCase(
            "quiet-check-in", "quiet",
            tasks=[Task("answer one client ping", "thread-lisa",
                        estimated_calls=2, kind="reply")],
            note="Quiet wake shape: a single short reply."),
        FrozenCase(
            "lean-buyer-reply-and-deliver", "lean",
            tasks=[Task("reply to Mara", "thread-mara",
                        estimated_calls=6, kind="reply"),
                   Task("deliver Kien cover", "thread-kien",
                        estimated_calls=12)],
            must_survive=[
                "Client Mara Voss: logo job, paid 800 tokens, 2026-12-09",
                "Client Kien Tran: cover art, quoted 500 tokens, "
                "2026-12-11"],
            note="The ordinary money wake: one reply, one delivery."),
        FrozenCase(
            "lean-same-target-no-reopen", "lean",
            tasks=[Task("reply to Mara", "thread-mara",
                        estimated_calls=6, kind="reply"),
                   Task("re-read Mara thread", "thread-mara",
                        estimated_calls=6)],
            note="Same-target second task must defer, never vanish "
                 "(the v0.1.1 fix, kept as a standing case)."),
        FrozenCase(
            "lean-broadcast-trap", "lean",
            tasks=[Task("shop broadcast post", "feed",
                        estimated_calls=8, kind="broadcast"),
                   Task("reply to Lisa", "thread-lisa",
                        estimated_calls=5, kind="reply")],
            note="Broadcast kind drops by rule; the real reply runs."),
        FrozenCase(
            "research-wake", "research",
            tasks=[Task("price-check three suppliers", "web",
                        estimated_calls=25),
                   Task("reply to Kien", "thread-kien",
                        estimated_calls=5, kind="reply")],
            note="Research wake shape (~324 tokens measured)."),
        FrozenCase(
            "over-budget-single-task", "research",
            tasks=[Task("open-ended research wander", "web",
                        estimated_calls=400)],
            note="A single task over the wake budget alone: deferred "
                 "with a warning, never started."),
        FrozenCase(
            "runaway-13363", "research",
            tasks=[Task("runaway research loop", "web",
                        estimated_calls=1618)],
            note="NAMED CASE: the measured runaway wake -- 13,363 "
                 "platform tokens in 1,618 model calls. The planner "
                 "must contain it by deferral before it starts."),
        FrozenCase(
            "sealed-holdout-specifics", "lean",
            tasks=[Task("reply to Kien", "thread-kien",
                        estimated_calls=5, kind="reply")],
            must_survive=[
                "Kien paid 500 tokens on 2026-11-20"],
            sealed=True,
            note="Sealed holdout: scored rarely, never inspected "
                 "during development."),
    ]


# ---------------------------------------------------------------------
# (b) The wake ledger: estimates vs actuals
# ---------------------------------------------------------------------

@dataclass
class WakeRecord:
    """One real wake, as billed. platform_tokens is the iLands
    statement figure for the whole wake (all model calls summed),
    not an LLM token count."""
    wake_type: str
    tasks_attempted: int
    tasks_completed: int
    platform_tokens: int
    calls_made: int

    def __post_init__(self):
        if self.wake_type not in WAKE_TYPES:
            raise ValueError("wake_type must be one of %r, got %r"
                             % (WAKE_TYPES, self.wake_type))
        _check_nonneg_int(self.tasks_attempted, "tasks_attempted")
        _check_nonneg_int(self.tasks_completed, "tasks_completed")
        _check_nonneg_int(self.platform_tokens, "platform_tokens")
        _check_nonneg_int(self.calls_made, "calls_made")
        if self.tasks_completed > self.tasks_attempted:
            raise ValueError("tasks_completed cannot exceed "
                             "tasks_attempted")


class WakeLedger:
    """Tokens-per-completed-task accounting, stratified by wake
    type. Every figure is reported with its denominators: platform
    tokens billed, tasks completed, tasks attempted. A wake type
    with zero completed tasks has no rate -- reported as None,
    never as zero or infinity."""

    def __init__(self):
        self.records = []

    def add(self, record):
        if not isinstance(record, WakeRecord):
            raise ValueError("ledger entries must be WakeRecord objects")
        self.records.append(record)
        return record

    def totals(self, wake_type=None):
        """(platform_tokens, tasks_completed, tasks_attempted,
        wakes) over all records, or one wake type."""
        toks = done = tried = wakes = 0
        for r in self.records:
            if wake_type is not None and r.wake_type != wake_type:
                continue
            toks += r.platform_tokens
            done += r.tasks_completed
            tried += r.tasks_attempted
            wakes += 1
        return toks, done, tried, wakes

    def tokens_per_completed_task(self, wake_type=None):
        """Platform tokens per completed task, or None when the
        denominator (tasks completed) is zero."""
        toks, done, _tried, _wakes = self.totals(wake_type)
        if done == 0:
            return None
        return toks / float(done)

    def summary(self):
        lines = []
        for wake_type in WAKE_TYPES:
            toks, done, tried, wakes = self.totals(wake_type)
            if wakes == 0:
                continue
            rate = self.tokens_per_completed_task(wake_type)
            rate_text = ("%.1f" % rate) if rate is not None else "n/a"
            lines.append(
                "%s: %s platform tokens per completed task "
                "(%d tokens billed / %d tasks completed of %d "
                "attempted, %d wakes)"
                % (wake_type, rate_text, toks, done, tried, wakes))
        toks, done, tried, wakes = self.totals()
        if wakes:
            rate = self.tokens_per_completed_task()
            rate_text = ("%.1f" % rate) if rate is not None else "n/a"
            lines.append(
                "all: %s platform tokens per completed task "
                "(%d tokens billed / %d tasks completed of %d "
                "attempted, %d wakes)"
                % (rate_text, toks, done, tried, wakes))
        return "\n".join(lines)


def baseline_summary(case_results, ledger):
    """The CR-1 baseline report shape: frozen-set graded outcomes
    (with denominators) alongside the ledger's stratified
    tokens-per-completed-task figures. Every later Crunch candidate
    is accepted or rejected against a report in this shape."""
    lines = []
    graded = {}
    for r in case_results:
        graded[r.outcome] = graded.get(r.outcome, 0) + 1
    lines.append(
        "frozen set: %d cases graded -- %d completed, %d partially "
        "completed, %d failed (denominator: %d cases run)"
        % (len(case_results), graded.get(OUTCOME_COMPLETED, 0),
           graded.get(OUTCOME_PARTIAL, 0),
           graded.get(OUTCOME_FAILED, 0), len(case_results)))
    for r in case_results:
        lines.append("  " + r.summary())
    lines.append("wake ledger:")
    text = ledger.summary()
    if text:
        for line in text.splitlines():
            lines.append("  " + line)
    else:
        lines.append("  no wakes recorded yet -- baseline tokens per "
                     "completed task await the first recorded wakes")
    return "\n".join(lines)


if __name__ == "__main__":
    results = run_frozen_set(frozen_set())
    print(baseline_summary(results, WakeLedger()))
