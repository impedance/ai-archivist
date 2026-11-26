# Focused executable specs — project policy

## Scope and approval
The permanent test suite contains only approved executable Gherkin BDD scenarios (`.feature` files, Given–When–Then, bound to executable steps). Use one lightweight runner on existing pytest/Playwright (prefer pytest-bdd); no custom DSL, parallel duplicate suite or extra framework. Each scenario must link to an explicitly owner-approved observable requirement (GitHub issue/AC or approved product clause). Before adding or changing an expectation not already explicitly approved, propose the scenario and obtain owner approval. An agent's implementation or self-review is not approval.

## Shape and evidence
- One independently failing product behavior has one owning scenario. Name it for actor and action; one main request/action per business scenario, one Then expressing its observable or durable outcome. Longer sequences only for explicitly approved lifecycle/infrastructure invariants.
- Verify through UI, public API, exported archive or other declared product boundary. A human or external agent is an actor. Protect durable effects, original bytes, permissions, error/fallback behavior and safety invariants if approved. Do not require a browser for API behavior.
- Match only the promised subset; exact/empty results only where totality is a requirement. For UI use accessible behavior-bearing selectors, not CSS, incidental copy or DOM structure. Test direct protected endpoints for access restrictions.
- No standalone unit/implementation tests, source-string assertions, snapshot tests of incidental structure, mock call-count tests, duplicated scenario checks, tests for coverage statistics or evidence of work. Step implementation and fixtures are helpers, not independent tests. Mock external providers at the boundary for deterministic product scenarios; label live provider checks separately.
- Static syntax/type/lint/build checks, operational smoke/safety checks and quantitative benchmarks are not extra product tests; run as separate tooling, retain essential guards. Temporary diagnostic checks may be run but not committed as permanent tests. Do not delete existing protection before equivalent approved specs or tooling pass.

## Review and migration
Before implementation, read the approved scenario and run it when possible. Change code, not expectations, to make it pass. During review reject new tests with no approved requirement or internal coupling. Prefer reuse of steps and fixtures; no duplicate scenario prose in a second document. Migrate existing behavior tests incrementally to executable Gherkin, preserving demonstrated outcomes; classify incidental checks for removal or conversion to static/operational tooling with evidence. Never weaken or silently skip checks. Report PASS/FAIL/NOT RUN and real vs mocked evidence. One fast spec command and one isolated full verification command; document only commands that actually work.

Reference: user-provided Focused Specs and webinar on agentic development (Rinat Abdullin and co-presenter). This policy adapts their product-boundary, traceability and approval principles; mandatory Gherkin is the project owner's additional choice.
