# AI prompts

**Tool:** Claude Code (Claude Opus 5.5), run in the project folder.

**How I used it.**
- **I made the decisions.** I chose the stack, the domain rules and the build order, and each is
  recorded in `decisions.md` with the alternatives I rejected.
- **The assistant did the rest under my direction.** It proposed options, drafted the schema, and
  wrote code: in each build phase an agent worked from a brief I approved.
- **Nothing was pushed until it was verified.** That meant reading the key code, running the full
  test suite, checking the work against the brief, and finally clicking through the app in a real
  browser.

**Where the AI was wrong and what I did:**
- **A rule misread from the brief** (section 3).
- **Four flaws in its own first schema** (section 4).
- **A redirect bug that every test missed** (section 6).

**About this file.**
- Prompts are quoted exactly as I typed them, typos included.
- They are in order, grouped by goal.
- Housekeeping prompts are left out, such as confirmations ("yes save it") and session management.

## 1. Setting up how we work

> you remember the README

**What went wrong:** I assumed the assistant carried context over from an earlier session. It
didn't, because that session had been started from a different folder. It said so, re-read the
brief, and summarised the ten goals and the deliverables.

**What I changed:** I set up working rules that don't depend on the assistant's memory:

> ok so we will go step by step as mentioned in the readme, and dont start doing anything or by
> yourself until i tell you so

> ok I wont need to tell you explicitly to log thiings in these stub files you should automatically
> put things in this file (dont pollute) which are relevent and which are needed here without my
> telling everytime

The rules were:
- Every step waits for my go-ahead, so each one is a choice I made and can explain.
- The project state is kept in a short note outside the repo.
- The five `docs/` files are updated during the work, with relevant entries only, rather than
  written from memory at the end.

## 2. Architecture and stack

> ok now first lets decide the architecture basic flow of the program

> first give me a proper flow diagram

> what are the open decisions for me to make

**What I got:**
- A three-part design (browser, server, Postgres) with every rule enforced on the server.
- One `transition()` function for every status change, with the timeline entry written in the same
  transaction.
- ASCII diagrams of the system, a request and the report lifecycle.
- 15 open decisions, each with a recommendation.

I then worked through the decisions one at a time:

> I will answer these one by one , for first that is stack what are my options I like to work with
> python mostly

> I like fastAPI one now what are my options with fastAPI

> lets say this is getting too hectic which is the best option instead of python

> are you sure async wont be a good and impressive factor lets say this needed to be a realtime app
> like to be deployed to be used by actual users would this need sync or async

> ok first lock in sync now django vs flask

> ok lets go with django now what about frontend

**How it went:**
- **FastAPI.** I started there. Comparing the frontend, ORM and login options it leaves open showed
  the real cost: every one of those is a decision I'd have to make and defend.
- **Async.** I didn't accept "sync is fine" at face value. I asked whether a real production app
  with real-time needs would change the answer. The answer was no: async helps with many
  long-lived connections, and this app's requests are short and database-bound. Only then did I
  lock in sync.
- **The resulting decisions:**
  - Decision 1: sync.
  - Decision 2: Django, which has login, sessions, migrations and the admin built in.
  - Decision 3: server-rendered templates with HTMX and Bootstrap.
  - Decision 4: Render and Neon, chosen because the other free tiers expire or pause.

## 3. Checking the domain rules against the brief

> are these strictly in accordance with the README

**What I got:** each of the 11 proposed rules was checked against the README text. Each was marked
as required by the brief, consistent with it, an interpretation, or an addition. The check also
found a gap the proposal had missed: which of other people's reports an approver can see.

**What was wrong:** earlier, the assistant had told me the brief only forbids approvers *approving
or rejecting* their own reports, and offered "can't mark your own report Paid" as its own idea.
The check showed goal 1 says outright: "or mark an approved one as paid — never their own". So it
is a requirement, not an option. Since then I have recommendations checked against the brief before
I accept them.

> What I am thinking is to go with your reccomendation on all of them for now we can change them later
> also right?

**Outcome:**
- I adopted the rules, with the corrections applied, as Decisions 5 and 6 plus a list of smaller
  rules.
- I asked which rules would be expensive to change later. Whether Rejected is a status, the
  currency, and who assigns approvers were flagged as costly. Settings and permission checks were
  flagged as cheap.

## 4. Schema design

> ok now lets design the schema

> double check everything then write to schema.md

**What I got:**
- Six tables, with a split between constraints enforced by the database and rules enforced by the
  application.
- The trade-offs flagged: a stored total, one events table, a trigger for immutability, and
  dismissals per approver.

**What was wrong:** I asked for a double-check before anything was written. It found four real
flaws in the first draft:
- **A NULL body passed the check.** The check "a rejection or comment must have text"
  (`body <> ''`) let a NULL body through, because Postgres treats a check that evaluates to NULL as
  passing. Fixed with `body IS NOT NULL` plus a non-blank check.
- **Choices weren't enforced by the database.** Django `choices` don't create database checks, so
  "the database enforces status, category and role" was false until explicit `CheckConstraint`s
  were added.
- **Email was case-sensitive.** `A@x.com` and `a@x.com` could both register. It's now unique on
  `lower(email)`.
- **Cascading deletes would hit the timeline.** They would have collided with the immutable
  timeline. Foreign keys are now `PROTECT`: users are deactivated and reports archived, never
  deleted.

## 5. Planning the build and running it through agents

> ok now first divide the work into phases

> can we do the work parallely like you can start multiple sessions parallely would that be good

> ok skip the plan I will see in how many sessions to divide but I just want you to start a seperate
> session for each phase/feature and keep this as an orchaestrator session and commit at each
> meaningful point

> do we need these in phase cant we deploy at last

**What I got:** eight build phases in dependency order. I set up a workflow where this session
briefs one agent per phase. Each brief restates my rules: code style, plain commit messages, follow
`docs/schema.md`. This session then reviews the result before anything is pushed.

**What I decided:**
- **No parallel agents.** The phases share files and build on each other, and the slow part is
  review, not writing code.
- **Deployment moved from phase 1 to the end,** with a push to GitHub after every phase.

**Review of the output:**
- **Phase 1.** Its 12 tests passed, but the review found four small deviations from the schema doc,
  for example a regex in place of `btrim`, and the trigger raising `ProgrammingError`. Each was
  checked and the schema doc updated to match.
- **Phase 3.** Its brief added an explicit owner check to every owner-only write. Once approvers
  could see other people's reports, "only owners can see it" no longer protected edits.
- **Phase 7.** The agent pointed out that with the chosen settings (3 days to stale, 2 days to
  reappear), one alert condition can never decide anything. I kept it as a guard for other
  settings, and gave its test a longer reappearance period so the condition is actually exercised.
- **Every phase.** I read the key code, ran the full suite myself and checked the commit messages
  before pushing. Phases 1–7 ended with all ten goals built and 78 tests passing.

## 6. Seed data, deploy and verification in a real browser

> maybe using some tool like playwright or anything can you do all manual click through tests ?

**What I got:**
- **A `seed_demo` command.** It creates every change through the same rules as the app, with the
  clock faked so the history spans eight weeks.
- **The deploy on Render and Neon.**
- **A Playwright script.** It drives headless Chromium through every feature as each demo user and
  takes screenshots. That covers what unit tests can't: HTMX updates without a reload, the chart
  rendering, the CSV download, and CSRF over HTTPS.

**What was wrong, and the fixes:**
- **Seeding from my machine failed.** My network couldn't resolve Neon's hostname. The seed moved
  into Render's build command, which is safe because the seed does nothing once the demo users
  exist.
- **The first deploy answered 400 Bad Request.** The settings now also trust the hostname Render
  provides in `RENDER_EXTERNAL_HOSTNAME`, and ignore stray spaces in the host lists.
- **The browser run found a bug that all 78 tests had missed.** An approver who rejected a report
  from its page landed on a 404. The report goes back to Draft, and approvers can't see others'
  drafts. One existing test even asserted that 404 as correct. Rejecting now returns the approver
  to the queue with a confirmation message, and the test was corrected.

## 7. Final documentation

> I want you to write all the docs nothing I will write because I dont have time right now and also
> complete the later reversed thing

**What I got:**
- `architecture.md`, `plan.md` and `SUBMISSION.md`, drafted from the session log and the commit
  history.
- The **Later reversed** entry on Decision 5: approver assignment moved from part of submitting to
  any time while Draft.
- The times were measured from the session log's timestamps, not guessed.

**What was wrong:**
- **A false claim.** The first draft of `plan.md` claimed the docs had already been reviewed. That
  wasn't true yet, so it was corrected.
- **The reversed decision was checked against git.** The original wording is in commit `82a1b53`,
  and the change in `7040b06`.
