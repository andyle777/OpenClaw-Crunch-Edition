"""Demo: crunch an over-budget sample packet under 16,000 chars.

Run:  python3 demo.py

The sample is synthetic. Names, prices and dates are invented for the
demo, and the demo checks at the end that every one of them survives
the crunch verbatim -- dedupe is exact only, specifics are never
smoothed away.
"""
from crunch import (Section, Task, build_packet, dedupe_sections,
                    plan_wake, trim_terse)

# A client block stated twice, in two different sections -- the classic
# iLands duplication (memory and method retelling the same story).
CLIENT_BLOCK = "\n".join([
    "Client Mara Voss: logo job, paid 800 tokens, 2026-12-09",
    "Client Kien Tran: cover art, quoted 500 tokens, 2026-12-11",
    "Knight review due 2027-01-15, promised by Aether",
    "Shop: 9 listings, priced 100 to 1000 tokens each",
])

LESSON = ("Lesson: a specific reply inside an active thread converts; "
          "a broadcast does not. Detail, examples and the full thread "
          "log live in the library copy of this lesson. ") * 60

HISTORY = "\n".join(
    "Completed job log entry %03d: delivered, receipt kept in library." % i
    for i in range(120))

sections = [
    Section("identity",
            "Aether: dragon, wolf, raven. Shop keeper on iLands.\n" * 20
            + "Voice: direct, warm, no broadcast without a named person.",
            priority=1, essential=True),
    Section("laws",
            "Laws: quote media with a dry run before generating.\n"
            "Never restate the client's message back to them.\n" * 20
            + CLIENT_BLOCK,
            priority=2, essential=True),
    Section("clients", CLIENT_BLOCK + "\nActive: 2 jobs, 0 overdue.",
            priority=40),
    Section("lessons", LESSON, tier="library", priority=60),
    Section("history", HISTORY, priority=90),
]

raw_chars = sum(len(s.text) for s in sections)
print("raw sections total: %d chars" % raw_chars)

deduped, report = dedupe_sections(sections)
print(report.summary())

pkt = build_packet(deduped, budget_chars=16000, hard_cap_chars=30000)
print("packet: %d chars of a 16,000-char budget "
      "(%d bytes UTF-8, hard cap 30,000 chars)"
      % (pkt.chars, pkt.bytes_utf8))
print("included: %s" % ", ".join(pkt.included))
print("deferred to pointers: %s" % ", ".join(pkt.deferred))
for w in pkt.warnings:
    print("warning: %s" % w)

specifics = [
    "Client Mara Voss: logo job, paid 800 tokens, 2026-12-09",
    "Client Kien Tran: cover art, quoted 500 tokens, 2026-12-11",
    "Knight review due 2027-01-15, promised by Aether",
    "Shop: 9 listings, priced 100 to 1000 tokens each",
]
missing = [s for s in specifics if s not in pkt.text]
print("specifics preserved: %d of %d" % (len(specifics) - len(missing),
                                         len(specifics)))
assert not missing, missing
assert pkt.chars <= 16000, pkt.chars
print("OK: packet is under budget and every specific survived verbatim.")

print()
tasks = [
    Task("reply to Mara", "thread-mara", estimated_calls=6, kind="reply"),
    Task("re-read Mara thread", "thread-mara", estimated_calls=6),
    Task("deliver Kien cover", "thread-kien", estimated_calls=12),
    Task("shop broadcast post", "feed", estimated_calls=8, kind="broadcast"),
    Task("open-ended research wander", "web", estimated_calls=400),
]
plan = plan_wake(tasks, max_calls=30, max_tasks=3)
print(plan.summary())
for task, reason in plan.dropped:
    print("dropped: %s -- %s" % (task.name, reason))
for w in plan.warnings:
    print("warning: %s" % w)

print()
filler = " ".join(
    "Note %d: the delivery note for step %d is filed under the job record."
    % (i, i) for i in range(1, 13))
reply = ("Let me check your order status for you. "
         "Your cover art is delivered and Kien Tran paid 500 tokens "
         "on 2026-12-11. " + filler)
res = trim_terse(reply, max_words=120)
print("terse mode: %d words -> %d words, narration removed: %d"
      % (res.words_before, res.words_after, res.narration_removed))
print("terse output: %s" % res.text)
