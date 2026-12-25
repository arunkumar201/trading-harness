---
name: parallel-build
description: Use with dispatching-parallel-agents when building a feature in this repo with several agents. Which files are shared, what to merge first and what breaks at the end.
---

# Building a feature here with several agents

## Before you split
1. Commit the shared shape first: types, the table and its migration, the API schemas, `docs/contract.md`,
   the generated web types, web sample data and an empty panel. Then the parts can run side by side.
2. Give each agent its own files. These are shared, so keep them yourself, or let an agent only add its own
   block and never rewrite the file: `worker/jobs/__init__.py`, `services.py`, `app.py`, `schemas.py`,
   `docs/contract.md`, and in the web app `client.ts`, `types.ts`, `http/index.ts`, `sample/index.ts`,
   `workspace/panels.tsx`.
3. Only one agent may add a migration.
4. In one working tree, agents never run git, a repo-wide formatter or a server.

## A new route, table or number
- Add the route to the lists in `apps/api/tests/test_api.py` and `test_sample_marks.py`.
- Run `scripts/generate-api-types.sh`.
- A table that is the same for every organisation goes in `SHARED` (`harness_api/tenancy.py`).
- A change to prices or records: check splits, stocks that stopped trading and fund units.

## Before you push
- Ask one more agent to review the whole diff and to run the code it doubts.
- The API tests are slow. Run the three parts side by side: `TESTS_PART=1/3 scripts/test.sh api`, then
  `2/3` and `3/3`. Run `scripts/test.sh packages` and `scripts/test.sh web` beside them.
- A worker test that times out under load: run its file alone before you call it broken.
