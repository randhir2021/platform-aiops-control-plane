"""Explicit real-model acceptance; requires an already running loopback Ollama."""

from __future__ import annotations

import argparse
import json
import time

from pydantic import ValidationError

from platform_aiops.llm import Gateway, GatewayError, Policy, Prompt, Provider, TenantPolicy


def smoke(endpoint: str, model: str) -> dict[str, str | int | float | bool]:
    providers = tuple(
        Provider(name=name, kind="ollama", endpoint=endpoint, model=selected, timeout_seconds=120.0)
        for name, selected in (("missing-primary", "task03-deliberately-missing"), ("local", model))
    )
    gateway = Gateway(
        Policy(
            providers=providers,
            tenants=(
                TenantPolicy(
                    tenant="demo",
                    providers=("missing-primary", "local"),
                    max_calls=2,
                    max_units=4096,
                ),
            ),
            max_calls=2,
            max_units=4096,
        )
    )
    prompt = Prompt(
        text="Reply with one short greeting for this synthetic test.", max_output_tokens=32
    )
    start = time.monotonic()
    result = gateway.complete("demo", prompt)
    if result.provider != "local" or result.cached or not result.text.strip():
        raise RuntimeError("real fallback acceptance failed")
    if not gateway.complete("demo", prompt).cached:
        raise RuntimeError("cache acceptance failed")
    try:
        gateway.complete("demo", Prompt(text="different synthetic request"))
    except GatewayError as error:
        if error.code != "budget":
            raise RuntimeError("budget acceptance failed") from None
    else:
        raise RuntimeError("budget acceptance failed")
    return {
        "real_fallback": True,
        "cache_hit": True,
        "budget_denied": True,
        "model": model,
        "output_characters": len(result.text),
        "elapsed_seconds": round(time.monotonic() - start, 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="http://127.0.0.1:11434")
    parser.add_argument("--model", default="qwen2.5:0.5b")
    args = parser.parse_args()
    try:
        print(json.dumps(smoke(args.endpoint, args.model)))
    except (ValidationError, GatewayError, RuntimeError):
        print('{"real_fallback": false, "error": "acceptance-failed"}')
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
