"""Tests for OpenClaw Crunch Edition v0.1. Stdlib unittest only.

Run:  python3 -m unittest -v
"""
import unittest

import crunch
from crunch import (AUXILIARY_KINDS, Section, Task, attempt_auxiliary,
                    build_packet, dedupe_sections, is_auxiliary,
                    plan_wake, trim_terse)


class TestDedupe(unittest.TestCase):
    def test_exact_duplicates_removed_across_sections(self):
        a = Section("memory", "Kien paid 500 tokens on 2026-11-20\n"
                              "Aether shop: 9 listings, 100-1000 tokens")
        b = Section("method", "Kien paid 500 tokens on 2026-11-20\n"
                              "Always quote before generating media")
        out, rep = dedupe_sections([a, b])
        self.assertEqual(rep.duplicate_lines, 1)
        self.assertEqual(out[1].text, "Always quote before generating media")
        self.assertIn("Kien paid 500 tokens on 2026-11-20", out[0].text)

    def test_similar_but_distinct_facts_both_survive(self):
        # Semantic dedupe would merge these. Exact dedupe must not.
        a = Section("jobs", "Client Mara: quoted 800 tokens, 2026-12-01\n"
                            "Client Mara: paid 800 tokens, 2026-12-09")
        out, rep = dedupe_sections([a])
        self.assertEqual(rep.duplicate_lines, 0)
        self.assertIn("quoted 800 tokens", out[0].text)
        self.assertIn("paid 800 tokens", out[0].text)

    def test_report_has_unit_and_denominator(self):
        a = Section("x", "same line\nsame line\nsame line")
        _out, rep = dedupe_sections([a])
        self.assertEqual(rep.total_lines, 3)
        self.assertEqual(rep.duplicate_lines, 2)
        self.assertGreater(rep.chars_removed, 0)
        self.assertGreater(rep.bytes_removed, 0)


class TestPacketBuilder(unittest.TestCase):
    def test_under_budget_includes_everything(self):
        secs = [Section("identity", "Aether, dragon wolf raven.", priority=1,
                        essential=True),
                Section("jobs", "One active job.", priority=50)]
        pkt = build_packet(secs, budget_chars=16000)
        self.assertFalse(pkt.over_budget)
        self.assertEqual(sorted(pkt.included), ["identity", "jobs"])
        self.assertEqual(pkt.deferred, [])

    def test_library_tier_loads_as_pointer_only(self):
        big = "lesson detail " * 500
        secs = [Section("identity", "Aether.", priority=1, essential=True),
                Section("lessons", big, tier="library")]
        pkt = build_packet(secs, budget_chars=16000)
        self.assertIn("[pointer] lessons -> library:lessons", pkt.text)
        self.assertNotIn(big, pkt.text)
        self.assertIn("lessons", pkt.deferred)

    def test_over_budget_section_deferred_not_truncated(self):
        big = "x" * 20000
        secs = [Section("identity", "Aether.", priority=1, essential=True),
                Section("archive", big, priority=90)]
        pkt = build_packet(secs, budget_chars=16000)
        self.assertIn("archive", pkt.deferred)
        self.assertNotIn(big, pkt.text)
        self.assertTrue(any("archive" in w for w in pkt.warnings))

    def test_essential_overflow_warns_never_drops(self):
        big = "y" * 20000
        secs = [Section("identity", big, priority=1, essential=True)]
        pkt = build_packet(secs, budget_chars=16000, hard_cap_chars=30000)
        self.assertIn("identity", pkt.included)
        self.assertTrue(pkt.over_budget)
        self.assertTrue(pkt.warnings)

    def test_hard_cap_flagged(self):
        big = "z" * 31000
        secs = [Section("identity", big, priority=1, essential=True)]
        pkt = build_packet(secs, budget_chars=16000, hard_cap_chars=30000)
        self.assertTrue(pkt.over_hard_cap)

    def test_stable_head_comes_first(self):
        secs = [Section("state", "volatile state", priority=90),
                Section("identity", "stable identity", priority=1)]
        pkt = build_packet(secs)
        self.assertLess(pkt.text.index("stable identity"),
                        pkt.text.index("volatile state"))


class TestWakePlanner(unittest.TestCase):
    def test_batches_and_respects_call_budget(self):
        tasks = [Task("a", "thread-1", estimated_calls=10),
                 Task("b", "thread-2", estimated_calls=10),
                 Task("c", "thread-3", estimated_calls=10),
                 Task("d", "thread-4", estimated_calls=10)]
        plan = plan_wake(tasks, max_calls=30, max_tasks=10)
        self.assertEqual(len(plan.selected), 3)
        self.assertEqual(len(plan.deferred), 1)
        self.assertEqual(plan.total_estimated_calls, 30)

    def test_no_reopens_same_target_merged(self):
        tasks = [Task("reply", "thread-1", estimated_calls=5),
                 Task("re-read same thread", "thread-1", estimated_calls=5),
                 Task("other", "thread-2", estimated_calls=5)]
        plan = plan_wake(tasks, max_calls=30, max_tasks=10)
        self.assertEqual(plan.merged_targets, 1)
        self.assertEqual(len(plan.selected), 2)

    def test_broadcast_dropped(self):
        tasks = [Task("shop post", "feed", kind="broadcast"),
                 Task("reply", "thread-1", estimated_calls=5)]
        plan = plan_wake(tasks)
        self.assertEqual(len(plan.dropped), 1)
        self.assertEqual(len(plan.selected), 1)

    def test_task_over_budget_alone_deferred_with_warning(self):
        tasks = [Task("huge research", "web", estimated_calls=400)]
        plan = plan_wake(tasks, max_calls=30)
        self.assertEqual(len(plan.selected), 0)
        self.assertEqual(len(plan.deferred), 1)
        self.assertTrue(plan.warnings)

    def test_max_tasks_per_wake(self):
        tasks = [Task("t%d" % i, "thread-%d" % i, estimated_calls=1)
                 for i in range(6)]
        plan = plan_wake(tasks, max_calls=30, max_tasks=3)
        self.assertEqual(len(plan.selected), 3)
        self.assertEqual(len(plan.deferred), 3)


class TestTerse(unittest.TestCase):
    def test_deliverable_exempt(self):
        text = " ".join(["word"] * 500) + "."
        res = trim_terse(text, max_words=120, deliverable=True)
        self.assertTrue(res.exempt)
        self.assertEqual(res.text, text)

    def test_routine_trimmed_at_sentence_boundary(self):
        s = "The job is done and the file is in your workspace."
        text = " ".join([s] * 30)
        res = trim_terse(text, max_words=120)
        self.assertLessEqual(res.words_after, 120)
        self.assertTrue(res.text.endswith("."))

    def test_narration_removed_answer_kept(self):
        text = ("Let me check your messages now. "
                "You have one new order, from Mara, paid 800 tokens.")
        res = trim_terse(text, max_words=120)
        self.assertEqual(res.narration_removed, 1)
        self.assertIn("Mara", res.text)
        self.assertNotIn("Let me check", res.text)

    def test_first_sentence_always_kept_whole(self):
        text = " ".join(["important"] * 200) + "."
        res = trim_terse(text, max_words=10)
        self.assertEqual(res.text, text)


class TestUpstreamFixes(unittest.TestCase):
    """Fixes applied to the Crunch layer from upstream triage.
    See TRIAGE.md for the full record."""

    def test_strict_validation_fails_closed(self):
        # Upstream #223931: unvalidated values silently corrupted state.
        with self.assertRaises(ValueError):
            Section("x", "text", tier="paket")  # typo must not coerce
        with self.assertRaises(ValueError):
            Section("", "text")
        with self.assertRaises(ValueError):
            Task("t", "thread", estimated_calls=-1)
        with self.assertRaises(ValueError):
            build_packet([Section("a", "b")], budget_chars=0)
        with self.assertRaises(ValueError):
            plan_wake([], max_calls=0)

    def test_deepseek_tool_markup_stripped_from_routine_reply(self):
        # Upstream PR #233233: DeepSeek tool markup leaking into replies.
        text = ("Your order is ready. "
                "<tool_call>{\"name\": \"send\", \"args\": {}}</tool_call> "
                "It is in your workspace.")
        res = trim_terse(text, max_words=120)
        self.assertEqual(res.markup_removed, 1)
        self.assertNotIn("tool_call", res.text)
        self.assertIn("Your order is ready.", res.text)

    def test_guidance_survives_compaction(self):
        # Upstream PR #233242: plugin guidance lost during compaction.
        # In Crunch terms: dedupe + rebuild must keep the laws/guidance
        # section verbatim, and the stable head must stay first.
        laws = ("Laws: quote media with a dry run before generating.\n"
                "Never restate the client's message back to them.")
        secs = [Section("state", "volatile " * 100, priority=90),
                Section("laws", laws, priority=2, essential=True)]
        deduped, _rep = dedupe_sections(secs)
        pkt = build_packet(deduped, budget_chars=16000)
        self.assertIn(laws, pkt.text)
        self.assertLess(pkt.text.index("Laws:"), pkt.text.index("volatile"))

    def test_packet_has_explicit_section_boundaries(self):
        # Upstream #214681: compaction left no boundary, so sessions
        # reloaded whole history. Crunch packets carry a boundary
        # header per section and a pointer line per deferred section.
        secs = [Section("identity", "Aether.", priority=1, essential=True),
                Section("lessons", "detail " * 400, tier="library")]
        pkt = build_packet(secs)
        self.assertIn("## identity", pkt.text)
        self.assertIn("## lessons", pkt.text)
        self.assertIn("[pointer] lessons -> library:lessons", pkt.text)

    def test_deny_policy_holds_for_consolidation_tasks(self):
        # Upstream #221870: a denied tool was started by a compaction
        # path that bypassed the deny list. Crunch applies the same
        # dropped-kinds policy whatever the wake is for.
        tasks = [Task("consolidation broadcast", "feed", kind="broadcast"),
                 Task("consolidate memory", "memory", estimated_calls=8)]
        plan = plan_wake(tasks, max_calls=30, max_tasks=3)
        self.assertEqual(len(plan.dropped), 1)
        self.assertEqual(len(plan.selected), 1)

    def test_crunch_source_has_no_exec_surface(self):
        # Design rule from upstream #54508 (external content is data,
        # never code): the Crunch core must contain no eval/exec/
        # subprocess surface at all.
        from pathlib import Path
        src = Path(__file__).with_name("crunch.py").read_text(
            encoding="utf-8")
        for banned in ("eval(", "exec(", "subprocess", "os.system",
                       "__import__"):
            self.assertNotIn(banned, src)


class TestDeepSeekNativeMarkup(unittest.TestCase):
    """P1: the markup strip covers DeepSeek's documented native
    tool-call formats, not just the ASCII shapes. One verbatim-format
    sample per format family -- DSML block, V3 special-token block,
    bare <function_calls> block, ASCII <tool_call> block (the last
    also covered in TestUpstreamFixes) -- target 4 of 4 families.
    The native tokens are written as \\u escapes so the codepoints
    are exact: \\uff5c is the fullwidth bar, \\u2581 the block
    separator inside the V3 token names."""

    BAR = "\uff5c"   # fullwidth vertical line, DeepSeek token bar
    BLK = "\u2581"   # lower one eighth block, V3 token separator

    def test_dsml_block_stripped_verbatim(self):
        # The V3.2/V4-class shape, per DeepSeek's own encoding file:
        # a function_calls block holding an invoke with a parameter.
        block = (
            "<{b}DSML{b}function_calls>"
            "<{b}DSML{b}invoke name=\"send_message\">"
            "<{b}DSML{b}parameter name=\"text\" string=\"true\">"
            "hello</{b}DSML{b}parameter>"
            "</{b}DSML{b}invoke>"
            "</{b}DSML{b}function_calls>").format(b=self.BAR)
        text = "Your order is ready. " + block + " It is filed."
        res = trim_terse(text, max_words=120)
        self.assertEqual(res.markup_removed, 1)
        self.assertNotIn("DSML", res.text)
        self.assertNotIn("send_message", res.text)
        self.assertIn("Your order is ready.", res.text)
        self.assertIn("It is filed.", res.text)

    def test_dsml_standalone_invoke_stripped(self):
        # An invoke body that leaks without its function_calls
        # wrapper is still markup, and still stripped.
        block = ("<{b}DSML{b}invoke name=\"get_weather\">"
                 "x</{b}DSML{b}invoke>").format(b=self.BAR)
        res = trim_terse("Done. " + block + " Shipped.",
                         max_words=120)
        self.assertEqual(res.markup_removed, 1)
        self.assertNotIn("get_weather", res.text)
        self.assertIn("Shipped.", res.text)

    def test_v3_special_token_block_stripped_verbatim(self):
        # The V3/V3.1 shape: begin token, function name between sep
        # tokens, arguments, end token. No ASCII tag anywhere.
        block = (
            "<{b}tool{k}call{k}begin{b}>function<{b}tool{k}sep{b}>"
            "send_message<{b}tool{k}sep{b}>{{\"text\": \"hi\"}}"
            "<{b}tool{k}call{k}end{b}>").format(b=self.BAR, k=self.BLK)
        text = "All set. " + block + " Anything else?"
        res = trim_terse(text, max_words=120)
        self.assertEqual(res.markup_removed, 1)
        self.assertNotIn("send_message", res.text)
        self.assertIn("All set.", res.text)
        self.assertIn("Anything else?", res.text)

    def test_bare_function_calls_block_stripped_verbatim(self):
        text = ("Ready. <function_calls>"
                "<invoke name=\"send\"/></function_calls> Go.")
        res = trim_terse(text, max_words=120)
        self.assertEqual(res.markup_removed, 1)
        self.assertNotIn("invoke", res.text)
        self.assertIn("Ready.", res.text)

    def test_all_four_families_strip_in_one_reply(self):
        # The report's proving test stated as one count: samples
        # stripped / samples tested, target 4 of 4 families.
        dsml = ("<{b}DSML{b}function_calls>"
                "</{b}DSML{b}function_calls>").format(b=self.BAR)
        v3 = ("<{b}tool{k}call{k}begin{b}>x"
              "<{b}tool{k}call{k}end{b}>").format(b=self.BAR,
                                                  k=self.BLK)
        samples = [dsml, v3,
                   "<function_calls>x</function_calls>",
                   "<tool_call>x</tool_call>"]
        stripped = 0
        for sample in samples:
            res = trim_terse("Answer first. " + sample + " Done.",
                             max_words=120)
            if res.markup_removed == 1 and "x" not in res.text:
                stripped += 1
        self.assertEqual(stripped, 4)  # 4 of 4 families

    def test_ordinary_prose_mentioning_formats_untouched(self):
        # Prose ABOUT the formats is not markup: no token-shaped
        # block, no strip, text byte-identical.
        text = ("The DSML format and the function_calls counter are "
                "documented, and a tool call is one token.")
        res = trim_terse(text, max_words=120)
        self.assertEqual(res.markup_removed, 0)
        self.assertEqual(res.text, text)


class TestFailAndDefer(unittest.TestCase):
    """P4: auxiliary passes get exactly one attempt per wake; on
    failure they are deferred with a warning, never retried inside
    the same wake (upstream PR #233035 is the failure shape)."""

    def _plan_with_aux(self):
        tasks = [Task("reply to Mara", "thread-mara",
                      estimated_calls=6, kind="reply"),
                 Task("consolidate memory", "memory",
                      estimated_calls=8, kind="consolidation")]
        return plan_wake(tasks, max_calls=30, max_tasks=3), tasks[1]

    def test_auxiliary_kinds_classified(self):
        for kind in AUXILIARY_KINDS:
            self.assertTrue(is_auxiliary(Task("t", "x", kind=kind)))
        self.assertFalse(is_auxiliary(Task("t", "x", kind="work")))
        self.assertFalse(is_auxiliary(Task("t", "x", kind="reply")))

    def test_failure_defers_with_warning_after_one_attempt(self):
        plan, aux = self._plan_with_aux()
        calls = []

        def failing():
            calls.append(1)
            raise RuntimeError("model rate-limited")

        self.assertFalse(attempt_auxiliary(plan, aux, failing))
        self.assertEqual(len(calls), 1)          # exactly one attempt
        self.assertIn(aux, plan.deferred)        # deferred, not lost
        self.assertTrue(any(aux.name in w for w in plan.warnings))
        self.assertEqual(plan.aux_attempts[aux.name], "deferred")
        # The failed attempt was already inside the planned budget.
        self.assertLessEqual(plan.total_estimated_calls,
                             plan.max_calls)

    def test_second_attempt_never_reruns_the_step(self):
        plan, aux = self._plan_with_aux()
        calls = []

        def failing():
            calls.append(1)
            raise RuntimeError("still limited")

        self.assertFalse(attempt_auxiliary(plan, aux, failing))
        self.assertFalse(attempt_auxiliary(plan, aux, failing))
        self.assertEqual(len(calls), 1)  # no retry inside the wake

    def test_success_recorded_and_not_rerun(self):
        plan, aux = self._plan_with_aux()
        calls = []

        def ok():
            calls.append(1)

        self.assertTrue(attempt_auxiliary(plan, aux, ok))
        self.assertTrue(attempt_auxiliary(plan, aux, ok))
        self.assertEqual(len(calls), 1)
        self.assertEqual(plan.aux_attempts[aux.name], "succeeded")
        self.assertNotIn(aux, plan.deferred)

    def test_rule_applies_to_auxiliary_kinds_only(self):
        plan, _aux = self._plan_with_aux()
        work = Task("real work", "thread-1", estimated_calls=5)
        with self.assertRaises(ValueError):
            attempt_auxiliary(plan, work, lambda: None)
        with self.assertRaises(ValueError):
            attempt_auxiliary(plan, _aux, "not callable")


if __name__ == "__main__":
    unittest.main()
