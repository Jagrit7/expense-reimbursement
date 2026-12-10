# Plan

## How I broke the work into sessions

I worked in three sittings, with Claude Code as the assistant throughout (see `ai-prompts.md`):

| Sitting | Date | What happened |
|---|---|---|
| 1. Design | Dec 5 | Read the brief and set the working rules: step by step, nothing happens without my go-ahead, docs filled in as we go. Picked the stack one decision at a time (Decisions 1–4). Checked the domain rules against the brief (Decisions 5–6). Designed and double-checked the schema. No code. |
| 2. Build | Dec 9 | Split the build into eight phases. Built phases 1–7, which cover all ten goals. |
| 3. Finish | Dec 10 | Phase 8: demo seed data, deploy, browser click-through, these docs. |

Inside the build, each phase was handed to a separate agent with a written brief. The brief
restated the rules: code style, tests run with `TestCase`, no pushing, which files not to touch.
The main session acted as the reviewer. After each phase it read the key code, ran the whole test
suite itself, and checked the commit messages. Only then was the phase pushed. Phases ran one at a
time, not in parallel, because each one built on the previous one's models and services.

## What order I built in, and why

| Phase | Built | Goals |
|---|---|---|
| 0 | Design: stack, domain rules, schema | — |
| 1 | Project skeleton, custom user with roles, **all models and database constraints**, timeline trigger, login | 1 (part), groundwork for all |
| 2 | Owner pages for reports and lines, server-calculated total, archive and restore | 2, 3 |
| 3 | `transition()`, approver assignment, visibility for approvers, timeline and comments, queue and "assigned to me" | 4, 5, 9, rest of 1 |
| 4 | Report list: search, filters, sorting, pagination with a count | 6 |
| 5 | Bulk approve and reject, CSV of reimbursements due | 7 |
| 6 | Dashboard and chart | 8 |
| 7 | Stale alerts, dismissal and reappearance, navbar badge | 10 |
| 8 | Seed data, deploy, click-through, docs | — |

Why this order:
- **The schema went first, all at once.** It was already designed and checked, and the rules
  that live in the database (constraints, the timeline trigger, `PROTECT` foreign keys) apply to
  every goal. One migration set was simpler than patching tables phase by phase.
- **Phase 3 is the core.** Goals 4, 5 and 9 share one function. Every status change writes a
  timeline event and depends on assigned approvers, so building them apart would have meant
  coming back to redo the first one. Most of the rule tests were written here.
- **Goals 6, 7, 8 and 10 come after the core** because they all read statuses, assignments and
  timeline events. Bulk actions (phase 5) reuse `transition()` rather than adding a second path,
  which only works once that function exists.
- **Alerts came last** because they depend on everything before them: `submitted_at`,
  assignments, decisions. They also have the most edge cases (reappearance, per-approver
  dismissal, resubmission).
- **The deploy came last as well.** The first plan put a bare deploy in phase 1. I moved it to the
  end and kept pushing to GitHub after every phase instead. The cost showed up in phase 8, where
  two deploy problems were hit late (below). Both were small.

## What I estimated versus what it took

The estimates were made on Dec 9, assuming 2-hour sittings and the brief's 12-hour budget:

| Phase | Estimated | Actual |
|---|---|---|
| 0. Design | (already done) | ~1 h on Dec 5 |
| 1. Foundation (with a deploy, as first planned) | 2 h | under 1 h, without the deploy |
| 2. Reports and lines | 1.5 h | |
| 3. Lifecycle and timeline | 2.5 h | |
| 4. Report list | 1.5 h | phases 2–7 together: about 1.5 h of wall-clock, including my review |
| 5. Bulk and CSV | 1 h | |
| 6. Dashboard | 1.5 h | |
| 7. Alerts | 1 h | |
| 8. Finish | 1 h | ~2 h |
| **Total** | **~12.5 h** | **~5 h**, measured from the session log |

What the numbers mean:
- **The build was much faster than estimated**, because an agent wrote each phase while I directed
  and reviewed it. The estimates assumed writing the code by hand. The time that did not shrink
  was reviewing, which is why each phase ended with the full test run and a read of the key code
  before pushing.
- **The finish phase ran about double.** Seeding Neon from my machine failed because my network
  couldn't resolve Neon's hostname, so the seed moved into Render's build command. The first
  deploy answered 400 Bad Request, until the settings also trusted Render's own hostname. And the
  browser click-through, run with Playwright, found a real bug: rejecting from a report page landed
  on a 404. The 78 tests had missed it.

## What I cut when I ran short

None of the ten goals was cut or left partial. What was dropped or deferred:
- **The early deploy**, as above.
- **Running phases in parallel.** It was considered and rejected, because each phase depends on the
  last one's code.
- **Stretch goals:** receipt uploads, multi-currency, email notifications. None was attempted. The
  brief says doing the ten well beats doing more.
- **A collapsing navbar on phones.** On a narrow screen the nav items squeeze together instead of
  folding into a menu. It works, but it looks cramped.
- **My own hand-written docs.** I was short of time at the end, so I asked the assistant to write
  the remaining docs (this file, `architecture.md` and `SUBMISSION.md`) from the session log and
  the commit history, so their wording is the assistant's.
