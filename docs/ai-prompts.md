# AI prompts

The prompts you actually used, in the order you used them, grouped by what you were trying to achieve. For each significant one: what you asked, what you got back, and what you had to correct.

Include at least one prompt that produced something wrong, and what you did about it.

If you did not use AI at all, say so here, and describe your process instead.

Tool: Claude Code (Claude Opus 5.5), run in the project folder.

## 1. Getting the assistant up to speed on the brief

### Prompt

> you remember the README

### What you got

It did not remember. My earlier session had been started from the parent folder, and nothing from it
carried over to a session in `BUSY-Project`. The assistant said so, read `README.md` and
`SUBMISSION.md`, and summarised the ten goals, the deliverables, and the fact that nothing was built
yet.

### What you corrected

This was the prompt that went wrong: I assumed context carried across sessions, and it doesn't. I
stopped relying on the assistant's memory and had it save a short project note instead (section 2).

## 2. Making context last across sessions

### Prompt

> where will you save it

> yes save it

### What you got

It explained that the note would go in Claude Code's per-project memory folder outside the repo, so
nothing would land in git history. It also said the note only loads for sessions started in this
exact folder. Then it saved a note saying what the project is, where the brief lives and the current
state.

### What you corrected

Nothing. I checked the location before approving the save.

## 3. Setting how we work: step by step, I give the go-ahead

### Prompt

> ok so we will go step by step as mentioned in the readme, and dont start doing anything or by
> yourself until i tell you so

> yes save it

### What you got

It agreed and asked whether to save the rule for future sessions. Once I said yes, it saved it to
memory.

### What you corrected

Nothing. I set this rule so that every step is one I chose and can explain.

## 4. Reading the docs stubs and committing to filling them as we go

### Prompt

> I want you to read each file in docs/ as we will fill them in the go save that in memory

> log the prompts so far in ai-prompts.md

> ok I wont need to tell you explicitly to log thiings in these stub files you should automatically
> put things in this file (dont pollute) which are relevent and which are needed here without my
> telling everytime

### What you got

It summarised what each of the five `docs/` files asks for and saved the rule "fill these in as we
go". Then it wrote this file. After the last prompt, it saved a standing rule to update these docs
automatically, with relevant entries only. This is the one exception to "wait for my go-ahead".

### What you corrected

Nothing in the output itself was wrong. The correction was to the working rule. After the first
two prompts, the assistant would only log when asked, and I'd have had to remember every time. The
third prompt changed that: keep these files up to date without being asked, but only with
entries that are relevant ("dont pollute"). That kept the docs being written during the work
rather than reconstructed at the end, which the brief asks for.

## 5. Architecture and stack

### Prompt

> ok now first lets decide the architecture basic flow of the program

> first give me a proper flow diagram

> what are the open decisions for me to make

### What you got

It produced a three-part design (browser → API server → Postgres) in which every rule lives on the
server. Every status change goes through one `transition()` function, and the status update and its
timeline entry are saved in the same transaction. It drew ASCII diagrams of the system, one approve
request and the report lifecycle, then listed 15 open decisions with a recommendation for each.

### Prompt

> I will answer these one by one , for first that is stack what are my options I like to work with
> python mostly

> I like fastAPI one now what are my options with fastAPI

> lets say this is getting too hectic which is the best option instead of python

> okay lets leave fastapi as it does not need async right now ? or do we

> are you sure async wont be a good and impressive factor lets say this needed to be a realtime app
> like to be deployed to be used by actual users would this need sync or async

> ok first lock in sync now django vs flask

> ok lets go with django now what about frontend

> ok lets go with B htmx and bootstrap

> ok lets go with render and neon

### What you got

It compared Django, Django + React, FastAPI and Flask, then the frontend, database-layer and sign-in
options within FastAPI. When I said the choices were getting hectic, it advised against leaving
Python. It said the problem was the number of decisions FastAPI leaves open, and suggested Django
because it comes with those decisions made. I pushed back on async, and it explained that async only
helps with long-lived connections. Sync got locked in as Decision 1. After a Django vs Flask comparison
I chose Django (Decision 2), then server-rendered templates with HTMX and Bootstrap (Decision 3),
then Render and Neon for hosting (Decision 4).

### What you corrected

I didn't accept "sync is fine" at first. I asked whether async would matter for a real, production
app with real-time needs, and only locked in sync after hearing why it wouldn't.

## 6. Checking the domain rules against the brief

### Prompt

> are these strictly in accordance with the README

### What you got

It went through all 11 proposed domain rules and checked each against the README text. Each was
marked as required by the brief, consistent with it, my interpretation, or an extra rule the brief
doesn't contain. It also found a visibility gap it hadn't listed: which of other people's reports an
approver can see.

### What you corrected

The assistant had told me earlier that the README only forbids approvers approving or rejecting their
own reports, and offered "can't mark your own report Paid" as its own proposal. Checking against the
text showed goal 1 explicitly says "or mark an approved one as paid — never their own", so it is a
requirement. I now ask for recommendations to be checked against the brief before I accept them.

> What I am thinking is to go with your reccomendation on all of them for now we can change them later
> also right?

I adopted all of the recommendations, with the README-check fixes applied (comments follow the
visibility rule). Recorded as Decisions 5 and 6 plus a short list of smaller rules. It flagged which
rules are cheap to change later (settings and permission checks) and which are costly (whether
Rejected is a status, currency, who assigns approvers).

## 7. Schema design

### Prompt

> ok now lets design the schema

> double check everything then write to schema.md

### What you got

It proposed six tables (users, reports, expense_lines, report_approvers, report_events,
alert_dismissals) with a split between database and application constraints, and flagged the design
choices: a stored total, one events table, a trigger for immutability, and per-approver dismissals.

### What you corrected

I asked it to double-check before writing anything, and the check found four real flaws in its own
first draft:
- The CHECK "a rejection or comment must have text" (`body <> ''`) let a NULL body through, because
  Postgres treats a check that evaluates to NULL as passing. Fixed with `body IS NOT NULL AND
  btrim(body) <> ''`.
- Django `choices` don't create database checks, so "the database enforces status, category and
  role" was only true with explicit `CheckConstraint`s, which are now listed.
- Email uniqueness was case-sensitive, so `A@x.com` and `a@x.com` could both register. It's now
  unique on `lower(email)`.
- Cascading deletes would have collided with the immutable timeline. FKs into reports and events are
  now ON DELETE PROTECT; users are deactivated and reports archived, never deleted.

It also added a check that every status-change event records both the old and new status (goal 9),
and noted that the dashboard's "by category" breakdown has to come from lines, since reports have no
category.

## 8. Planning the build and running it through agents

### Prompt

> ok now first divide the work into phases

> ok now what if I want to finish all of this ASAP (no cutting) can this project be completed in
> this sesssion alone or how many sessions would it take

> can we do the work parallely like you can start multiple sessions parallely would that be good

> ok skip the plan I will see in how many sessions to divide but I just want you to start a seperate
> session for each phase/feature and keep this as an orchaestrator session and commit at each
> meaningful point

> go with docker and start phase 1

> do we need these in phase cant we deploy at last

> ok I want you to start the next phase when it finishes and keep doing that until session usage
> reaches 90 prcent dont push above it

### What you got

It proposed eight build phases in dependency order. It also argued against running phases in
parallel: they share files and depend on each other, and the slow part is my review, not code
generation. The setup it agreed to has this session acting as an orchestrator that briefs one agent
per phase, in sequence. Each brief restates my rules (code style, plain commit messages, follow
`docs/schema.md`). The orchestrator checks the result and runs the tests before anything is pushed.
Deploying moved to the last phase, with a push to GitHub after each phase as a backup. It said it
can't read my usage meter, so I have to tell it when to stop.

### What you corrected

I rejected parallel agents after its explanation, and I moved deployment from phase 1 to the end. My
review of the phase 1 agent's output (12/12 tests passing, clean checks) found four small deviations
from the schema doc. The schema doc was updated to match:
- a redundant case-sensitive email index that Django requires,
- a regex in place of `btrim` for the blank-body check,
- PROTECT on the approver and dismissal links,
- the trigger raising `ProgrammingError`.

### Phases 2–7

Each phase was built by an agent from a brief written in this session. After each one, the
orchestrator read the key code, ran the whole test suite itself, and checked the commit messages
before pushing. All ten goals were built this way, ending at 78 passing tests. Decisions 10–12 and
the later smaller rules came from what these agents chose and reported, with the rejected
alternatives listed. Two notable catches:
- Phase 3's brief added an explicit owner check on every owner-only write. Once approvers could see
  other people's reports, "only owners can see it" no longer protected edits.
- Phase 7's agent pointed out that, with the chosen numbers (3 and 2 days), the "dismissed after the
  latest submission" condition can never decide anything. It was kept as a guard for other settings,
  and its test uses a longer return period so the condition is actually exercised.

## 9. Seed data, deploy and the browser click-through

### Prompt

> maybe using some tool like playwright or anything can you do all manual click through tests ?

### What you got

- A `seed_demo` command, written by an agent. Every change goes through the real rules, with the
  clock faked so the history is spread over eight weeks.
- A deploy on Render + Neon. The seed runs in the build command because the local network couldn't
  resolve Neon's hostname, and the seed does nothing once the demo users exist.
- A Playwright script that clicks through every feature as each demo user in headless Chromium,
  with screenshots: HTMX line edits without a page reload, the chart drawing, bulk results, the CSV
  download, alerts, and visibility.

### What you corrected

- The first deploy answered 400 Bad Request. The settings now also trust the hostname Render
  provides in `RENDER_EXTERNAL_HOSTNAME`, and ignore spaces in the host lists.
- The browser run found a bug that 78 tests had missed. An approver who rejected a report from its
  page landed on a 404, because the report goes back to Draft and approvers can't see others'
  drafts. One existing test even asserted the 404. Rejecting now returns to the approval queue
  with a confirmation message.

## 10. Writing the remaining docs

### Prompt

> I want you to write all the docs nothing I will write because I dont have time right now and also
> complete the later reversed thing

### What you got

- `architecture.md`, `plan.md` and `SUBMISSION.md`, written from the session log and the commit
  history.
- The **Later reversed** entry on Decision 5 (approver assignment moved from "part of submitting"
  to "any time while Draft").
- The missing "What you corrected" in section 4.

Times in `plan.md` and `SUBMISSION.md` were measured from the session log's timestamps rather than
guessed. The estimates are the ones made on Dec 9.

### What you corrected

The first draft of `plan.md` said "I reviewed them" about these docs, before any review had
happened. It was changed to say plainly that the wording is the assistant's. The reversed decision
was checked against git before it was written: the original wording is in `82a1b53`, and the
change in `7040b06`.
