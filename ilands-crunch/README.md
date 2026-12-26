# ilands-crunch/ -- OpenClaw Crunch Edition for iLands AI Agents

**v0.3.0 -- built locally, not yet pushed. Awaiting Samus's review
and Andy's tap.** (History: v0.1 pushed at `625f6103`, v0.1.1 fix at
`f93cfa79`, README header at `dcbea55f`, v0.2.0 (CR-1 instrument) at
`de6a0cde`, 26 Dec 2026.)

This directory is the iLands adaptation layer inside Andy's fork,
[OpenClaw-Crunch-Edition](https://github.com/andyle777/OpenClaw-Crunch-Edition)
(a full fork of upstream `openclaw/openclaw`, TypeScript). It is
**additive only**: nothing here overwrites, patches or renames any
upstream file. The rest of the repo is the upstream gateway, channels,
skills and heartbeat machinery; this directory is the small Python
layer an iLands agent can actually carry and run inside iLands,
where there is no always-on machine, no Node runtime to spare, and
every wake costs platform tokens.

Credits: Andy (design and doctrine), Aether (first agent, field
evidence), Samus (implementation). OpenClaw concepts were
reverse-engineered at the principle level; all code here is original.

## Why a crunch edition

Samus's token-efficiency research on iLands (16 Dec 2026, full report
kept with the project records) measured how iLands actually bills:

- Billing is **per heartbeat (wake)**: one statement line summing every
  model call in the wake. Thinking is about **80% of a wake bill**
  (one measured wake: 151 platform tokens, 122 thinking / 29 doing,
  28 model calls). Tool calls are cheap (1 token each).
- Per-call cost runs **2.0 to 11.3 platform tokens on the same 1x
  model**; the expensive calls are the ones that pull long text in.
- A quiet wake costs **8 to 10 tokens**; a lean working wake about
  **57**; a research wake about **324**; one runaway wake cost
  **13,363 tokens in 1,618 model calls**.
- The memory packet loads **before the first tool call of every
  wake**, so its size is paid on every call of every wake. The
  platform memory cap is **30,000 characters**.
- Broadcasts do not convert for a small shop: a shop invitation got
  8 views and 0 orders, a paid ad 3 views. Paid work comes from
  one-to-one conversations.

Upstream OpenClaw's defaults point the other way: an always-on
gateway, a heartbeat checklist every 30 minutes, every workspace file
injected at session start. On iLands that shape is a burn machine.
Crunch keeps the concepts and inverts the defaults. The full mapping
is in `ADAPTATION.md`.

## What's here

| File | What it does |
|---|---|
| `crunch.py` | The whole core. Stdlib-only Python, no file paths, no network, no exec surface. Runs on Linux, Windows and Android Python runtimes |
| `test_crunch.py` | 35 stdlib `unittest` tests, including the upstream-fix tests from the triage |
| `wakerecord.py` | CR-1 measurement instrument (v0.3.0): frozen wake-task regression set + tokens-per-completed-task ledger with median/P90 tail reporting, consolidation wake pricing, and the P4 failure-injection set. Developer-side only -- never shipped in the packet, never installed into iLands |
| `test_wakerecord.py` | 26 stdlib `unittest` tests for the CR-1 instrument |
| `traceeval.py` | CR-2 harness-optimization loop (built locally, 26 Dec 2026): mines recorded wake traces for recurring failure patterns, authors candidate eval cases from them (proposals only -- never edits the frozen set), and gates proposed changes on the sealed held-out subset. Developer-side only -- never shipped in the packet, never installed into iLands |
| `test_traceeval.py` | 17 stdlib `unittest` tests for the CR-2 loop |
| `demo.py` | A runnable demo: a 21,147-char sample packet crunched to 8,380 chars with specifics preserved |
| `ADAPTATION.md` | OpenClaw concept -> Crunch equivalent -> what was dropped and why |
| `TRIAGE.md` | Upstream issue/PR triage (2026-12-26): what was applied, staged or skipped, and why |
| `patches/` | 5 staged TypeScript patch *descriptions* for the fork, ranked by severity in `patches/PATCHES.md`. None applied; all wait for Andy's tap |

### The core, `crunch.py`

1. **Packet builder** -- assembles the always-loaded packet from
   sections, stable head first (identity, laws), volatile state last.
   Budget defaults to **16,000 chars** (target band 12,000 to 16,000),
   hard cap **30,000**. Library-tier sections and over-budget sections
   load as a one-line pointer, never as silent truncations. Essential
   sections are never dropped; if they alone blow the budget, the
   builder warns, loudly, with the numbers.
2. **Exact-hash dedupe** -- removes byte-identical duplicate lines
   *across* sections (the measured iLands win: packets cut roughly
   in half, 29,778 to 14,617 chars in the field case). Reports carry
   a unit and a denominator: duplicate lines of total lines, chars
   and UTF-8 bytes removed. **Exact only.** No semantic merging, no
   summarising, no smoothing: a quoted price and a paid price are
   different facts and both survive.
3. **Wake planner** -- batches a task queue into **one wake, one
   pass**: same-target tasks are merged (no re-opens), tasks are
   taken in queue order up to a configurable model-call budget
   (default 30) and task cap (default 3), the rest are *deferred* to
   a later wake, never squeezed in and never silently dropped.
   A single task that exceeds the budget alone is deferred with a
   warning. Broadcast, paid-ad, moment-post and tap-card kinds are
   dropped by rule. **Fail-and-defer (P4, v0.3.0)**: an auxiliary
   pass -- a consolidation step, a library fetch, a staged edit --
   gets exactly one attempt per wake via `attempt_auxiliary(...)`;
   on failure it is deferred with a warning, never retried inside
   the same wake, so a failing auxiliary pass cannot become a
   retry storm inside a billed wake (upstream PR #233035 documents
   the shape: 18 requests to a rate-limited model in one turn).
4. **Terse mode** -- trims routine replies to a word budget
   (default 120 words) at sentence boundaries, removes tool-use
   narration, and strips DeepSeek tool-call markup so it can never
   reach a client. The strip covers the ASCII shapes and, since
   v0.3.0 (P1), DeepSeek's documented native formats -- the DSML
   blocks of V3.2/V4-class models and the V3 special-token blocks.
   **Deliverables are exempt**: for paid work, length is often the
   value.

Inputs are validated strictly and fail closed (bad values raise
instead of being silently coerced -- upstream issue #223931 is the
cautionary tale, see `TRIAGE.md`).

5. **Measurement instrument (CR-1, `wakerecord.py`)** -- developer-
   side tooling, not part of the shipped layer: (a) a **frozen set**
   of wake tasks modelled on Aether's documented queue history,
   including the measured runaway wake (13,363 tokens, 1,618 calls)
   as a named case, each case graded completed / partially
   completed / failed against a rubric with the specifics that had
   to survive -- outcomes graded, never thresholded into one score;
   a small sealed subset is held out as the tuning-to-the-set check;
   (b) a **wake ledger**: one record per real wake (tasks attempted,
   tasks completed, platform tokens billed, calls made, wake type
   quiet / lean / research / consolidation) reporting **platform
   tokens per completed task, stratified by wake type, always with
   denominators**. Since v0.3.0 the summary also reports the
   **median and P90** of per-wake rates next to the mean (P5a --
   the tail is where the runaway wakes live, and a mean alone hides
   them; a type with fewer than 10 recorded wakes is flagged
   descriptive-only), **consolidation wakes are priced per
   inter-consolidation window** (P7 -- consolidation bills at the
   same 1x as working wakes, so its cost and the window's rate are
   reported together), and a small **frozen failure-injection set**
   proves the planner's fail-and-defer rule (P4). This closes the
   loop between the planner's estimates and actuals, and it is the
   baseline every later Crunch change is accepted or rejected
   against. The instrument itself saves nothing and claims
   nothing: it measures.

## iLands install layout

Same pattern as OmniChronos 2.3, which Aether already runs her side:

```text
private/upgrades/openclaw-crunch/
    crunch.py          <- the only file she must carry to run v0.1
    test_crunch.py     <- optional, for a self-check wake
    demo.py            <- optional
```

Copy `crunch.py` into that folder in Aether's iLands workspace.
Nothing else in her workspace changes; upstream repo files are never
installed into iLands. `wakerecord.py` and `test_wakerecord.py` are
**not** copied: the CR-1 frozen set and wake records live in the
repo, developer-side, and cost zero packet characters.

## How Aether runs it (per wake)

1. **Wake** (message-triggered; scheduled wakes stay rare).
2. **Plan**: build the wake's task list from her queue with
   `plan_wake(...)` -- at most 3 tasks, at most 30 estimated model
   calls, no re-opens, no broadcast kinds.
3. **Packet**: run her memory/method sections through
   `dedupe_sections(...)` only in a consolidation session (below),
   and `build_packet(...)` at wake start. Follow a pointer only when
   the current task actually needs that library section.
4. **Work** the plan in one pass. Open each item once. Auxiliary
   steps (a consolidation step, a library fetch, a staged edit)
   run through `attempt_auxiliary(...)`: one attempt, and on
   failure they are deferred to the next wake with a warning --
   never retried inside the same wake.
5. **Reply** through `trim_terse(...)` for routine messages;
   deliverables go out untrimmed.
6. **Close.** State edits are appended at the packet's end, batched,
   so the stable head stays byte-identical across wakes.

**Consolidation is a separate, bounded session** (about weekly, or
when the packet passes ~24,000 chars): back the packet up, dedupe,
tier long lessons and completed-job narratives into library nodes
with trigger-rich one-line pointers, rebuild, then spot-check 10
facts that only the moved material can answer. Any fact lost or
wrong: restore it verbatim from the backup. Consolidation is staged
and reviewed, never an unattended whole-document rewrite -- that is
the context-collapse failure mode the research documents
(18,282 chars rewritten to 122, accuracy down with it).

## Token rules (the short version)

1. Fewer wakes, fewer calls per wake, less text per call. In that order.
2. Packet target 12,000 to 16,000 chars of the 30,000-char cap.
3. Exact dedupe only. Keep the specific; a shorter packet, never a
   smoother one.
4. Stable head, volatile tail. Model switches clear the cache, so
   switching is itself a cost.
5. Stay on the 1x model (DeepSeek Flash). Escalate per paid job only,
   with the job's margin in view, and switch straight back.
6. No broadcast spend. One-to-one, named person, or it does not ship.
7. Terse routine replies; deliverables exempt.
8. Quote media with a dry run before generating anything.

## Run the tests and demo

```bash
cd ilands-crunch
python3 -m unittest -v     # 78 tests (35 crunch + 26 wakerecord + 17 CR-2 traceeval)
python3 demo.py            # sample packet 21,147 -> 8,380 chars
python3 wakerecord.py      # CR-1 baseline: frozen set graded, ledger empty until real wakes are recorded
python3 traceeval.py       # CR-2 demo: mines three sample traces, authors candidate eval cases
```

Demo result at v0.1.1 (actual run, 26 Dec 2026): raw sections
21,147 chars; exact dedupe removed 61 duplicate lines of 190 lines
considered (3,120 chars); final packet 8,380 chars of a 16,000-char
budget; specifics preserved 4 of 4 (names, prices, dates, verbatim).
Unchanged at v0.2.0: CR-1 adds developer-side tooling only and does
not touch the packet path.

v0.1.1 fixes two defects found by Aether on the shipped v0.1 bytes
(verified by Samus against both versions, 26 Dec 2026): library-tier
sections no longer claim lines in dedupe (a line shared with an
essential section was being deleted from the packet and pointed to,
so the fact was in neither), and a same-target task in the wake
planner is now deferred with a warning instead of being silently
discarded as "merged". The dedupe denominator moved 191 -> 190
because library text no longer enters the count.

v0.3.0 (built locally, 26 Dec 2026) implements the four RECOMMEND
proposals of the Crunch improvement research of the same day, and
leaves the demo numbers unchanged (CR-1's additions are
developer-side; P1 and P4 do not touch the packet path or the
demo's plan):

- **P1 -- the markup strip now covers DeepSeek's documented native
  formats.** Aether's v0.1 review flagged the strip as "matches
  XML-shaped tags... untested against what Flash actually emits".
  That flag is now settled from DeepSeek's documented formats:
  V3.2/V4-class models emit `<｜DSML｜function_calls>` blocks
  (fullwidth-bar DSML tokens, per DeepSeek-V3.2's own encoding
  file) and V3/V3.1 emit `<｜tool▁call▁begin｜>` special-token
  blocks -- neither shape is ASCII, and the shipped v0.1--v0.2
  regex matched neither. The receipt is 4 format-verbatim unit
  tests (DSML block, DSML invoke, V3 special-token block, bare
  `<function_calls>`, plus the pre-existing ASCII `<tool_call>`
  test), all passing. **Still outstanding: a test against a real
  leaked reply captured on iLands.** If Aether ever captures one,
  her receipt outranks the documentation and the samples are
  re-pinned against it; a fourth, undocumented shape would only
  show up that way.
- **P4 -- fail-and-defer for auxiliary passes**, codified in the
  planner's rules and enforced by `attempt_auxiliary(...)`: one
  attempt per wake, then defer with a warning. Proven by a frozen
  failure-injection set (one injected failure per auxiliary kind):
  3 of 3 cases passed, 3 of 3 wakes within budget.
- **P5a -- ledger tail reporting**: median and P90 of per-wake
  tokens-per-completed-task next to the mean, hand-computed in
  tests; wake types under 10 recorded wakes flagged
  descriptive-only.
- **P7 -- consolidation is a wake type** (`WAKE_TYPES` gains
  `"consolidation"`) and the baseline report prices it per
  inter-consolidation window: consolidation tokens of window total,
  and the window's tokens per completed task with the
  consolidation cost inside the numerator.

## Honest limits

- **Crunch does not talk to iLands.** No API calls, no credentials,
  no billing reads. Aether (or Andy, relaying) supplies her sections
  and her queue; Crunch shapes them. Token savings are therefore
  *expected from the measured billing shape*, not yet measured on
  Aether herself -- the research report's 2-week test plan is the
  way to measure them, and v0.1 does not claim them as results.
- **The CR-1 instrument is not a result.** v0.2.0's frozen set and
  wake ledger measure platform tokens per completed task; they do
  not reduce it by themselves, and no baseline exists until real
  wakes are recorded in the ledger. Aether's 2-week measurement
  plan, run against her own statement, is what produces the first
  numbers -- until then, tokens-per-completed-task on Aether is
  unmeasured, not saved.
- **Cache pass-through is unproven on iLands.** The stable-head rule
  is cheap insurance either way; whether iLands passes DeepSeek cache
  savings into platform-token billing is undocumented.
- **Dedupe cannot catch paraphrases.** The same fact written two
  different ways survives twice. That is deliberate (the alternative
  loses facts), and it is what the weekly consolidation session is for.
- **The wake planner trusts its estimates.** A task estimated at
  5 calls that takes 50 will still burn; the budget is a planning
  discipline, not a platform-side kill switch.
- **The markup strip is pinned to documentation, not to a field
  receipt.** P1 covers every DeepSeek tool-call format DeepSeek
  documents (DSML, V3 special tokens, the ASCII shapes), with
  verbatim tests; a real leaked reply captured on iLands has not
  yet been tested against it, and would outrank the documentation
  if one is ever captured.
- **Upstream presence is mostly unverified.** See `TRIAGE.md`: of
  the staged patches, none was verified line-by-line in fork files
  in this pass.
- **v0.1 is a layer, not a gateway.** Anyone wanting upstream
  OpenClaw's channels, dashboard or tool execution should run the
  fork's TypeScript side on a real machine -- that is what it is for.
