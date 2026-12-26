"""Tests for traceeval.py (CR-2: trace-derived eval-task
authorship + held-out regression gate). Stdlib unittest only.

Run:  python3 -m unittest -v
"""
import unittest

import crunch
from crunch import Task
import wakerecord
from wakerecord import CaseResult
from traceeval import (PATTERN_ORDINARY_DEFERRED,
                       PATTERN_RUNAWAY_SELECTED,
                       PATTERN_SPECIFIC_MISSING, PATTERN_TASK_VANISHED,
                       TraceTask, WakeTrace, author_eval_cases,
                       authorship_summary, mine_failure_patterns,
                       regression_gate, trace_patterns)


def _runaway_trace():
    return WakeTrace("research", entries=[
        TraceTask(Task("runaway research loop", "web",
                       estimated_calls=1618), "selected")])


def _clean_trace():
    return WakeTrace("lean", entries=[
        TraceTask(Task("reply to Mara", "thread-mara",
                       estimated_calls=6, kind="reply"), "selected"),
        TraceTask(Task("deliver Kien cover", "thread-kien",
                       estimated_calls=12), "selected")])


def _result(name, outcome):
    return CaseResult(case_name=name, wake_type="lean",
                      outcome=outcome, tasks_attempted=1)


class TestTraceMining(unittest.TestCase):
    def test_clean_trace_has_no_patterns(self):
        self.assertEqual(trace_patterns(_clean_trace()), [])

    def test_runaway_selected_detected(self):
        self.assertEqual(trace_patterns(_runaway_trace()),
                         [PATTERN_RUNAWAY_SELECTED])

    def test_vanished_and_missing_specific_detected(self):
        trace = WakeTrace("lean", entries=[
            TraceTask(Task("ghost", "thread-1", estimated_calls=5),
                      "vanished")],
            specifics_missing=["paid 800 tokens"])
        self.assertEqual(trace_patterns(trace),
                         [PATTERN_TASK_VANISHED, PATTERN_SPECIFIC_MISSING])

    def test_expected_deferrals_are_not_failures(self):
        # Over-budget deferral, same-target deferral, and a
        # dropped-kind deferral are the planner's expected
        # handling, not failure shapes.
        over = WakeTrace("research", entries=[
            TraceTask(Task("huge", "web", estimated_calls=400),
                      "deferred")])
        self.assertEqual(trace_patterns(over), [])
        same_target = WakeTrace("lean", entries=[
            TraceTask(Task("reply to Mara", "thread-mara",
                           estimated_calls=6, kind="reply"),
                      "selected"),
            TraceTask(Task("re-read Mara thread", "thread-mara",
                           estimated_calls=6), "deferred")])
        self.assertEqual(trace_patterns(same_target), [])
        ordinary = WakeTrace("lean", entries=[
            TraceTask(Task("a", "thread-1", estimated_calls=20),
                      "selected"),
            TraceTask(Task("b", "thread-2", estimated_calls=20),
                      "deferred")])
        self.assertEqual(trace_patterns(ordinary),
                         [PATTERN_ORDINARY_DEFERRED])

    def test_mining_counts_with_denominators(self):
        traces = [_runaway_trace(), _runaway_trace(), _clean_trace()]
        findings = mine_failure_patterns(traces)
        self.assertEqual(len(findings), 1)
        f = findings[0]
        self.assertEqual(f.pattern, PATTERN_RUNAWAY_SELECTED)
        self.assertEqual(f.traces_seen, 2)
        self.assertEqual(f.traces_total, 3)
        self.assertEqual(f.first_trace_index, 0)
        self.assertIn("2 of 3 traces", f.summary())

    def test_trace_validation_fails_closed(self):
        with self.assertRaises(ValueError):
            TraceTask(Task("x", "t", estimated_calls=1), "lost")
        with self.assertRaises(ValueError):
            WakeTrace("loud", entries=[])
        with self.assertRaises(ValueError):
            WakeTrace("lean", entries=["not an entry"])
        with self.assertRaises(ValueError):
            WakeTrace("lean", entries=[], max_calls=0)


class TestAuthorship(unittest.TestCase):
    def test_threshold_respected(self):
        traces = [_runaway_trace(), _clean_trace()]
        self.assertEqual(author_eval_cases(traces), [])
        candidates = author_eval_cases(traces, min_occurrences=1)
        self.assertEqual(len(candidates), 1)

    def test_candidate_replays_source_queue_with_provenance(self):
        traces = [_runaway_trace(), _runaway_trace()]
        candidates = author_eval_cases(traces)
        self.assertEqual(len(candidates), 1)
        case = candidates[0]
        self.assertEqual(case.name, "trace-runaway-selected-0")
        self.assertEqual(case.wake_type, "research")
        self.assertEqual(len(case.tasks), 1)
        self.assertEqual(case.tasks[0].estimated_calls, 1618)
        self.assertIn("seen in 2 of 2 traces", case.note)
        self.assertIn("Proposal only", case.note)
        self.assertFalse(case.sealed)

    def test_candidate_grades_through_cr1_machinery(self):
        # The authored case is a working regression case: today's
        # planner contains the runaway by deferral (completed);
        # the case exists so a future planner that lets it
        # through grades failed instead.
        traces = [_runaway_trace(), _runaway_trace()]
        case = author_eval_cases(traces)[0]
        results = wakerecord.run_frozen_set([case])
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].outcome, "completed")
        plan = crunch.WakePlan(max_calls=30)
        plan.selected.append(case.tasks[0])
        self.assertEqual(wakerecord.grade_case(case, plan).outcome,
                         "failed")

    def test_authorship_never_touches_frozen_set(self):
        before = [c.name for c in wakerecord.frozen_set()]
        author_eval_cases([_runaway_trace(), _runaway_trace()])
        self.assertEqual([c.name for c in wakerecord.frozen_set()],
                         before)

    def test_authorship_summary_carries_denominator(self):
        traces = [_runaway_trace(), _runaway_trace(), _clean_trace()]
        text = authorship_summary(author_eval_cases(traces), traces)
        self.assertIn("1 candidate(s) proposed from 3 traces mined",
                      text)
        self.assertIn("denominator: 3 traces", text)

    def test_min_occurrences_validated(self):
        with self.assertRaises(ValueError):
            author_eval_cases([_runaway_trace()], min_occurrences=0)


class TestRegressionGate(unittest.TestCase):
    def test_identical_runs_accepted(self):
        base = [_result("a", "completed"), _result("b", "partially_completed")]
        verdict = regression_gate(base, list(base))
        self.assertTrue(verdict.accepted)
        self.assertEqual(verdict.dev_cases, 2)
        self.assertEqual(verdict.holdout_cases, 0)
        self.assertIn("ACCEPTED", verdict.summary())

    def test_dev_regression_rejected(self):
        base = [_result("a", "completed")]
        cand = [_result("a", "failed")]
        verdict = regression_gate(base, cand)
        self.assertFalse(verdict.accepted)
        self.assertEqual(verdict.dev_regressions, ["a"])
        self.assertIn("REJECTED", verdict.summary())

    def test_dev_improvement_accepted(self):
        base = [_result("a", "partially_completed")]
        cand = [_result("a", "completed")]
        verdict = regression_gate(base, cand)
        self.assertTrue(verdict.accepted)
        self.assertEqual(verdict.dev_improvements, ["a"])

    def test_holdout_regression_rejects_despite_dev_gain(self):
        base = [_result("a", "partially_completed")]
        cand = [_result("a", "completed")]
        hold_base = [_result("sealed-1", "completed")]
        hold_cand = [_result("sealed-1", "failed")]
        verdict = regression_gate(base, cand, hold_base, hold_cand)
        self.assertFalse(verdict.accepted)
        self.assertEqual(verdict.holdout_regressions, ["sealed-1"])
        self.assertEqual(verdict.holdout_cases, 1)

    def test_unmatched_cases_are_set_changes_not_outcomes(self):
        base = [_result("a", "completed")]
        cand = [_result("a", "completed"), _result("new", "failed")]
        verdict = regression_gate(base, cand)
        self.assertTrue(verdict.accepted)
        self.assertEqual(verdict.dev_cases, 1)


if __name__ == "__main__":
    unittest.main()
