# Decisions

Log the decisions that actually shaped this codebase — the ones where a real alternative existed and
you picked one. At least five entries. For each: what you chose, what you rejected, and why. At least
one entry must be a decision you later reversed — say what changed your mind. It can be any entry
below, not necessarily the last one; add a **Later reversed:** line to whichever one it is.

## Decision 1 — Synchronous request handling, not async

- **Chose:** plain synchronous request handling, scaled by running more worker processes when needed.
- **Rejected:** an async stack (async FastAPI with an async database driver), chosen because it seemed
  more modern or impressive.
- **Why:** each request does a few milliseconds of database work and returns. Async only helps when
  the server holds many slow, long-lived connections (websockets, streaming, slow external APIs), and
  this app has none. Even at real-company scale the database is the bottleneck, and async doesn't
  make the database faster. If something needs to feel live, such as the alert badge, polling every
  30–60s is enough for approvals that take days. True real-time updates would be the point to revisit
  this.

## Decision 2 — Django as the backend framework

- **Chose:** Django (sync, see Decision 1).
- **Rejected:** FastAPI and Flask.
- **Why:** I work mostly in Python, so the choice was between Python frameworks. FastAPI leaves login,
  sessions, migrations, admin and the frontend for me to choose and build, and Flask needs about five
  extensions to get to the same place. Each of those is a choice I'd have to make and explain, and the
  time comes out of the ten goals. Django comes with them built in: password hashing, sessions, CSRF
  protection, the ORM with migrations, `Paginator`, aggregate queries, `transaction.atomic` and the
  admin panel. It also gives the codebase a standard structure reviewers will recognise. The cost is
  that some behaviour happens out of sight, so I need to be able to explain what it does for me.

## Decision 3 — Server-rendered templates with HTMX and Bootstrap, no SPA

- **Chose:** Django templates with HTMX for partial page updates and Bootstrap for styling, both
  loaded from a CDN with no build step. Chart.js (CDN) draws the dashboard chart from numbers the
  server computes.
- **Rejected:** plain templates with full page reloads (bulk actions, filters and dismissing alerts
  would feel clunky), and Django REST Framework with React (two codebases, a build step and
  cross-origin or token handling, roughly 3–4 of the 12 hours spent on plumbing).
- **Why:** the browser only ever receives HTML the server has already rendered, so no check can be
  bypassed from the client. That is the clearest way to meet the README's "enforced on the server".
  HTMX covers the interactive parts (bulk selection with per-report results, live filters, dismissing
  alerts) with almost no JavaScript, and the whole app deploys as one service. A React-style UI isn't
  what the brief scores.

## Decision 4 — Render for the app, Neon for Postgres

- **Chose:** the Django app on Render's free web service and the database on Neon's free Postgres.
  Django reads the connection string from a `DATABASE_URL` environment variable, and WhiteNoise serves
  static files.
- **Rejected:** Render's free Postgres (it expires after about 30 days, possibly before reviewers look),
  Supabase (free projects pause after about a week with no activity), and PythonAnywhere (doesn't
  sleep, but its free tier has no Postgres and blocks the outside connection to a hosted database).
- **Why:** Neon's free tier doesn't expire and wakes from idle in about a second, and Render deploys
  straight from GitHub. The cost is that Render sleeps after about 15 minutes idle, so the first load
  takes about a minute. That gets noted in `SUBMISSION.md`.

## Decision 5 — Only assigned approvers can decide a report

- **Chose:** any approver can see the full queue of submitted reports, but only an approver assigned
  to a report can approve or reject it (and never if they own it). Marking an approved report Paid is
  open to any approver except the owner.
- **Rejected:** letting any user with the approver role decide any report.
- **Why:** the brief is ambiguous here. Goals 1 and 4 say a user with the approver role may approve or
  reject, but goal 5 calls assigned approvers "eligible", and goal 10 limits dismissing alerts to
  reports "assigned to them". If any approver could decide, assigning approvers would only be a label.
  Because of this, the owner must assign at least one approver when submitting, or a report could
  never be decided.
- **Later reversed:** the first design had the owner pick approvers *as part of* submitting, so the
  submit form chose approvers and changed the status in one step. Building the lifecycle (phase 3)
  changed this to a separate action: the owner assigns approvers on the report page at any time
  while it is Draft, and submit only checks that at least one is assigned. Three things changed my
  mind:
  - Folding approvers into submit would have given `transition()` an extra argument used by only
    one of its four moves, and bulk actions call the same function.
  - A rejected report comes back to Draft, and the owner may need to change approvers before
    resubmitting. A separate action handles that with no special case.
  - The refusal is clearer. "Assign at least one approver before submitting" is just another
    submit rule, next to "add at least one line".

  The original wording is in commit `82a1b53`. The change is recorded in `7040b06`.

## Decision 6 — Rejected is a recorded event, not a status a report stays in

- **Chose:** rejecting sends the report straight from Submitted back to Draft. The timeline records the
  rejection (who, when, the required reason), so the history shows it.
- **Rejected:** a lasting Rejected status that the owner has to reopen.
- **Why:** goal 4 says a rejected report "then returns to Draft", where the owner edits and resubmits.
  Making it a status adds an extra step that serves no purpose. The cost is that the dashboard's
  status breakdown never shows Rejected, so rejections there are counted from the timeline instead.
  Of all the domain rules this is the most expensive to change later, because it decides which
  statuses exist.

## Decision 7 — Store the report total instead of summing lines when read

- **Chose:** a `total_cents` column on `reports`, recalculated in the same transaction as every line
  add, edit or delete.
- **Rejected:** computing `SUM(amount_cents)` from the lines every time a report is read.
- **Why:** goal 6 sorts and paginates by total on the server. A stored, indexed column makes that a
  plain `ORDER BY ... LIMIT`, instead of aggregating every report's lines before it can sort. The
  usual risk of a stored total, drifting out of step with its lines, is small here because lines can
  only change while the report is Draft, and the client never sends a total.

## Decision 8 — A database trigger makes the timeline immutable

- **Chose:** a Postgres trigger on `report_events` that rejects every UPDATE, DELETE and TRUNCATE.
- **Rejected:** relying only on the app having no edit or delete code, or on database permissions
  (Neon's free tier gives the app a single owner role, so revoking rights from it isn't practical).
- **Why:** goal 9 says nothing in the timeline can be edited or deleted, "including by approvers".
  Code-level protection doesn't cover the Django admin, a management script or a future bug. A
  trigger makes it a property of the data itself. The FKs pointing at the timeline use ON DELETE
  PROTECT, so deleting a user or report fails loudly instead of trying to cascade into history.

## Decision 9 — Postgres in Docker for local development

- **Chose:** a Postgres container (`docker-compose.yml`, port 5433 because a native Postgres already
  uses 5432 on my machine); the Django app itself runs directly on the host.
- **Rejected:** SQLite locally (the timeline trigger and several checks are Postgres-specific, so
  local behaviour would differ from production), and a Neon dev branch (needs the internet and the
  account before any code exists).
- **Why:** local development should run the same database engine as production, so the database
  rules are tested where they actually live.

## Decision 10 — Write rules in one services module, each write under a row lock

- **Chose:** views stay thin and call `reports/services.py`, where every write locks the report row
  (`select_for_update`), checks the rule, writes, and recalculates the total or records the timeline
  event, all in one transaction. A refusal raises `RuleError`, which views show as a message.
- **Rejected:** checks inside each view, and checks without a lock.
- **Why:** the same rules ("only while Draft", "only the owner") are needed by several views now and
  by bulk actions later, so they live in one place. Without the lock, a submit and a line edit
  arriving together could both pass their status check. The admin's expense-line screen is read-only
  for the same reason: editing a line there would skip the total recalculation and the draft-only rule.

## Decision 11 — One transition function, checking who before what

- **Chose:** a single `transition(report, action, user, reason)` driven by a `MOVES` table (action →
  required status, new status). It checks who may act (owner, approver role, not own report,
  assigned) *before* checking the status, and every refusal carries a short code (`own_report`,
  `not_assigned`, `wrong_status`, ...) as well as a message.
- **Rejected:** a separate view or function per action, and checking the status first.
- **Why:** goals 4 and 7 need exactly the same rules, and one function means bulk actions can't drift
  from single actions. Checking who first means a bulk result can say "this was your own report" even
  when the status is also wrong, which is exactly what goal 7 asks to be named. The codes let bulk
  results be grouped without parsing messages.

## Decision 12 — Bulk actions decide each report independently

- **Chose:** bulk approve/reject calls `transition()` once per selected report, each in its own
  transaction, and returns a result per report: succeeded, refused because you own it, or refused for
  another reason. Ids you can't see are reported as "not found".
- **Rejected:** one transaction around the whole batch (all or nothing), and a separate bulk code
  path.
- **Why:** goal 7 expects a mixed outcome. An approver's own report in the selection should be named
  and skipped, not cancel the rest. Reusing `transition()` means bulk can never allow something a
  single action wouldn't. Saying "not found" rather than "not visible" avoids revealing that a report
  exists. The CSV export escapes cells starting with `=`, `+`, `-`, `@` so a title can't run as a
  spreadsheet formula.

## Smaller rules adopted (filling gaps the brief leaves open)

- An approver can't mark their own report Paid. This is required by goal 1 ("never their own").
- Approvers see other people's reports once submitted (Submitted, Approved, Paid), never their Drafts.
- The owner assigns approvers on the report page at any time while it is Draft; submitting is
  refused until at least one is assigned (see Decision 5, which this reversed). Only users with the
  approver role, never the owner.
- After rejecting from a report's page, the approver goes back to the approval queue with a
  confirmation message, because the report is a Draft again and is no longer visible to them. The
  browser click-through found that this used to end on a 404.
- Submitting also needs at least one expense line, and an archived report must be restored first.
- An approved report that the owner archived can still be marked Paid: archiving only hides it from
  the owner's default list, and the company still owes the money.
- Only the owner archives or restores a report, and not while it is Submitted, so a report can't be
  hidden from its approvers mid-review.
- Stale alert after more than 3 days in Submitted. A dismissed alert returns 2 days later if the
  report is still undecided. Both numbers are settings.
- Categories: Travel, Meals, Lodging, Supplies, Transport, Other.
- One currency, with amounts stored as integer cents (multi-currency is a stretch goal).
- "This week" starts Monday, UTC.
- The dashboard shows only what the viewer can see: an employee's figures cover their own reports,
  an approver's cover their own plus everyone's non-draft reports. Archived reports count everywhere
  on it, so the category totals add up to the status totals. The category breakdown comes from
  expense lines, because reports have no category of their own.
- Dismissing a stale alert hides it only for the approver who dismissed it, and only for that
  submission: a resubmitted report starts with a fresh alert.
- The owner or an approver can comment, but only on reports they can see, so approvers can't comment
  on someone else's Draft.
