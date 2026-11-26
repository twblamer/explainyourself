# AGENTS.md

## What this is

A game for people who read PostgreSQL plans. The player is shown a
query and builds its plan tree from plan nodes; the game then shows the
plan PostgreSQL really built for those choices beside the planner's
own, with PostgreSQL's numbers. Ten levels, each on one idea.

Nothing is built yet beyond `spike/`, the experiments the decisions
below rest on. `TODO.md` is what to do next.

## Project phase

Not shipped. Prefer small, reversible steps and direct inspection over
speculative abstractions, formal evaluation plans or process gates. Do
not turn a possible future constraint into a blocker for the next step.

The decisions under "Decided" are closed. If you find a drawback in one,
add a line under "Known traps" and keep going; only the owner reopens a
decision. A drawback is a reason to stop only when it makes the next
task impossible, and then say exactly which task and why.

## Decided

- **PostgreSQL is the only judge.** No cost model, no executor and no
  estimate of our own, anywhere. Every number shown comes from
  PostgreSQL 19.0.
- **Plans are forced with `pg_plan_advice`.** The player's scans and
  joins become one advice string; `EXPLAIN (ANALYZE, BUFFERS)` runs
  under it. A level may also vary a planner setting (`enable_hashagg`)
  for what advice cannot steer. Advice is written in the form
  PostgreSQL generates itself, and the build checks that the generated
  advice of each forced plan is the string it supplied.
- **Everything is computed at build time.** The site is static files.
  A build enumerates each level's advice strings, runs them, and writes
  JSON; the browser only looks plans up.
- **The level build runs in CI** on a stock `ubuntu-24.04` runner with
  `postgresql-19` from apt.postgresql.org, and on a laptop with the
  same command.
- **Built twice, the same bytes.** Data comes from a seeded script.
  `ANALYZE` runs with a statistics target high enough to read every
  row, since its sample is otherwise random. Every relation is
  prewarmed. The build does not keep the pages read while planning or
  the per-worker lines of a parallel scan: those vary between runs and
  say nothing about the plan.
- **The score is the planner's cost**, with `random_page_cost = 1.1`.
  Pages and time are shown, never ranked on: time is noisy, and pages
  rank a fast index plan below a slow sequential one.
- **Each level pins its settings**, parallelism above all, and the
  build fails if the planner's own plan under them is not one of the
  level's enumerated plans.
- **At most three tables in a query.** Difficulty comes from a new
  idea, not another table.
- **The player places every node**, Sort, Hash and Aggregate included.
  Feedback is a diff between their tree and the one PostgreSQL built.
  Trees that differ only in what cannot be steered count as equal. The
  editor does not accept a tree until every table appears exactly once.
- **Tap a slot, pick a node.** Dragging is an addition to that, never
  the only way.
- **Stack:** TypeScript, Vite and React for the editor in
  `apps/editor`; Python (uv, psycopg) for the level build.

## Text the player reads

Write English only for the labels of buttons and inputs and for column
headers. Whatever PostgreSQL says (node names, EXPLAIN output, advice
feedback) is shown as it is. Everything else is a slug the owner writes
later: add its key to `messages/en.json` with an empty value, and never
fill one in. An empty value renders as the slug, so unwritten text is
visible on the page.

## Known traps

- Advice that cannot be honoured is not an error. PostgreSQL builds some
  other plan and marks the item `failed`, sometimes with
  `Disabled: true` on a node. It never says why.
- Many advice strings give one plan. Key stored results by the advice
  PostgreSQL generates for the plan it built, not by the string
  supplied.
- About half the left-deep plans of a three-way join do not finish in
  two seconds, and which ones depends on the machine. A wall-clock
  limit therefore breaks "built twice, the same bytes" across machines.
- With parallelism left on, the planner's plan for a three-way join was
  a Gather that no serial advice string reaches.
- Aggregation strategy, sort method, and the shape of a bitmap AND/OR
  tree cannot be advised.
- `pg_plan_advice` is new in 19.0. Hand-written advice is its least
  tested path; BUG #19838 (generated GATHER advice failing when
  supplied back) was open on 2026-11-26.
- Homebrew's server on macOS will not start without a UTF-8 `LC_ALL`.
- A workflow step that pipes into `tee` reports tee's status unless it
  sets `pipefail`.

## Commits

- Subject `type(scope): description`, type one of feat, fix, perf, docs,
  style, refactor, test, build, ci, chore; the scope is optional. No
  full stop at its end, and a blank line after it.
- No line over 72 characters, except a line that is one unbreakable
  word such as a URL.
- Body paragraphs of at most 8 lines.
- The default branch is `master`.
