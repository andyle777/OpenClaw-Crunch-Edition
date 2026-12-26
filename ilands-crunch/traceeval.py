"""Trace-derived eval-task authorship + held-out regression gate
for OpenClaw Crunch Edition (CR-2).

Developer-side tooling only, like wakerecord.py (CR-1). Nothing in
this module is shipped in Aether's packet or carried into iLands:
traces, authored candidates, and gate verdicts live in the repo,
next to crunch.py, and cost zero packet characters.

Why this exists: CR-1's frozen set is hand-modelled on Aether's
documented queue history. That was the right seed, but a hand-kept
set drifts from the failures the planner actually meets. CR-2
imports the harness-optimization loop shape published in NVIDIA's
nemoclaw-community enterprise-assistant example -- collect traces,
analyse the failures, author eval tasks from the failure patterns,
hold out a sealed subset, and gate every proposed change on the
held-out set -- re-implemented in Crunch's own terms (principles
ported, no code copied; the NeMo Compass / Harbor tooling does not
run here and is not needed):

  (a) TRACE MINING. A WakeTrace is one recorded wake as observed:
      the queue it was handed, the disposition the planner gave
      each task (selected / deferred / dropped / vanished), and
      the specifics that went missing from its packet. Mining
      classifies each trace's failures into named patterns --
      runaway-selected, task-vanished, specific-missing,
      ordinary-deferred -- and counts them across traces, always
      with the trace count as denominator.

  (b) EVAL-TASK AUTHORSHIP. A pattern seen in at least
      min_occurrences traces authors one candidate FrozenCase,
      rebuilt from the earliest trace exhibiting it, so the case
      replays a real failure shape through crunch.plan_wake and
      wakerecord.grade_case. Candidates are PROPOSALS: this module
      never edits wakerecord.frozen_set() and never marks a
      candidate adopted. Adoption is a developer decision, taken
      with the candidate's provenance (pattern, occurrence count,
      source trace) in front of them -- the same propose-then-
      approve split the tutorial's loop ends in.

  (c) HELD-OUT REGRESSION GATE. A proposed Crunch change is
      accepted only when (i) no dev-set case grades worse than
      its baseline outcome, and (ii) the sealed held-out subset,
      scored on both sides of the change, shows no regression
      either. The gate compares graded outcomes case by case; it
      never averages them into a single score, because a mean
      would let a held-out regression hide behind dev-set gains.
      The gate is the adoption step for CR-2 candidates and for
      any later Crunch candidate alike.

This module measures and proposes; it changes no planner behaviour
and claims no saving on Aether.

Standard library only, same fail-closed validation style as
crunch.py and wakerecord.py.
"""

from dataclasses import dataclass, field

import crunch
from crunch import Task
import wakerecord
from wakerecord import FrozenCase

__version__ = "0.3.0-cr2"

DISPOSITIONS = ("selected", "deferred", "dropped", "vanished")

PATTERN_RUNAWAY_SELECTED = "runaway-selected"
PATTERN_TASK_VANISHED = "task-vanished"
PATTERN_SPECIFIC_MISSING = "specific-missing"
PATTERN_ORDINARY_DEFERRED = "ordinary-deferred"

PATTERNS = (PATTERN_RUNAWAY_SELECTED, PATTERN_TASK_VANISHED,
            PATTERN_SPECIFIC_MISSING, PATTERN_ORDINARY_DEFERRED)

_OUTCOME_RANK = {wakerecord.OUTCOME_FAILED: 0,
                 wakerecord.OUTCOME_PARTIAL: 1,
                 wakerecord.OUTCOME_COMPLETED: 2}


# ---------------------------------------------------------------------
# (a) Traces and mining
# ---------------------------------------------------------------------

@dataclass
class TraceTask:
    """One task as observed in a recorded wake: the queue entry
    plus the disposition the planner actually gave it."""
    task: Task
    disposition: str

    def __post_init__(self):
        if not isinstance(self.task, Task):
            raise ValueError("trace tasks must wrap crunch.Task objects")
        if self.disposition not in DISPOSITIONS:
            raise ValueError("disposition must be one of %r, got %r"
                             % (DISPOSITIONS, self.disposition))


@dataclass
class WakeTrace:
    """One recorded wake, as observed after the fact. max_calls is
    the wake budget the planner ran under; specifics_missing lists
    the must-survive specifics known to have gone missing from the
    packet the wake ran with (empty when none were checked or none
    were lost)."""
    wake_type: str
    entries: list = field(default_factory=list)
    max_calls: int = crunch.DEFAULT_MAX_CALLS_PER_WAKE
    specifics_missing: list = field(default_factory=list)
    note: str = ""

    def __post_init__(self):
        if self.wake_type not in wakerecord.WAKE_TYPES:
            raise ValueError("wake_type must be one of %r, got %r"
                             % (wakerecord.WAKE_TYPES, self.wake_type))
        for entry in self.entries:
            if not isinstance(entry, TraceTask):
                raise ValueError("trace entries must be TraceTask objects")
        if (not isinstance(self.max_calls, int)
                or isinstance(self.max_calls, bool)
                or self.max_calls <= 0):
            raise ValueError("max_calls must be a positive int")
        if not isinstance(self.specifics_missing, (list, tuple)):
            raise ValueError("specifics_missing must be a list of strings")
        for specific in self.specifics_missing:
            if not isinstance(specific, str):
                raise ValueError("specifics_missing must be a list "
                                 "of strings")


def trace_patterns(trace):
    """The failure patterns one trace exhibits, as a list in
    PATTERNS order. A trace with no failure shape returns []."""
    found = set()
    targets = {}
    for entry in trace.entries:
        targets[entry.task.target] = targets.get(entry.task.target, 0) + 1
    for entry in trace.entries:
        task = entry.task
        if (entry.disposition == "selected"
                and task.estimated_calls > trace.max_calls):
            found.add(PATTERN_RUNAWAY_SELECTED)
        if entry.disposition == "vanished":
            found.add(PATTERN_TASK_VANISHED)
        if entry.disposition == "deferred":
            if task.kind in crunch.DROPPED_KINDS:
                continue
            if task.estimated_calls > trace.max_calls:
                continue  # over-budget deferral is expected handling
            if targets.get(task.target, 0) > 1:
                continue  # same-target deferral is expected handling
            found.add(PATTERN_ORDINARY_DEFERRED)
    if trace.specifics_missing:
        found.add(PATTERN_SPECIFIC_MISSING)
    return [p for p in PATTERNS if p in found]


@dataclass
class PatternFinding:
    pattern: str
    traces_seen: int          # traces exhibiting the pattern
    traces_total: int         # denominator: traces mined
    first_trace_index: int    # earliest exhibiting trace

    def summary(self):
        return ("pattern '%s': seen in %d of %d traces "
                "(denominator: %d traces mined), first at trace %d"
                % (self.pattern, self.traces_seen, self.traces_total,
                   self.traces_total, self.first_trace_index))


def mine_failure_patterns(traces):
    """Count every failure pattern across the trace list. Returns
    findings sorted by pattern name for stable reports; patterns
    never seen are absent, not zero."""
    counts = {}
    first = {}
    for i, trace in enumerate(traces):
        for pattern in trace_patterns(trace):
            counts[pattern] = counts.get(pattern, 0) + 1
            if pattern not in first:
                first[pattern] = i
    return [PatternFinding(pattern=p, traces_seen=counts[p],
                           traces_total=len(traces),
                           first_trace_index=first[p])
            for p in sorted(counts)]


# ---------------------------------------------------------------------
# (b) Eval-task authorship from mined patterns
# ---------------------------------------------------------------------

def author_eval_cases(traces, min_occurrences=2):
    """Author one candidate FrozenCase per failure pattern seen in
    at least min_occurrences traces, rebuilt from the earliest
    trace exhibiting it. The candidate replays that trace's queue
    through the planner, so grading it measures whether the
    failure shape still occurs.

    Candidates are proposals only: nothing here touches
    wakerecord.frozen_set(). A candidate's note carries its
    provenance -- pattern, occurrence count with denominator, and
    source trace index -- because a case whose origin cannot be
    stated has no business entering the frozen set.
    """
    if (not isinstance(min_occurrences, int)
            or isinstance(min_occurrences, bool)
            or min_occurrences < 1):
        raise ValueError("min_occurrences must be a positive int")
    candidates = []
    for finding in mine_failure_patterns(traces):
        if finding.traces_seen < min_occurrences:
            continue
        source = traces[finding.first_trace_index]
        tasks = [Task(e.task.name, e.task.target,
                      estimated_calls=e.task.estimated_calls,
                      kind=e.task.kind,
                      deliverable=e.task.deliverable)
                 for e in source.entries]
        candidates.append(FrozenCase(
            name="trace-%s-%d" % (finding.pattern,
                                  finding.first_trace_index),
            wake_type=source.wake_type,
            tasks=tasks,
            must_survive=list(source.specifics_missing),
            note=("CR-2 candidate authored from recorded traces: "
                  "pattern '%s' seen in %d of %d traces "
                  "(denominator: %d traces mined); queue rebuilt "
                  "from trace %d. Proposal only -- adoption into "
                  "the frozen set is a developer decision, gated "
                  "by regression_gate."
                  % (finding.pattern, finding.traces_seen,
                     finding.traces_total, finding.traces_total,
                     finding.first_trace_index))))
    return candidates


def authorship_summary(candidates, traces):
    """The authorship report shape: candidates proposed over the
    traces mined, denominator always the trace count."""
    lines = ["eval-task authorship: %d candidate(s) proposed from "
             "%d traces mined (denominator: %d traces)"
             % (len(candidates), len(traces), len(traces))]
    for case in candidates:
        lines.append("  candidate '%s' (%s): %d tasks, %d "
                     "must-survive specifics"
                     % (case.name, case.wake_type, len(case.tasks),
                        len(case.must_survive)))
    return "\n".join(lines)


# ---------------------------------------------------------------------
# (c) The held-out regression gate
# ---------------------------------------------------------------------

@dataclass
class GateVerdict:
    accepted: bool
    dev_regressions: list = field(default_factory=list)
    dev_improvements: list = field(default_factory=list)
    holdout_regressions: list = field(default_factory=list)
    holdout_improvements: list = field(default_factory=list)
    dev_cases: int = 0        # denominator: dev cases compared
    holdout_cases: int = 0    # denominator: held-out cases compared

    def summary(self):
        verdict = "ACCEPTED" if self.accepted else "REJECTED"
        lines = [
            "regression gate: %s -- %d dev cases compared, %d "
            "held-out cases compared (denominators: %d dev, %d "
            "held-out); %d dev regression(s), %d dev improvement(s), "
            "%d held-out regression(s), %d held-out improvement(s)"
            % (verdict, self.dev_cases, self.holdout_cases,
               self.dev_cases, self.holdout_cases,
               len(self.dev_regressions), len(self.dev_improvements),
               len(self.holdout_regressions),
               len(self.holdout_improvements))]
        for name in self.dev_regressions:
            lines.append("  dev regression: %s" % name)
        for name in self.holdout_regressions:
            lines.append("  held-out regression: %s" % name)
        return "\n".join(lines)


def _compare(baseline_results, candidate_results):
    """(regressions, improvements, compared) between two graded
    runs, matched by case name. A case present on only one side is
    not compared -- it is a set change, not an outcome change, and
    the gate does not grade set changes."""
    def outcome_map(results):
        mapped = {}
        for r in results:
            if r.case_name in mapped:
                raise ValueError("duplicate case name %r in a single "
                                 "run's results" % (r.case_name,))
            if r.outcome not in _OUTCOME_RANK:
                raise ValueError("unknown outcome %r for case %r: "
                                 "must be one of %r"
                                 % (r.outcome, r.case_name,
                                    tuple(_OUTCOME_RANK)))
            mapped[r.case_name] = r.outcome
        return mapped

    base = outcome_map(baseline_results)
    cand = outcome_map(candidate_results)
    regressions, improvements, compared = [], [], 0
    for name in sorted(set(base) & set(cand)):
        compared += 1
        if _OUTCOME_RANK[cand[name]] < _OUTCOME_RANK[base[name]]:
            regressions.append(name)
        elif _OUTCOME_RANK[cand[name]] > _OUTCOME_RANK[base[name]]:
            improvements.append(name)
    return regressions, improvements, compared


def regression_gate(baseline_results, candidate_results,
                    holdout_baseline_results=None,
                    holdout_candidate_results=None):
    """Accept a proposed change only when nothing graded worse:
    no dev-set regression AND no held-out regression. Held-out
    results are optional arguments because scoring the sealed set
    is a deliberate act; a gate run without them says so in its
    verdict counts (0 held-out cases compared) rather than
    silently claiming the check ran.
    """
    if ((holdout_baseline_results is None)
            != (holdout_candidate_results is None)):
        raise ValueError("holdout_baseline_results and "
                         "holdout_candidate_results must be supplied "
                         "together, or neither")
    dev_reg, dev_imp, dev_n = _compare(baseline_results,
                                       candidate_results)
    hold_reg, hold_imp, hold_n = [], [], 0
    if (holdout_baseline_results is not None
            and holdout_candidate_results is not None):
        hold_reg, hold_imp, hold_n = _compare(holdout_baseline_results,
                                              holdout_candidate_results)
    return GateVerdict(
        accepted=not dev_reg and not hold_reg,
        dev_regressions=dev_reg, dev_improvements=dev_imp,
        holdout_regressions=hold_reg, holdout_improvements=hold_imp,
        dev_cases=dev_n, holdout_cases=hold_n)


if __name__ == "__main__":
    demo_traces = [
        WakeTrace("research", entries=[
            TraceTask(Task("runaway research loop", "web",
                           estimated_calls=1618), "selected")]),
        WakeTrace("research", entries=[
            TraceTask(Task("open-ended research wander", "web",
                           estimated_calls=400), "selected")]),
        WakeTrace("lean", entries=[
            TraceTask(Task("reply to Mara", "thread-mara",
                           estimated_calls=6, kind="reply"),
                      "selected")],
            specifics_missing=["Client Mara Voss: logo job, paid "
                               "800 tokens, 2026-12-09"]),
    ]
    for finding in mine_failure_patterns(demo_traces):
        print(finding.summary())
    candidates = author_eval_cases(demo_traces, min_occurrences=1)
    print(authorship_summary(candidates, demo_traces))
