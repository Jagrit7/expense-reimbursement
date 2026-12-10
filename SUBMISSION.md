# Submission

## Links

- **GitHub repository:** https://github.com/Jagrit7/expense-reimbursement
- **Live application:** https://expense-reimbursement-eihi.onrender.com/

## Notes for the reviewer

- **The first load can take about a minute.** The app runs on Render's free tier, which sleeps after
  15 minutes idle. It isn't broken, just waking up. The database is Neon's free tier, which wakes
  in about a second.
- **The demo data was seeded on Dec 10, 2026,** with payments spread over the eight weeks before
  that. The "paid per week" chart always shows the last eight weeks counted from today, so the
  further you are from Dec 10, the fewer seeded bars it shows. Marking an approved report Paid adds
  a bar for the current week.
- **What to look at first:**
  1. Log in as `approver@demo.com`. The **Alerts** badge shows stale reports.
  2. In the **Approval queue**, tick "Leadership summit, Washington" (Laura's own report) together
     with another report, then **Approve selected**. Each report gets its own result, and hers is
     named as refused because she owns it.
  3. Open "Audit committee travel", also hers: there is no Mark paid button, and the server refuses
     it anyway.
- **Every rule is enforced on the server.**
  - `reports/services.py` checks every write.
  - The database has check constraints, and a trigger that makes the timeline append-only.
  - Hidden buttons are only a convenience.
  - See `docs/architecture.md` for one request traced end to end.
- **Tests:** `python manage.py test` runs 80 tests against Postgres. Start the local database with
  `docker compose up -d` first.

## Demo credentials

The password for every account is **`demo1234`**.

| Role | Email | Name | Shows |
|------|-------|------|-------|
| Employee | `employee@demo.com` | Priya Raman | Reports in every state, a rejected one with its reason, drafts to edit and submit |
| Employee | `employee2@demo.com` | Daniel Okafor | A second employee, who sees only his own reports |
| Approver | `approver@demo.com` | Laura Chen | Stale alerts, the queue, her own reports that she can't decide or pay |
| Approver | `approver2@demo.com` | Marcus Webb | A second approver, the one who can decide Laura's reports |
| Approver | `approver3@demo.com` | Sofia Alvarez | A third approver |

## Stack

| Layer | What you used | Why |
|-------|---------------|-----|
| Frontend | Django templates, HTMX 2, Bootstrap 5, Chart.js (all from a CDN, no build step) | The server renders every page, so no rule can be bypassed from the browser. HTMX covers the interactive parts (lines, filters, dismissing alerts) with almost no JavaScript. One codebase, one deploy. (Decision 3) |
| Backend | Python 3.14, Django 6.1 (sync), gunicorn, WhiteNoise | I work in Python. Django has login, sessions, CSRF protection, the ORM, migrations, pagination and the admin built in, so the time went into the ten goals. Sync is enough for short database-bound requests. (Decisions 1–2) |
| Database | PostgreSQL: Neon in production, Docker locally | The constraints and the timeline trigger are Postgres-specific, so local development runs the same engine. Neon's free tier doesn't expire. (Decisions 4, 8, 9) |
| Hosting | Render free web service (app), Neon free tier (database) | Render deploys straight from GitHub and runs migrations and the seed in its build. All secrets are Render environment variables. (Decision 4) |

## Goal checklist

| # | Goal | Status | Notes |
|---|------|--------|-------|
| 1 | Accounts and roles | Done | Email and password login, employee and approver roles. An approver can never approve, reject or pay their own report: the server refuses it, and the tests cover it. |
| 2 | Expense reports | Done | Title and date range, edited only by the owner while Draft. Archive and restore keep the full history; archived reports leave the default list, with an "Archived only" filter. |
| 3 | Expense lines | Done | Date, amount, category from a fixed list, and description, editable only while Draft. The total is recalculated by the server in the same transaction; the client never sends it. |
| 4 | Lifecycle with rules | Done | Draft → Submitted → Approved → Paid. Reject needs a reason and returns the report to Draft. Every illegal move is refused with a message saying why. Rejected is an event, not a lasting status (Decision 6). |
| 5 | Assigned approvers | Done | Many-to-many. Every approver sees the full queue, plus an "Assigned to me" list. Only assigned approvers may decide (Decision 5). |
| 6 | Finding reports | Done | Search, status, owner and approver filters, sorting by submitted date, status or total, and pagination with a match count, all in SQL. |
| 7 | Bulk actions and CSV | Done | Each report is decided independently, with a result per report. Own reports are named as refused. CSV of approved reports awaiting payment, with formula-injection escaping. |
| 8 | Dashboard | Done | Awaiting approval, reimbursements due, approved and paid this week, breakdowns by status and by category, and an 8-week paid chart. Scoped to what the viewer can see. |
| 9 | Timeline | Done | Every status change (who, when, from, to, rejection reason), plus archive, restore and comments. A Postgres trigger blocks UPDATE, DELETE and TRUNCATE, including through the admin. |
| 10 | Stale-approval alerts | Done | Submitted for more than 3 days and assigned to you. The navbar badge shows the count. A dismissal is per approver, and the alert comes back after 2 days if the report is still undecided. Both numbers are settings. |

## How much time did you actually spend?

About **5 hours of working time** across three sittings, measured from the session log:
- ~1 hour on design (Dec 5);
- ~2 hours building and reviewing phases 1–7 (Dec 9);
- ~2 hours seeding, deploying, browser-testing and writing docs (Dec 10).

This is well under the 12-hour estimate. An AI agent wrote each build phase from my briefs, and I
reviewed and verified each phase before pushing it. `docs/plan.md` has the estimate for each phase
next to the actual time.

## What would you do next, with another 12 hours?

1. **Browser tests in CI.** The Playwright click-through that found the reject bug currently runs
   by hand from outside the repo. I'd commit it and run it, with the unit tests, in GitHub Actions
   on every push.
2. **Receipt uploads.** Attach an image or PDF to each line, stored in object storage (for example
   S3 or Cloudflare R2), since free hosts have no persistent disk. It's the biggest gap against the
   real email-and-photos process in the brief.
3. **Email notifications:** to approvers on submit, to the owner on reject or pay, and a daily
   digest of stale reports. This would use a background worker.
4. **A finance view:** a payment batch that marks several approved reports Paid at once and records
   a payment reference.
5. **Rejections on the dashboard.** They aren't a status (Decision 6), so the dashboard can't show
   them. I'd add a count of rejections over the period, taken from the timeline.
6. **Small UI fixes:** a collapsing navbar on phones, and line edits inline with HTMX instead of on
   a separate page.

## What are you least happy with in this codebase, and why?

- **The views were tested less than the rules.** Services and database rules are tested
  thoroughly, but one view-level bug survived all 78 tests. After rejecting a report from its page,
  the approver landed on a 404, and one test even asserted that 404 as correct. A real browser run
  caught it at the very end. It's fixed now, but the gap is real, and it's why browser tests are
  first in the list above.
- **Demo data ages.** The seed builds its history relative to the moment it runs, and it can't be
  re-run on a database that already has it, because the timeline can't be deleted. A reviewer weeks
  later sees a thinner chart. The fix would be a "reset demo" step that recreates the database,
  which I didn't build.
- **One alert condition never decides anything with the current settings.** Alerts keep a "dismissed
  after the latest submission" check so that a resubmitted report gets a fresh alert. With 3 days
  until stale and 2 days until reappearance, the 2-day rule already covers every case. It's kept on
  purpose for other settings, and documented in `docs/schema.md`, but it's code a reader has to
  think about.
- **`reports/tests.py` is a single file of about 900 lines.** It's organised into classes by
  feature, but it should be split into a package per area.
