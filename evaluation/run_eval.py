"""Automated AI evaluation (spec §22.3): run CodePilot on the reproducible scenarios and report the metrics.

    cd backend
    # against your model (OpenAI-compatible endpoint, e.g. vLLM):
    uv run python ../evaluation/run_eval.py --llm-url http://vllm:8000/v1 --model qwen2.5-coder-32b-instruct
    # harness self-test with the fake LLM (scenarios that ship selftest.json):
    uv run python ../evaluation/run_eval.py --self-test
    # check that every scenario is valid (original fails its hidden tests, reference solution passes):
    uv run python ../evaluation/run_eval.py --validate

Options: --scenarios 01,05  --runner local|docker  --timeout 1800  --max-iterations 3  --out ../evaluation/reports
The API key is read from EVAL_LLM_API_KEY (never pass it on the command line on shared machines).
Reports: evaluation/reports/<timestamp>/report.md and report.json.
"""

import argparse
import asyncio
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from codepilot_eval import report, scenarios  # noqa: E402
from codepilot_eval.checks import make_runner  # noqa: E402
from codepilot_eval.scoring import baseline, reference_commits, score  # noqa: E402


def validate(selected, runner) -> int:
    bad = 0
    for s in scenarios.load_all(selected):
        base = baseline(s, runner)
        original = score(s, [], runner, base)
        reference = score(s, reference_commits(s), runner, base)
        ok = not original.correct and reference.correct and not reference.regressions \
            and not reference.unnecessary_files and not reference.missing_required_files
        bad += not ok
        print(f"{'ok  ' if ok else 'FAIL'} {s.id:28} original fails hidden tests: {not original.correct}; reference "
              f"passes: {reference.correct}; visible baseline cases: {base.passed and 'all pass' or base.failed_cases}")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--llm-url")
    ap.add_argument("--model")
    ap.add_argument("--context-window", type=int, default=32768)
    ap.add_argument("--max-output-tokens", type=int, default=4096)
    ap.add_argument("--temperature", type=float, default=0.2)
    ap.add_argument("--no-structured-output", action="store_true",
                    help="the endpoint does not support response_format json_schema")
    ap.add_argument("--scenarios", help="comma-separated ids or numeric prefixes")
    ap.add_argument("--runner", choices=["local", "docker"], default="local")
    ap.add_argument("--timeout", type=float, default=1800, help="per scenario, seconds")
    ap.add_argument("--max-iterations", type=int, default=3)
    ap.add_argument("--out", default=str(HERE / "reports"))
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--self-test-variant", default="selftest", help=argparse.SUPPRESS)
    ap.add_argument("--validate", action="store_true")
    args = ap.parse_args()
    selected = [s.strip() for s in args.scenarios.split(",")] if args.scenarios else None
    runner = make_runner(args.runner)

    if args.validate:
        return validate(selected, runner)

    chosen = scenarios.load_all(selected)
    if args.self_test:
        llm = None
        overrides = __import__("codepilot_eval.runner", fromlist=["x"]).load_overrides(chosen, args.self_test_variant)
        chosen = [s for s in chosen if s.id in overrides]
        meta_model, meta_url = "fake LLM (self-test)", "in-process fake"
    else:
        if not (args.llm_url and args.model):
            raise SystemExit("--llm-url and --model are required (or use --self-test / --validate)")
        llm = {"base_url": args.llm_url, "model": args.model, "api_key": os.environ.get("EVAL_LLM_API_KEY"),
               "context_window": args.context_window, "max_output_tokens": args.max_output_tokens,
               "temperature": args.temperature, "structured_output": not args.no_structured_output,
               "timeout_seconds": 600}
        overrides = None
        meta_model, meta_url = args.model, args.llm_url
    if not chosen:
        raise SystemExit("no scenarios selected")

    from codepilot_eval.runner import prepare_environment, run_scenarios

    prepare_environment()
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    results = asyncio.run(run_scenarios(chosen, llm=llm, runner=runner, timeout=args.timeout,
                                        max_iterations=args.max_iterations, llm_overrides=overrides),
                          loop_factory=loop_factory)
    version = (HERE.parent / "VERSION").read_text(encoding="utf-8").strip()
    target = report.write(results, Path(args.out), {"model": meta_model, "llm_url": meta_url, "version": version,
                                                    "runner": args.runner, "max_iterations": args.max_iterations,
                                                    "scenarios": [s.id for s in chosen]})
    summary = report.summarize(results)
    print(f"\n{summary['correct']}/{summary['scenarios']} correct, regression rate {summary['regression_rate']:.1%}, "
          f"tokens {summary['tokens_input_total']}+{summary['tokens_output_total']}. Report: {target / 'report.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
