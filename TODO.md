# TODO

Open items only, written 2026-11-26. Delete an item when it is done; do
not tick it off. `AGENTS.md` holds what is already decided.

## For the owner to decide

- [ ] What solves a level: the planner's exact tree, or any plan whose
      cost is within a margin of the planner's. The second lets two
      equally good trees both pass.
- [ ] The licence. The PostgreSQL License would suit the audience.
- [ ] The ten level titles and one line per kind of refusal are slugs
      only the owner writes; about twenty in all.

## Gates

- [ ] Copy the three hooks from `../controller/.githooks` (commit-msg as
      it is; pre-commit refusing env files and credentials and linting
      what is staged; pre-push running `make check`), with a `Makefile`
      whose `setup` enables them and whose `check` fails while they are
      off.
- [ ] `make check` for the level build: ruff, ty, pytest, with the ruff
      rules listed in `pyproject.toml` as controller lists them.
- [ ] `make check` for the editor: tsc, a linter, vitest, and a lint
      rule that refuses a string literal in JSX outside a button, an
      input label or a column header.
- [ ] `make messages` lists the slugs with no text yet.

## Level build

- [ ] Replace the two-second limit with a rule that does not depend on
      the machine: do not run a plan whose cost is more than some
      multiple of the best plan's, and record it as not run. Untested.
      It should also remove most of the build time, which is spent
      waiting for plans that never finish.
- [ ] Turn `spike/lab.py` into the build: one schema, a level as data
      (query, tables, scan choices, pinned settings), JSON out, one
      entry per distinct plan.
- [ ] The check that the planner's plan under a level's settings is
      among its enumerated plans.
- [ ] The check that two builds give the same bytes, in CI.
- [ ] Try `random_page_cost = 1.1` on every level's query. On one of
      three queries tried, the planner's plan was still only sixth
      fastest of 32.
- [ ] Rules that turn a tree into advice where a node has more than one
      possible place (Materialize, Memoize, Gather), and names that
      EXPLAIN prints differently from the palette (`Parallel Seq Scan`,
      `Hash Right Semi Join`, `Partial Aggregate`).

## Levels

- [ ] Choose the schema. Three drafts are in `.var/level-designs/`
      (not committed); all three are a small shop: customers, orders,
      order items, products.
- [ ] Choose the ten. The two written ladders agree on nine ideas:
      index against sequential scan, bitmap scan, index-only scan, hash
      join, nested loop, merge join, three-way join order, one of
      semi-join or aggregation, and parallelism. A Memoize level is not
      worth having: on the data tried its cache never hit.
- [ ] Run each chosen level on PostgreSQL 19. Every expected plan in the
      drafts is a prediction or was seen on 17.

## Editor

- [ ] `apps/editor`: one level end to end from a hand-written JSON file,
      before any second level.
- [ ] The tree diff, and which differences count as none.
