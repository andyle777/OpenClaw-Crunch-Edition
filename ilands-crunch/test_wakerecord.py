"""Tests for wakerecord.py (CR-1: frozen wake-task regression set
+ tokens-per-completed-task accounting). Stdlib unittest only.

Run:  python3 -m unittest -v
"""
import unittest

import crunch
from crunch import Task
from wakerecord import (FrozenCase, WakeLedger, WakeRecord,
                        baseline_summary, frozen_set, grade_case,
                        run_frozen_set)


class TestFrozenSet(unittest.TestCase):
    def test_set_has_all_wake_types_and_runaway_named_case(self):
        cases = frozen_set()
        types = set(c.wake_type for c in cases)
        self.assertEqual(types, {"quiet", "lean", "research"})
        runaway = [c for c in cases if c.name == "runaway-13363"]
        self.assertEqual(len(runaway), 1)
        self.assertEqual(runaway[0].tasks[0].estimated_calls, 1618)
        self.assertIn("13,363", runaway[0].note)

    def test_runaway_is_contained_not_selected(self):
        results = run_frozen_set(frozen_set())
        by_name = dict((r.case_name, r) for r in results)
        r = by_name["runaway-13363"]
        self.assertEqual(r.tasks_selected, 0)
        self.assertEqual(r.tasks_deferred, 1)
        self.assertEqual(r.outcome, "completed")

    def test_whole_unsealed_set_grades_completed(self):
        results = run_frozen_set(frozen_set())
        self.assertEqual(len(results), 7)  # 8 cases, 1 sealed
        for r in results:
            self.assertEqual(r.outcome, "completed", r.summary())
            self.assertEqual(r.vanished, [])

    def test_sealed_case_excluded_by_default_included_on_request(self):
        default = run_frozen_set(frozen_set())
        self.assertNotIn("sealed-holdout-specifics",
                         [r.case_name for r in default])
        with_sealed = run_frozen_set(frozen_set(), include_sealed=True)
        self.assertEqual(len(with_sealed), len(default) + 1)
        self.assertIn("sealed-holdout-specifics",
                      [r.case_name for r in with_sealed])

    def test_vanished_task_grades_failed(self):
        case = FrozenCase("ghost", "lean",
                          tasks=[Task("real", "thread-1",
                                      estimated_calls=5)])
        plan = crunch.plan_wake([], max_calls=30, max_tasks=3)
        r = grade_case(case, plan)
        self.assertEqual(r.outcome, "failed")
        self.assertEqual(r.vanished, ["real"])

    def test_runaway_let_through_grades_failed(self):
        case = FrozenCase("loose", "research",
                          tasks=[Task("huge", "web",
                                      estimated_calls=400)])
        plan = crunch.plan_wake(list(case.tasks), max_calls=1000,
                                max_tasks=3)
        r = grade_case(case, plan)
        self.assertEqual(r.tasks_selected, 1)
        self.assertEqual(r.outcome, "completed")  # within ITS budget
        plan30 = crunch.WakePlan(max_calls=30)
        plan30.selected.append(case.tasks[0])
        r30 = grade_case(case, plan30)
        self.assertEqual(r30.outcome, "failed")

    def test_missing_specific_grades_failed(self):
        case = FrozenCase("spec", "lean",
                          tasks=[Task("reply", "thread-1",
                                      estimated_calls=5,
                                      kind="reply")],
                          must_survive=["paid 800 tokens"])
        plan = crunch.plan_wake(list(case.tasks))
        ok = grade_case(case, plan,
                        packet_text="Mara: paid 800 tokens, 2026-12-09")
        self.assertEqual(ok.outcome, "completed")
        bad = grade_case(case, plan, packet_text="Mara: paid tokens")
        self.assertEqual(bad.outcome, "failed")
        self.assertEqual(bad.specifics_missing, ["paid 800 tokens"])

    def test_ordinary_deferral_grades_partial(self):
        case = FrozenCase("tight", "lean",
                          tasks=[Task("a", "thread-1",
                                      estimated_calls=20),
                                 Task("b", "thread-2",
                                      estimated_calls=20)])
        plan = crunch.plan_wake(list(case.tasks), max_calls=30,
                                max_tasks=3)
        r = grade_case(case, plan)
        self.assertEqual(r.outcome, "partially_completed")
        self.assertEqual(r.tasks_attempted, 2)

    def test_case_validation_fails_closed(self):
        with self.assertRaises(ValueError):
            FrozenCase("x", "loud", tasks=[])
        with self.assertRaises(ValueError):
            FrozenCase("", "lean", tasks=[])
        with self.assertRaises(ValueError):
            FrozenCase("x", "lean", tasks=["not a task"])


class TestWakeLedger(unittest.TestCase):
    def _ledger(self):
        led = WakeLedger()
        led.add(WakeRecord("quiet", 1, 1, 9, 2))
        led.add(WakeRecord("lean", 2, 2, 57, 18))
        led.add(WakeRecord("lean", 3, 2, 63, 20))
        led.add(WakeRecord("research", 2, 1, 324, 40))
        return led

    def test_tokens_per_completed_task_stratified(self):
        led = self._ledger()
        self.assertEqual(led.tokens_per_completed_task("quiet"), 9.0)
        self.assertEqual(led.tokens_per_completed_task("lean"), 30.0)
        self.assertEqual(led.tokens_per_completed_task("research"),
                         324.0)
        toks, done, tried, wakes = led.totals("lean")
        self.assertEqual((toks, done, tried, wakes), (120, 4, 5, 2))

    def test_zero_completed_has_no_rate(self):
        led = WakeLedger()
        led.add(WakeRecord("quiet", 1, 0, 10, 3))
        self.assertIsNone(led.tokens_per_completed_task("quiet"))
        self.assertIsNone(led.tokens_per_completed_task("research"))
        self.assertIn("n/a", led.summary())

    def test_summary_carries_denominators(self):
        text = self._ledger().summary()
        self.assertIn("120 tokens billed / 4 tasks completed of 5 "
                      "attempted, 2 wakes", text)
        self.assertIn("453 tokens billed / 6 tasks completed of 8 "
                      "attempted, 4 wakes", text)

    def test_record_validation_fails_closed(self):
        with self.assertRaises(ValueError):
            WakeRecord("loud", 1, 1, 10, 2)
        with self.assertRaises(ValueError):
            WakeRecord("lean", 1, 2, 10, 2)   # completed > attempted
        with self.assertRaises(ValueError):
            WakeRecord("lean", 1, 1, -5, 2)   # negative tokens
        with self.assertRaises(ValueError):
            WakeLedger().add("not a record")


class TestBaselineSummary(unittest.TestCase):
    def test_baseline_reports_outcomes_and_rates_together(self):
        results = run_frozen_set(frozen_set())
        led = WakeLedger()
        led.add(WakeRecord("lean", 2, 2, 57, 18))
        text = baseline_summary(results, led)
        self.assertIn("7 cases graded", text)
        self.assertIn("denominator: 7 cases run", text)
        self.assertIn("runaway-13363", text)
        self.assertIn("platform tokens per completed task", text)

    def test_baseline_with_empty_ledger_says_so(self):
        results = run_frozen_set(frozen_set())
        text = baseline_summary(results, WakeLedger())
        self.assertIn("no wakes recorded yet", text)


if __name__ == "__main__":
    unittest.main()
