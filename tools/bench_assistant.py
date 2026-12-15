"""Benchmark the assistant's models on Stokes tasks (ADR-0056): which small model is most accurate.

    python tools/bench_assistant.py --models qwen3.5-4b qwen3.5-9b qwen3.5-9b-q8
    python tools/bench_assistant.py --base-url http://127.0.0.1:1234/v1     # a server of your own

Each named model must already be downloaded (Assistant panel > Download, or `assistant.download`);
this script downloads nothing. It starts each model's llama-server in turn, runs every task of
`stokes.llm.bench` in a fresh project, judges the project afterwards, stops the server, and prints
one JSON line per model plus a ranking: tasks passed first, then false claims (a failed task
whose answer reads as success), then failed tool calls, then time.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stokes.llm import bench, catalogue, provider, runtime, store


def _endpoint_for(model_id: str) -> runtime.Endpoint:
    entry = catalogue.model(model_id)
    if entry is None:
        raise SystemExit(f"unknown model {model_id!r}; one of {[m.id for m in catalogue.MODELS]}")
    if not store.installed(entry):
        raise SystemExit(
            f"{entry.label} is not downloaded; download it in the Assistant panel first"
        )
    program = store.server_program(catalogue.RUNTIMES[0])
    if program is None:
        raise SystemExit(
            "no llama-server: download any model in the Assistant panel first (Windows)"
        )
    return runtime.start(
        program,
        entry,
        store.model_path(entry),
        log_dir=store.root() / "logs",
        vram=runtime.gpu_memory(),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", nargs="*", default=[], help="downloaded catalogue model ids")
    parser.add_argument("--base-url", help="an OpenAI-compatible server of your own")
    parser.add_argument("--server-model", help="with --base-url: the model name there")
    args = parser.parse_args(argv)
    summaries = []
    if args.base_url:
        url = provider.check_base_url(args.base_url)
        name = args.server_model or (provider.list_models(url) or ["model"])[0]
        summaries.append(bench.run(runtime.Endpoint(url, name)).summary())
    for model_id in args.models:
        endpoint = _endpoint_for(model_id)
        try:
            summaries.append(bench.run(endpoint).summary())
        finally:
            runtime.stop(endpoint)
    for s in summaries:
        print(json.dumps(s))
    ranked = sorted(
        summaries, key=lambda s: (-s["passed"], s["false_claims"], s["failed_calls"], s["seconds"])
    )
    for i, s in enumerate(ranked, 1):
        speed = f"{s['tokens_per_second']} tok/s" if s["tokens_per_second"] else "speed n/a"
        print(
            f"{i}. {s['model']}: {s['passed']}/{s['tasks']} tasks, "
            f"{s['false_claims']} false claims, {s['failed_calls']} failed calls, "
            f"{s['seconds']} s, {speed}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
