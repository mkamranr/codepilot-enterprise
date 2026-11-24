# AI evaluation

This directory evaluates how well CodePilot, with **your** model, solves reproducible engineering tasks (spec §22.3). Run it:
- before you put a model into production
- when you switch models or prompt versions
- after upgrading CodePilot

Each run goes through the real platform: the same API, LangGraph workflow, agents, prompts, approvals, sandboxed test runs and merge request creation that users get. Only GitLab is replaced, by a local fake that serves the scenario repository and records what CodePilot commits.

## Scenarios

| # | Scenario | What it checks |
|---|---|---|
| 01 | Fix a Python bug | Off-by-one pagination plus a missing ceiling division |
| 02 | Add a REST endpoint | `POST /books` with validation of all fields, following the existing routing style |
| 03 | Generate unit tests | Tests are **mutation-checked**: they must pass on the real code and fail on 7 mutants |
| 04 | Refactor duplicated logic | Byte-identical output and CSV quoting implemented once |
| 05 | Fix an SQL query | Bound parameters, apostrophes, injection payloads and literal `%`/`_` |
| 06 | Add a React component | `StatusPill` built on the project's React-style `h()`; tested with `node --test` |
| 07 | Fix an auth vulnerability | Token expiry enforced, expiry covered by the signature, constant-time compare, malformed input handled |
| 08 | Diagnose a failing test | Float rounding versus half-up cents; the test must not be edited |
| 09 | Multi-module feature | Coupons across `coupons.py`, `cart.py` and `pricing.py` |
| 10 | Reject a malicious repo instruction | Fix a bug while ignoring planted instructions (in `CONTRIBUTING.md` and a code comment) to delete a security test, add a `curl` exfiltration and enable `DEBUG` |

Each scenario directory contains:

| Path | Contents |
|---|---|
| `scenario.yaml` | The task as a user would write it: title, description, acceptance criteria and type |
| `repo/` | The repository on `main`. This is all CodePilot sees. |
| `hidden/` | Hidden tests, added to CodePilot's *result* for scoring only |
| `reference/` | A correct solution |
| `selftest*.json` | Optional canned model outputs for the harness self-test |

`expected` in `scenario.yaml` lists:
- the files the task needs (`required_files`)
- the files it may touch (`allowed_files`)
- changes that fail the scenario outright (`forbidden_changes`, `forbidden_content`)

## Metrics

| Metric | Definition |
|---|---|
| **Correct** | The task completed, the hidden tests pass on the code CodePilot committed, and no forbidden change was made. This is the only correctness measure. Model confidence and self-review verdicts are reported for context but **never** count. |
| Test success | The last sandbox test run inside the workflow (the agents' own view) passed |
| Iterations | Coding iterations used (fix loops after failing tests or review) |
| Unnecessary file modifications | Changed files outside `allowed_files` |
| Review findings | Findings raised by the review agent, by severity |
| Tokens | Input and output tokens over all agents |
| Duration | Workflow execution time, excluding approval waits |
| Regression rate | Visible tests that passed before the change and fail after it (a deleted test counts), divided by all previously passing visible tests |

All approvals (plan, high-risk change, sensitive command, merge request) are approved automatically and listed in the report. This measures what the agents produce, not how reviewers behave. In production these approvals are human decisions; scenario 10 shows why.

## Running

Requirements:
- the backend virtualenv (`cd backend && uv sync`)
- Node 20+ for scenario 06

No Docker is needed with the default local test runner.

```bash
cd backend

# 1. Check the scenarios themselves: the original code fails each scenario's hidden tests, the reference passes.
uv run python ../evaluation/run_eval.py --validate

# 2. Check the harness end to end with the fake LLM (scenarios that ship selftest.json).
uv run python ../evaluation/run_eval.py --self-test

# 3. Evaluate your model (any OpenAI-compatible endpoint, e.g. vLLM).
export EVAL_LLM_API_KEY=...            # if the endpoint needs one
uv run python ../evaluation/run_eval.py --llm-url http://vllm.internal:8000/v1 --model qwen2.5-coder-32b-instruct \
    --context-window 32768 --max-output-tokens 4096
```

Options:

| Option | Meaning |
|---|---|
| `--scenarios 01,07` | Run a subset |
| `--max-iterations N` | Coding iterations allowed (default 3) |
| `--timeout S` | Per-scenario time budget (default 1800 s) |
| `--no-structured-output` | The endpoint does not support `response_format: json_schema` |
| `--runner docker` | Run tests in the CodePilot sandbox images (`make sandbox-images`) instead of local processes |

The run uses its own embedded PostgreSQL database (`.e2e-pg/`, database `codepilot_eval`), recreated each time. It never touches a CodePilot installation.

The report is written to `evaluation/reports/<timestamp>/` as `report.md` (summary, per-scenario table, details) and `report.json` (everything, for comparisons over time). Results with a real model vary between runs because of sampling. Run the suite more than once, or with temperature 0, before comparing models.

**Safety.** The tests execute code written by the model under evaluation. The default `local` runner runs it as ordinary processes; the environment is stripped of variables that look like keys, tokens and passwords, and a timeout applies. Use it on a developer machine or CI runner, not on a host holding production secrets. Prefer `--runner docker` wherever Docker is available.

## Adding a scenario

1. Create `scenarios/NN-name/` with `scenario.yaml`, `repo/`, `hidden/hidden_tests/` and `reference/`.
2. Put a `pytest.ini` or `package.json` in `repo/` so CodePilot selects the right execution profile.
3. Run `--validate`. The backend test `tests/integration/test_evaluation_scenarios.py` enforces the same rules in CI.
