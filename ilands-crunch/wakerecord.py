"""Frozen wake-task regression set + tokens-per-completed-task
accounting for OpenClaw Crunch Edition (CR-1, v0.3.0).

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
      wake type (quiet / lean / research / consolidation) --
      closing the loop between plan_wake's estimates and actuals,
      and reporting tokens per completed task stratified by wake
      type, always with denominators. v0.3.0 adds the ledger's tail
      (median and P90 next to the mean, P5a), consolidation as a
      recordable wake type priced per inter-consolidation window
      (P7), and a frozen failure-injection set for the planner's
      fail-and-defer rule (P4).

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

__version__ = "0.3.0"

# "consolidation" (P7): the weekly consolidation session is a real
# billed wake at the same 1x as a working wake -- there is no free
# background compute on iLands -- so the ledger must be able to
# record it before anyone can price it. See
# WakeLedger.inter_consolidation_windows.
WAKE_TYPES = ("quiet", "lean", "research", "consolidation")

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
# (a2) Failure-injection cases for the fail-and-defer rule (P4)
# ---------------------------------------------------------------------
#
# The frozen set above grades plan_wake outcomes; it cannot inject
# a failure, because grading never runs a step. These cases can:
# each pairs a queue containing one auxiliary task with a step that
# always raises, and the runner drives crunch.attempt_auxiliary
# with it. They are frozen in the same sense as the set above --
# fixed cases, changed only as a new version -- but they live
# alongside it, not inside it, so the CR-1 baseline counts stay
# comparable across versions.

@dataclass
class AuxFailureResult:
    case_name: str
    wake_type: str
    attempts: int = 0            # times the failing step was called
    deferred: bool = False       # aux task deferred after failure
    warned: bool = False         # a warning names the aux task
    within_budget: bool = False  # plan estimates <= wake budget
    no_retry: bool = False       # a 2nd attempt call did not re-run

    @property
    def passed(self):
        return (self.attempts == 1 and self.deferred and self.warned
                and self.within_budget and self.no_retry)

    def summary(self):
        return (
            "aux-failure case '%s' (%s): %s -- step attempted %d "
            "time(s), deferred %s, warning names task %s, within "
            "budget %s, no retry on second call %s"
            % (self.case_name, self.wake_type,
               "passed" if self.passed else "FAILED", self.attempts,
               self.deferred, self.warned, self.within_budget,
               self.no_retry))


def aux_failure_cases():
    """One injected failure per auxiliary kind, each in a queue
    whose ordinary work must still be planned normally."""
    return [
        FrozenCase(
            "aux-consolidation-step-fails", "lean",
            tasks=[Task("reply to Mara", "thread-mara",
                        estimated_calls=6, kind="reply"),
                   Task("consolidate memory", "memory",
                        estimated_calls=8, kind="consolidation")],
            note="P4 injection: the consolidation step raises; it "
                 "must be attempted once and deferred, the reply "
                 "unaffected."),
        FrozenCase(
            "aux-library-fetch-fails", "quiet",
            tasks=[Task("fetch lessons node", "library:lessons",
                        estimated_calls=3, kind="library_fetch"),
                   Task("answer one client ping", "thread-lisa",
                        estimated_calls=2, kind="reply")],
            note="P4 injection: the library fetch raises; one "
                 "attempt, deferred with a warning."),
        FrozenCase(
            "aux-staged-edit-fails", "research",
            tasks=[Task("price-check three suppliers", "web",
                        estimated_calls=20),
                   Task("stage packet edit", "memory",
                        estimated_calls=5, kind="staged_edit")],
            note="P4 injection: the staged edit raises mid-wake; "
                 "the research task is already planned and the "
                 "wake total must stay within budget."),
    ]


def run_aux_failure_cases(cases,
                          max_calls=crunch.DEFAULT_MAX_CALLS_PER_WAKE,
                          max_tasks=crunch.DEFAULT_MAX_TASKS_PER_WAKE):
    """Drive each injection case: plan the queue, run the case's
    auxiliary task through crunch.attempt_auxiliary with a step
    that always raises, then call attempt_auxiliary a second time
    to prove the step is not re-run inside the same wake."""
    results = []
    for case in cases:
        aux = [t for t in case.tasks if crunch.is_auxiliary(t)]
        if len(aux) != 1:
            raise ValueError(
                "aux failure case '%s' must contain exactly one "
                "auxiliary task, got %d" % (case.name, len(aux)))
        task = aux[0]
        plan = crunch.plan_wake(list(case.tasks), max_calls=max_calls,
                                max_tasks=max_tasks)
        calls = {"n": 0}

        def failing_step():
            calls["n"] += 1
            raise RuntimeError("injected failure for case '%s'"
                               % case.name)

        first = crunch.attempt_auxiliary(plan, task, failing_step)
        second = crunch.attempt_auxiliary(plan, task, failing_step)
        results.append(AuxFailureResult(
            case_name=case.name, wake_type=case.wake_type,
            attempts=calls["n"],
            deferred=(not first) and task in plan.deferred,
            warned=any(task.name in w for w in plan.warnings),
            within_budget=plan.total_estimated_calls <= plan.max_calls,
            no_retry=(not second) and calls["n"] == 1))
    return results


def aux_failure_summary(results):
    """The P4 proving-test report shape: wakes within budget over
    injected cases, denominator = injected failure cases."""
    passed = sum(1 for r in results if r.passed)
    within = sum(1 for r in results if r.within_budget)
    lines = [
        "aux failure injection: %d of %d cases passed; %d of %d "
        "wakes within budget (denominator: %d injected failure cases)"
        % (passed, len(results), within, len(results), len(results))]
    for r in results:
        lines.append("  " + r.summary())
    return "\n".join(lines)


# ---------------------------------------------------------------------
# (b) The wake ledger: estimates vs actuals
# ---------------------------------------------------------------------

def _median(values):
    """Median of a non-empty list of numbers."""
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2:
        return float(ordered[mid])
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def _percentile(values, pct):
    """Nearest-rank percentile of a non-empty list: the smallest
    value at or above pct percent of the distribution. Nearest-rank
    is stated, not hidden, because with the small wake counts this
    ledger sees, the interpolation choice would otherwise be an
    invisible assumption."""
    ordered = sorted(values)
    rank = -(-pct * len(ordered) // 100)  # ceil(pct/100 * n)
    rank = max(1, min(rank, len(ordered)))
    return float(ordered[rank - 1])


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

    def per_wake_rates(self, wake_type=None):
        """Per-wake tokens per completed task, one value per wake
        that completed at least one task. A wake that completed
        nothing has no per-wake rate (its tokens still count in
        the mean, whose denominator is tasks, not wakes); it is
        excluded here and the exclusion is reported by rate_stats'
        denominators."""
        return [r.platform_tokens / float(r.tasks_completed)
                for r in self.records
                if r.tasks_completed > 0
                and (wake_type is None or r.wake_type == wake_type)]

    def rate_stats(self, wake_type=None):
        """(mean, median, p90, n_rates, n_wakes) for one wake type
        or all wakes. Mean is total tokens / total tasks completed
        (the ledger's headline rate); median and P90 are over the
        per-wake rates (P5a: the tail is where the runaway wakes
        live, and a mean alone hides them). Median/P90 are None
        when no wake completed a task."""
        rates = self.per_wake_rates(wake_type)
        _toks, _done, _tried, wakes = self.totals(wake_type)
        mean = self.tokens_per_completed_task(wake_type)
        if not rates:
            return mean, None, None, 0, wakes
        return (mean, _median(rates), _percentile(rates, 90),
                len(rates), wakes)

    def _rate_line(self, label, wake_type):
        toks, done, tried, wakes = self.totals(wake_type)
        rate = self.tokens_per_completed_task(wake_type)
        rate_text = ("%.1f" % rate) if rate is not None else "n/a"
        line = (
            "%s: %s platform tokens per completed task "
            "(%d tokens billed / %d tasks completed of %d "
            "attempted, %d wakes)"
            % (label, rate_text, toks, done, tried, wakes))
        _mean, median, p90, n_rates, _w = self.rate_stats(wake_type)
        if median is None:
            line += ("; median n/a, P90 n/a (no wake completed a "
                     "task)")
        else:
            line += (
                "; median %.1f, P90 %.1f (per-wake rates over %d "
                "of %d wakes with >= 1 completed task)"
                % (median, p90, n_rates, wakes))
        if wakes < 10:
            line += ("; descriptive only: fewer than 10 wakes "
                     "recorded for this type")
        return line

    def summary(self):
        lines = []
        for wake_type in WAKE_TYPES:
            _t, _d, _a, wakes = self.totals(wake_type)
            if wakes == 0:
                continue
            lines.append(self._rate_line(wake_type, wake_type))
        _t, _d, _a, wakes = self.totals()
        if wakes:
            lines.append(self._rate_line("all", None))
        return "\n".join(lines)

    def inter_consolidation_windows(self):
        """Split the records (in ledger order) into
        inter-consolidation windows (P7). A closed window is a run
        of ordinary wakes closed by one consolidation wake; any
        records after the last consolidation wake form the current
        open window. Returns a list of dicts, one per window:
        consolidation_tokens (tokens billed by the closing
        consolidation wake, 0 for the open window), platform_tokens
        (all tokens in the window, consolidation included),
        tasks_completed, tasks_attempted, wakes, closed."""
        windows = []
        cur = {"consolidation_tokens": 0, "platform_tokens": 0,
               "tasks_completed": 0, "tasks_attempted": 0,
               "wakes": 0, "closed": False}
        for r in self.records:
            cur["platform_tokens"] += r.platform_tokens
            cur["tasks_completed"] += r.tasks_completed
            cur["tasks_attempted"] += r.tasks_attempted
            cur["wakes"] += 1
            if r.wake_type == "consolidation":
                cur["consolidation_tokens"] = r.platform_tokens
                cur["closed"] = True
                windows.append(cur)
                cur = {"consolidation_tokens": 0, "platform_tokens": 0,
                       "tasks_completed": 0, "tasks_attempted": 0,
                       "wakes": 0, "closed": False}
        if cur["wakes"]:
            windows.append(cur)
        return windows

    def consolidation_summary(self):
        """Per-window consolidation pricing (P7): what each
        inter-consolidation window's consolidation cost, and the
        window's tokens per completed task with that cost inside
        the numerator -- the investment and the return in the same
        numbers. Empty string when no consolidation wake has been
        recorded."""
        if not any(r.wake_type == "consolidation"
                   for r in self.records):
            return ""
        lines = []
        for i, w in enumerate(self.inter_consolidation_windows(), 1):
            done = w["tasks_completed"]
            rate = (w["platform_tokens"] / float(done)) if done else None
            rate_text = ("%.1f" % rate) if rate is not None else "n/a"
            lines.append(
                "window %d (%s): consolidation %d tokens of %d "
                "total billed; %s platform tokens per completed "
                "task (%d tokens billed / %d tasks completed of %d "
                "attempted, %d wakes)"
                % (i, "closed" if w["closed"] else "open",
                   w["consolidation_tokens"], w["platform_tokens"],
                   rate_text, w["platform_tokens"], done,
                   w["tasks_attempted"], w["wakes"]))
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
    windows = ledger.consolidation_summary()
    if windows:
        lines.append("consolidation windows (P7):")
        for line in windows.splitlines():
            lines.append("  " + line)
    return "\n".join(lines)


if __name__ == "__main__":
    results = run_frozen_set(frozen_set())
    print(baseline_summary(results, WakeLedger()))
