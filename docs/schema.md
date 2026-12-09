# Schema

Postgres (Neon), defined as Django models. All timestamps are `timestamptz` (Django `USE_TZ=True`),
primary keys are `bigint` (`BigAutoField`), and money is always **integer cents**, never floats.

Django also creates its own tables (`django_session`, `django_migrations`, auth groups/permissions,
admin log). They are not described here.

## Tables

### users

Custom user model from day one; Django recommends this, because switching later is painful. Email is
the login.

| Column | Type | Constraints |
|--------|------|-------------|
| id | bigint | PK |
| email | varchar(254) | NOT NULL, **unique case-insensitively** (`UNIQUE (lower(email))`). Django also requires a plain `unique=True` on the login field, so a redundant case-sensitive index exists too |
| password | varchar(128) | NOT NULL; Django password hash, never plain text |
| full_name | varchar(150) | NOT NULL |
| role | varchar(16) | NOT NULL, CHECK in (`employee`, `approver`) |
| is_active | boolean | NOT NULL. Users are deactivated, never deleted |
| is_staff, is_superuser, last_login, date_joined | Django defaults | for the admin panel |

An approver is also an employee: anyone can own reports, and the role only adds approver abilities.

### reports

| Column | Type | Constraints |
|--------|------|-------------|
| id | bigint | PK |
| owner_id | bigint | FK → users, NOT NULL, ON DELETE PROTECT |
| title | varchar(200) | NOT NULL (non-blank checked in app) |
| period_start | date | NOT NULL |
| period_end | date | NOT NULL, CHECK `period_end >= period_start` |
| status | varchar(16) | NOT NULL, CHECK in (`draft`, `submitted`, `approved`, `paid`) |
| total_cents | bigint | NOT NULL, default 0, CHECK `>= 0`. **Denormalised**, see below |
| submitted_at | timestamptz | NULL. Time of the **latest** submission; drives alerts and sorting |
| archived_at | timestamptz | NULL. NULL means active; a value means archived (and when) |
| created_at, updated_at | timestamptz | NOT NULL |

There is no `rejected` status: rejecting moves Submitted back to Draft and is recorded as an event
(Decision 6). Reports are never deleted, only archived.

### expense_lines

| Column | Type | Constraints |
|--------|------|-------------|
| id | bigint | PK |
| report_id | bigint | FK → reports, NOT NULL, ON DELETE PROTECT |
| date | date | NOT NULL |
| amount_cents | integer | NOT NULL, CHECK `> 0` |
| category | varchar(16) | NOT NULL, CHECK in (`travel`, `meals`, `lodging`, `supplies`, `transport`, `other`) |
| description | text | NOT NULL (non-blank checked in app) |

A line's date is not required to fall inside the report's period; the brief doesn't ask for it.

### report_approvers (the many-to-many join)

| Column | Type | Constraints |
|--------|------|-------------|
| id | bigint | PK |
| report_id | bigint | FK → reports, NOT NULL |
| approver_id | bigint | FK → users, NOT NULL |
| assigned_at | timestamptz | NOT NULL |

`UNIQUE (report_id, approver_id)`. Both FKs are ON DELETE PROTECT, as are the FKs in
`alert_dismissals`: users and reports are never deleted, so nothing should cascade.

### report_events (the timeline, append-only)

Status changes, archive/restore and comments share one table, so the timeline is a single ordered
query.

| Column | Type | Constraints |
|--------|------|-------------|
| id | bigint | PK |
| report_id | bigint | FK → reports, NOT NULL, ON DELETE PROTECT |
| actor_id | bigint | FK → users, NOT NULL, ON DELETE PROTECT |
| action | varchar(16) | NOT NULL, CHECK in (`submit`, `approve`, `reject`, `mark_paid`, `archive`, `restore`, `comment`) |
| from_status | varchar(16) | NULL, CHECK in the status list |
| to_status | varchar(16) | NULL, CHECK in the status list |
| body | text | NULL. The rejection reason or comment text |
| created_at | timestamptz | NOT NULL |

Checks:
- `action NOT IN ('reject','comment') OR (body IS NOT NULL AND body !~ '^\s*$')`. A reason or
  comment is required and can't be only whitespace (spaces, tabs or newlines). The explicit
  `IS NOT NULL` matters: a NULL body would otherwise make the check evaluate to NULL, which Postgres
  treats as passing.
- `action IN ('comment','archive','restore') OR (from_status IS NOT NULL AND to_status IS NOT NULL)`.
  Every status change records both the old and new status.
- **A Postgres trigger rejects every UPDATE, DELETE and TRUNCATE** on this table (Decision 8).
  Django surfaces the trigger's error as `ProgrammingError`, not `IntegrityError`. Because of the
  TRUNCATE block, `manage.py flush` and `TransactionTestCase` don't work; tests use `TestCase`.

### alert_dismissals

| Column | Type | Constraints |
|--------|------|-------------|
| id | bigint | PK |
| report_id | bigint | FK → reports, NOT NULL |
| approver_id | bigint | FK → users, NOT NULL |
| dismissed_at | timestamptz | NOT NULL |

Rows are only ever added, so every dismissal is kept. A stale report is hidden from approver X only
if X has a dismissal **after the report's latest `submitted_at`** and less than
`ALERT_REAPPEAR_DAYS` (2) old. A report that is rejected and resubmitted therefore starts with a
fresh alert. Dismissals apply only to the approver who made them. With the current settings (alert
after 3 days, return after 2) the "after the latest submission" condition can never decide the
outcome, because any dismissal under 2 days old is newer than a submission over 3 days old. It is
kept so the rule stays correct if the return period is ever set longer than the alert threshold.

### Indexes beyond the primary keys

Django automatically indexes every FK column. On top of that:

- `reports (status, submitted_at)`: the approval queue, alerts, the "awaiting approval" count
- `reports (total_cents)`: sorting by total
- `report_events (report_id, created_at)`: loading a timeline
- `report_events (action, created_at)`: dashboard "this week" counts and the paid-per-week chart
- `alert_dismissals (report_id, approver_id, dismissed_at)`: the alert check

## Relationships

```
users ──1:N── reports ──1:N── expense_lines
  │             ├──1:N── report_events ──N:1── users (actor)
  │             ├──1:N── alert_dismissals ──N:1── users (approver)
  └──── M:N via report_approvers ────┘
```

- **One-to-many:** user → owned reports, report → lines, report → timeline events, user → events
  they made.
- **Many-to-many:** reports ↔ approvers, through `report_approvers` (any number of approvers per
  report, any number of reports per approver).
- `alert_dismissals` also links a report and an approver, but it is a log (one row per dismissal,
  repeats allowed), not a membership table.

## Database constraints vs application rules

**The database guarantees the data is valid. The application decides who may do what.**

| Enforced by the database | Enforced by the application |
|--------------------------|-----------------------------|
| FKs and NOT NULL | Which status moves are allowed, and who may make each one (one `transition()` function) |
| Allowed values for status, category, action and role. Django `choices` don't create DB checks, so explicit `CheckConstraint`s are added | Approvers can't decide or mark Paid on their own report; only assigned approvers decide |
| `amount_cents > 0`, `total_cents >= 0`, period end ≥ start | Lines can be added, edited or removed only while the report is Draft |
| A rejection or comment has non-blank text | An assigned approver must have the approver role and not be the report's owner |
| Each approver assigned to a report at most once | Recalculating `total_cents` in the same transaction as every line change |
| Case-insensitively unique email | Visibility: owners see their own; approvers also see others' reports once submitted, never their Drafts |
| **Timeline rows can never be updated or deleted** (trigger) | A status change and its timeline event are written in one transaction |

**Why the line is drawn there:** permission rules depend on who is logged in and on several rows at
once (role, ownership, assignment, current status). That is awkward and hard to read as SQL
triggers, and the app has to produce a clear message for each refusal anyway. Rules about the data
itself must hold however it's written (admin panel, a script, a bug), so they live in the database.
The timeline is the exception that proves the rule: "nothing can edit history" is a promise about the
data, so the database enforces it.

## Deliberately denormalised

- **`reports.total_cents`**: could be `SUM(expense_lines.amount_cents)` when read. It's stored because
  goal 6 sorts and paginates by total on the server, and a stored indexed column makes that a plain
  `ORDER BY`. It can't drift: lines only change while the report is Draft, and every line change
  recalculates the total in the same transaction (Decision 7).
- **`reports.status`**: derivable from the latest status event, but the current state is read on
  almost every request, so it's kept on the report. The events table is the history.
- **`reports.submitted_at`**: derivable from the latest `submit` event, kept for the alert check and
  for sorting by submitted date.

## What breaks first at 100x the data

1. **Searching the report list.** `title ILIKE '%term%'` can't use a normal index and scans every
   report. Fix: a `pg_trgm` GIN index on `title`.
2. **Counting matches for pagination.** Every list page runs `COUNT(*)` over the filtered rows as
   well as fetching one page, and deep `OFFSET` pages get slower. Fix: keyset pagination, or an
   approximate count past a threshold.
3. **The dashboard.** Its aggregates scan `report_events` and `expense_lines` on every page load. The
   `(action, created_at)` index helps the weekly numbers; next would be caching the dashboard for a
   minute or keeping a small weekly summary table.
4. **Neon's free tier** (0.5 GB storage) would fill up before any of the above became painful.
