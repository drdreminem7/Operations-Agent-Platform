import argparse
import json
import sys
from typing import cast
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def request(
    base_url: str, method: str, path: str, payload: dict[str, object] | None = None
) -> dict[str, object]:
    data = json.dumps(payload).encode() if payload is not None else None
    operation = Request(
        base_url.rstrip("/") + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    with urlopen(operation, timeout=65) as response:
        return cast(dict[str, object], json.load(response))


def demonstrate(
    base_url: str,
    service: str,
    run_id: str | None,
    max_steps: int,
    provider: str | None = None,
) -> None:
    if run_id is None:
        incident = request(
            base_url,
            "POST",
            "/incidents",
            {
                "title": f"Demonstration investigation: {service}",
                "service": service,
                "severity": "SEV2",
                "description": "Simulator investigation with validated model decisions",
                "started_at": "2026-11-12T08:00:00Z",
            },
        )
        print(f"Incident: {incident['id']}")
        run = request(
            base_url,
            "POST",
            f"/incidents/{incident['id']}/runs",
            {"max_steps": max_steps, "model_provider": provider},
        )
    else:
        run = request(base_url, "GET", f"/runs/{run_id}")
    print(f"Run: {run['id']}")
    print(f"Provider: {run['model_provider']} / {run['model_name']}")
    print(f"{run['sequence_number']}: {run['current_state']}")
    for _ in range(101):
        if run["status"] != "ACTIVE" or run["current_state"] == "AWAITING_APPROVAL":
            print(f"Status: {run['status']}")
            print(f"Summary: {run['summary']}")
            print(f"History: {base_url.rstrip('/')}/runs/{run['id']}/steps")
            print(f"Model calls: {base_url.rstrip('/')}/runs/{run['id']}/model-calls")
            if run["current_state"] == "AWAITING_APPROVAL":
                print(f"Pending approvals: {base_url.rstrip('/')}/approvals/pending")
                print(f"After an operator decision, resume with --run-id {run['id']}")
            return
        before = run["current_state"]
        run = request(
            base_url,
            "POST",
            f"/runs/{run['id']}/step",
            {"expected_sequence_number": run["sequence_number"]},
        )
        print(f"{run['sequence_number']}: {before} -> {run['current_state']}")
    raise RuntimeError("Run exceeded the demonstration's step limit")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://localhost:8010")
    parser.add_argument("--service", default="checkout-api")
    parser.add_argument("--run-id")
    parser.add_argument("--provider", choices=["mock", "openai", "ollama"])
    parser.add_argument("--max-steps", type=int, choices=range(1, 101), default=30)
    arguments = parser.parse_args()
    try:
        demonstrate(
            arguments.base_url,
            arguments.service,
            arguments.run_id,
            arguments.max_steps,
            arguments.provider,
        )
    except HTTPError as error:
        print(
            f"API returned HTTP {error.code}: {error.read().decode()}", file=sys.stderr
        )
        sys.exit(1)
    except URLError as error:
        print(f"Cannot reach API: {error.reason}", file=sys.stderr)
        sys.exit(1)
