# Architecture

## The moving pieces

There are three pieces: the browser, one Django app and one Postgres database.

```
Browser ──HTTPS──▶ Render (TLS) ──▶ gunicorn ──▶ Django app ──SQL over TLS──▶ Neon Postgres
  HTML from the server                            templates, rules,           tables, constraints,
  + HTMX, Bootstrap, Chart.js (CDN)               WhiteNoise for static       timeline trigger
```

- **Browser.** It receives only HTML that the server has already rendered. Three libraries load
  from a CDN with no build step:
  - **HTMX** swaps parts of a page: expense lines, list filters and pagination, alert dismissal.
  - **Bootstrap** handles layout.
  - **Chart.js** draws the paid-per-week chart from numbers the server computed and embedded in the
    page with `json_script`.

  The browser holds no business logic, so hiding a button is only for convenience. Every rule is
  checked again on the server (Decision 3).
- **Django app.** One process type, run by gunicorn. Inside it:
  - **`accounts`**: the custom `User` model. Login is by email (case-insensitive), and each user has
    a role, employee or approver. Login and logout use Django's own views and session cookies.
  - **`reports/models.py`**: reports, expense lines, report approvers (the M:N link), the timeline
    (`ReportEvent`) and alert dismissals.
  - **`reports/services.py`**: **every write goes through here** (Decision 10). Each function locks
    the report row, checks the rule, writes, and records the timeline event, all in one
    transaction.
    - A refusal raises `RuleError(message, code)`.
    - `transition()` is the single path for submit, approve, reject and mark paid (Decision 11).
    - `bulk_transition()` calls it once per report (Decision 12).
    - `visible_reports(user)` is the single definition of what a user may see. Every view starts
      from it, so a report you can't see returns 404 rather than 403, which doesn't reveal that it
      exists.
  - **`reports/dashboard.py`**: the dashboard figures, all aggregated in the database and scoped to
    `visible_reports`.
  - **`reports/views.py`**: thin function-based views. They parse the request, call a service,
    turn a `RuleError` into a flash message, and render or redirect.
  - **`reports/forms.py`**: input validation. That includes the list's filter and sort form, so
    search, filtering, sorting and pagination all happen in SQL.
  - **`reports/context_processors.py`**: puts the alert count on every page for the navbar badge.
  - **`seed_demo` command**: creates the demo users and reports through the same services, with a
    faked clock so the history spans eight weeks.
- **Postgres.** It is a second line of defence, not just storage:
  - Check constraints cover status, category, role, positive amounts and the period dates.
  - A case-insensitive unique email.
  - Foreign keys with `PROTECT`.
  - A trigger that blocks every UPDATE, DELETE and TRUNCATE on `report_events` (Decision 8).

  See `schema.md` for which rule lives where.

## Where each piece runs

| Piece | Production | Local development |
|---|---|---|
| Django app | Render free web service (Ohio), started with `gunicorn config.wsgi` | `manage.py runserver` on the host |
| Static files | served by the app itself through WhiteNoise, after `collectstatic` | Django's static view, with `DEBUG=True` |
| Database | Neon free Postgres, `us-east-2` (Ohio), direct (non-pooled) connection | Postgres 17 in Docker (`docker-compose.yml`, port 5433) |
| CDN libraries | jsDelivr | same |

**Deploys.** Render redeploys on every push to `main`. The build command runs
`pip install`, `collectstatic`, `migrate` and `seed_demo`. The seed does nothing once the demo
users exist, so it is safe to run on every deploy.

**Secrets.** Every secret comes from environment variables set in Render's dashboard:
`DATABASE_URL`, `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`. None are in the repository.
On Render the app refuses to start without `SECRET_KEY`. It also adds Render's own
`RENDER_EXTERNAL_HOSTNAME` to the allowed hosts.

## One request end to end: an approver approves a report

1. **The click.** Laura opens a submitted report she is assigned to and clicks **Approve**. The
   browser sends `POST /reports/42/transition/` with `action=approve`, her session cookie and the
   CSRF token from the form.
2. **Into the app.** Render terminates TLS and forwards the request to gunicorn, which hands it to
   Django.
3. **Middleware.**
   - WhiteNoise passes it on, because it isn't a static file.
   - The session and authentication middleware load Laura from her session.
   - The CSRF middleware checks the token, and checks the `Origin` header against
     `CSRF_TRUSTED_ORIGINS`.
4. **The view.**
   1. `report_transition` runs behind `login_required` and `require_POST`.
   2. `get_report()` looks the report up inside `visible_reports(laura)`. If she couldn't see it, the
      request would stop here with a 404.
   3. The view calls `services.transition(report, "approve", laura)`.
5. **The rule, in one transaction.**
   1. Re-read the report with `SELECT … FOR UPDATE`, so a concurrent action waits.
   2. Look up the move: approve takes Submitted to Approved.
   3. Check **who** first:
      - Is Laura an approver?
      - Is it her own report? If so, refuse with `own_report`.
      - Is she assigned? If not, refuse with `not_assigned`.
   4. Then check **what**: is the report Submitted? If not, refuse with `wrong_status`, naming the
      current status.
   5. Update `reports.status`, and insert a `report_events` row: Laura, approve, Submitted →
      Approved, the time.
   6. Commit. From then on, the trigger refuses any change to that row.
6. **The response.**
   - The view redirects to the report page. On a refusal it would add the `RuleError` message
     first.
   - The browser follows the redirect. The `GET` renders the report with its timeline, now ending in
     "Approve · Submitted → Approved", and any flash message.
   - The navbar badge is recomputed for this request, so a stale alert on this report has gone.
7. **Elsewhere.** The approval queue, the reimbursements-due figure and the CSV export all read the
   new status the next time they are loaded. Nothing is cached or pushed.

Bulk approve follows the same path. The only difference is that `bulk_transition()` calls
`transition()` once per selected report and the response lists each result. A rejection
redirects to the approval queue instead of the report: the report is a Draft again, and approvers
can't see other people's drafts.

## What I decided not to build, and why

- **Receipt uploads.** The brief doesn't require them. Free hosts have no persistent disk, so
  uploads would also need object storage, another service and another secret. Lines carry a
  description instead.
- **Self sign-up, password reset and email.** Accounts come from the seed command or the Django
  admin. Reset and notifications would need an email provider, and none of the ten goals depends
  on them.
- **A separate finance role.** Any approver except the owner can mark a report Paid, which the brief
  allows. A finance role would be a third role with its own rules, for no goal.
- **A REST API and a separate frontend.** Server-rendered HTML with HTMX covers every interactive
  part with one codebase, one deploy and no token handling (Decision 3).
- **Background jobs.** Stale alerts are computed when a page is read: one query compares
  `submitted_at` with the dismissals. Nothing needs a scheduler, which a free host wouldn't keep
  awake anyway.
- **Real-time updates.** Approvals take days. The badge refreshes on every page load, which is
  enough (Decision 1).
- **Multi-currency.** This is a stretch goal. Amounts are integer cents in one currency.
- **Timeline entries for line edits.** The timeline records lifecycle moves, archive and restore,
  and comments. Lines can only change while a report is Draft, before anyone else can see it, so
  their history adds little for a reviewer.
