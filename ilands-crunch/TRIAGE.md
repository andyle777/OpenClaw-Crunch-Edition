# Upstream triage -- openclaw/openclaw issues and PRs, 2026-12-26

Andy's order: "Use the issue reports and the PRs of the original to
fix and do your thang."

## Method and counts

Screened through the GitHub connector on 2026-12-26:

- **45 issue search results** across 3 priority queries (security
  label, security-impact label, token/context/memory/compaction),
  15 results per query, with overlap between queries.
- **20 open PRs** (the most recently updated page of the upstream
  open-PR list).
- **3 fork commits** read at the fork head to date it.

Fork head: `2f6f7667076f6116d68831d74e331e557849f535`, dated
**2026-12-26 00:01 UTC** (read from Andy's fork,
`andyle777/OpenClaw-Crunch-Edition`). Because the head is dated the
same day as this triage, "merged since the fork head" is an empty set
so far; candidates below are open upstream items, which is also why
most fork-presence entries read "likely present, unverified in fork
files" rather than verified. Nothing below was assumed present just
because it exists upstream.

From the screened items, **12 candidates** were recorded:
**6 applied** to the Crunch layer (one of them, #113701, confirms a
design decision already in the v0.1 core; one, #221870, is a Crunch
counterpart to a fix that is *also* staged for the fork), **5 staged**
as TypeScript patch descriptions (see `patches/`), **6 skipped** --
the lists overlap on #221870 (applied counterpart + staged) and on
#54508 (principle applied as a design rule, programme itself skipped).

## Applied to the Crunch layer (`crunch.py`, all tested)

| Upstream | What it fixes | Present in Crunch's world? | What Crunch does |
|---|---|---|---|
| Issue #223931 -- `approvals set` accepts unvalidated JSON, silently corrupting SQLite into fail-closed deny or downgrading security typos | Silent coercion of bad config is a security bug, not a convenience | Yes, as a class: any unvalidated section/task/budget value would flow into the packet or the wake plan | Strict validation everywhere: bad tier, empty name, negative call estimate, non-positive budget all raise `ValueError`. Test: `test_strict_validation_fails_closed` |
| PR #233233 -- DeepSeek tool markup leaks into replies when the model skips the wrapper | Clients see raw tool-call markup | Yes, directly: Aether runs DeepSeek Flash 1x | `trim_terse` strips `<tool_call>` / `<tool_response>` / `<function_call>` blocks from routine output and counts them. Test: `test_deepseek_tool_markup_stripped_from_routine_reply` |
| PR #233242 -- plugin guidance lost while a chat is being compacted | Compaction that drops instructions degrades every later turn | Yes, as a class: a packet diet that dropped the laws would be the same bug | Essential, low-priority (stable-head) sections are never deferred, and dedupe never rewords them. Test: `test_guidance_survives_compaction` |
| Issue #214681 -- compaction leaves no boundary in the transcript, so long-lived sessions reload their whole history | No boundaries means no partial reload | Yes: a packet without boundaries can only be loaded whole | Every section loads under an explicit `## name` boundary header; deferred sections load as a one-line pointer with their size. Test: `test_packet_has_explicit_section_boundaries` |
| Issue #221870 (Crunch counterpart) -- a compaction path started a tool the deny list excludes | Policy that only applies on the main path is not policy | Yes, as a class | The wake planner applies the dropped-kinds policy to every wake, consolidation wakes included. Test: `test_deny_policy_holds_for_consolidation_tasks`. The upstream TypeScript fix itself is staged as patch 002 |
| Issue #113701 -- large tool outputs exceed context, compaction cannot recover, sessions enter a failure loop | Unbounded work in one session is a runaway, not a task | Yes: a runaway iLands wake was measured at 13,363 platform tokens in 1,618 model calls (token research, 16 Dec 2026) | Already core Crunch design, kept and covered: per-wake call budget, single-task-over-budget deferred with a warning, packet hard cap flagged. Tests: `test_task_over_budget_alone_deferred_with_warning`, `test_hard_cap_flagged` |

## Staged as TypeScript patches (`patches/`, ranked in `patches/PATCHES.md`)

1. **#217825** (High) -- gateway accepts published placeholder credentials at startup; audit misses them too.
2. **#221870** (High) -- compaction respects `tools.deny`; `agent exec` honours legacy exec security settings.
3. **#219858** (Medium-high) -- security audit misses private-network fetch and cron webhook SSRF settings.
4. **#217966** (Medium-high) -- audit assumes loopback for an unset `gateway.bind` inside containers that bind 0.0.0.0.
5. **#233051** (Medium) -- 25 npm audit findings in stable/beta installs, including runtime parser paths.

All five: **unverified in fork files** (see Method), staged as
minimal diff descriptions, no upstream code copied, each waits for
Andy's tap.

## Skipped, with the why

| Upstream | Why skipped |
|---|---|
| Issue #54508 -- persistent tainting of external content, content-derived execution guardrails, exec risk classes | A large upstream product/security programme needing a maintainer decision (its own labels say so). Crunch adopts only its core principle as a design rule -- content is data, never code; `crunch.py` has no eval/exec/subprocess surface, enforced by `test_crunch_source_has_no_exec_surface` |
| Issue #231832 -- let bounded context engines opt out of the saved-history compaction guard | Upstream context-engine API shape; no equivalent surface in a 30k-char packet world |
| Issue #203483 -- memory-core hook to transform a memory file before chunking/indexing | That layer is Ether Memories' job on Aether's side, not Crunch's; duplicating it would fight the installed system |
| PR #232208 -- run shell commands with exactly the files and arguments approved | Crunch has no exec surface at all, so there is nothing to fix in the layer; relevant if the fork's exec tools are ever pointed at Aether's workspace |
| PR #191316 -- Android companion should say when a chat file is outside the allowlist | Upstream Android app behaviour, not the Python layer; the principle (name the limit plainly instead of failing silently) is already Crunch's warning style |
| Fork-head commit for PR #231624 -- scheduled runs falsely reported stuck while a sub-agent works | Already fixed **at** the fork head (verified: it is the head commit of Andy's fork). Nothing to apply or stage. Noted because it validates Crunch's choice to budget wakes by model calls, not wall-clock silence |

## Honest limits of this triage

- Presence at the fork head is verified only where it says so
  (the #231624 commit). The five staged items are open upstream and
  the fork head is current, so they are *likely* present, but nobody
  read the fork's TypeScript line-by-line for this pass.
- Search screening is keyword/label based: 45 issue results and
  20 PRs out of a much larger open backlog. This is a priority
  sweep, not an exhaustive audit.
