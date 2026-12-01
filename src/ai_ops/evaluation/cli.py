import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path

from ai_ops.config import Settings
from ai_ops.evaluation.cases import load_cases
from ai_ops.evaluation.database import evaluation_database
from ai_ops.evaluation.runner import run_case
from ai_ops.evaluation.scoring import CaseResult, Pricing, aggregate, route_summary


async def evaluate(options: argparse.Namespace) -> int:
    cases = load_cases(options.cases)
    if options.case:
        selected = set(options.case)
        missing = selected - {case.id for case in cases}
        if missing:
            raise ValueError(f"Unknown case IDs: {', '.join(sorted(missing))}")
        cases = [case for case in cases if case.id in selected]
    rates = (options.input_per_million, options.output_per_million)
    if any(rate is None for rate in rates) and any(rate is not None for rate in rates):
        raise ValueError("Provide both pricing rates to estimate cost")
    pricing = (
        Pricing(input_per_million=rates[0], output_per_million=rates[1])
        if rates[0] is not None and rates[1] is not None
        else None
    )
    settings = Settings(
        model_provider=options.provider,
        trace_endpoint=None,
        log_level="WARNING",
        environment="test",
        operator_token=None,
        approver_token=None,
    )
    source = options.database_url or settings.database_url
    results: list[CaseResult] = []
    for case in cases:
        async with evaluation_database(source) as database:
            run_settings = settings.model_copy(
                update={
                    "database_url": database.engine.url.render_as_string(
                        hide_password=False
                    )
                }
            )
            result = await run_case(
                case, database, run_settings, routing=options.routing
            )
        results.append(result)
        failed = ", ".join(name for name, match in result.checks.items() if not match)
        print(
            f"{case.id}: {result.state}" + (f" ({failed})" if failed else ""),
            file=sys.stderr,
        )

    report = {
        "provider": options.provider,
        "model_routing": options.routing,
        "cases_sha256": hashlib.sha256(options.cases.read_bytes()).hexdigest(),
        "pricing_usd_per_million": pricing.model_dump() if pricing else None,
        "summary": aggregate(results, pricing),
        "model_routes": route_summary(results),
        "cases": [result.model_dump(mode="json") for result in results],
    }
    output = json.dumps(report, indent=2) + "\n"
    if options.output:
        options.output.write_text(output)
    else:
        print(output, end="")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Evaluate the operations agent on isolated simulations"
    )
    parser.add_argument("--cases", type=Path, default=Path("evals/cases.json"))
    parser.add_argument(
        "--case", action="append", help="Run one case ID. Repeat to select more."
    )
    parser.add_argument("--database-url")
    parser.add_argument(
        "--provider", choices=("mock", "ollama", "openai", "vllm"), default="mock"
    )
    parser.add_argument("--routing", choices=("fixed", "adaptive"), default="fixed")
    parser.add_argument("--input-per-million", type=float)
    parser.add_argument("--output-per-million", type=float)
    parser.add_argument("--output", type=Path)
    try:
        return asyncio.run(evaluate(parser.parse_args()))
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
