#!/usr/bin/env python3
"""Stdlib-only concurrency load check for the Careluma API.

Hits ``/health`` (public) and, when a bearer token is supplied via
environment variable, an authenticated list endpoint
(``/api/appointments`` by default). Reports per-endpoint latency
percentiles (p50/p95/p99), throughput, status mix and error rate.

No third-party dependencies: urllib + threading only, so it runs
anywhere Python 3.10+ runs. For richer scenarios (booking races,
sustained mixed traffic) use the Locust harness instead
(``scripts/load_test.sh``, see ``docs/load-test.md``).

Safe defaults: localhost target, 10 concurrent workers, 100
requests per endpoint. Non-loopback targets are refused unless
``--allow-remote`` is passed, so this cannot be pointed at a
production host by accident. The token is read from the
environment (never a CLI argument, so it stays out of shell
history and process listings) and is never printed.

Examples:
    # Local API on the default port
    python scripts/load_api.py

    # Local API elsewhere, more load
    python scripts/load_api.py --base-url http://127.0.0.1:8123 \
        --concurrency 20 --requests 200

    # Include the authenticated list endpoint
    LOAD_API_TOKEN=<jwt> python scripts/load_api.py

    # Machine-readable output
    python scripts/load_api.py --json

Exit code is 0 when every endpoint's error rate is at or below
``--max-error-rate`` (default 0), 1 otherwise, 2 on usage errors.
An "error" is a transport failure (timeout, refused, DNS) or an
HTTP status >= 400. Note the per-clinic rate limit (120/min)
returns 429 under sustained authenticated load: that is the
limiter working as designed, and it shows up in the status mix
so it can be told apart from 5xx failures.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def percentile(sorted_values: list[float], pct: float) -> float:
    """Nearest-rank percentile of a pre-sorted, non-empty list."""
    if not sorted_values:
        return 0.0
    rank = max(1, -(-len(sorted_values) * pct // 100))  # ceil
    return sorted_values[min(rank, len(sorted_values)) - 1]


class Result:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.latencies_ms: list[float] = []
        self.statuses: Counter[int] = Counter()
        self.transport_errors: Counter[str] = Counter()

    def record(self, latency_ms: float, status: int | None,
               error: str | None) -> None:
        with self.lock:
            self.latencies_ms.append(latency_ms)
            if status is not None:
                self.statuses[status] += 1
            if error is not None:
                self.transport_errors[error] += 1

    def summary(self, path: str, wall_seconds: float) -> dict:
        lat = sorted(self.latencies_ms)
        total = len(lat)
        http_errors = sum(c for s, c in self.statuses.items() if s >= 400)
        errors = http_errors + sum(self.transport_errors.values())
        return {
            "path": path,
            "requests": total,
            "errors": errors,
            "error_rate": round(errors / total, 4) if total else 1.0,
            "statuses": {str(s): c for s, c in sorted(self.statuses.items())},
            "transport_errors": dict(self.transport_errors),
            "requests_per_second": round(total / wall_seconds, 2)
            if wall_seconds > 0 else 0.0,
            "latency_ms": {
                "mean": round(statistics.fmean(lat), 2) if lat else 0.0,
                "p50": round(percentile(lat, 50), 2),
                "p95": round(percentile(lat, 95), 2),
                "p99": round(percentile(lat, 99), 2),
                "max": round(lat[-1], 2) if lat else 0.0,
            },
        }


def one_request(url: str, token: str | None, timeout: float,
                result: Result) -> None:
    req = urllib.request.Request(url, method="GET")
    req.add_header("User-Agent", "careluma-load-api/1.0")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    start = time.perf_counter()
    status: int | None = None
    error: str | None = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = resp.status
            resp.read(65536)  # drain (capped); body content unused
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.read(65536)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        error = type(exc).__name__
    result.record((time.perf_counter() - start) * 1000, status, error)


def run_phase(base_url: str, path: str, token: str | None,
              concurrency: int, requests: int, timeout: float) -> dict:
    url = base_url.rstrip("/") + "/" + path.lstrip("/")
    result = Result()
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(one_request, url, token, timeout, result)
                   for _ in range(requests)]
        for fut in futures:
            fut.result()
    return result.summary(path, time.perf_counter() - start)


def print_summary(summary: dict) -> None:
    lat = summary["latency_ms"]
    print(f"\n{summary['path']}")
    print(f"  requests      {summary['requests']}"
          f"  ({summary['requests_per_second']} req/s)")
    print(f"  errors        {summary['errors']}"
          f"  (error rate {summary['error_rate']:.2%})")
    print(f"  statuses      {summary['statuses'] or '-'}")
    if summary["transport_errors"]:
        print(f"  transport     {summary['transport_errors']}")
    print(f"  latency ms    mean {lat['mean']}  p50 {lat['p50']}"
          f"  p95 {lat['p95']}  p99 {lat['p99']}  max {lat['max']}")


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Concurrency load check for the Careluma API "
                    "(stdlib only). Hits /health and, if a token env "
                    "var is set, an authenticated list endpoint.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000",
                        help="API base URL (default: %(default)s)")
    parser.add_argument("--path", default="/health",
                        help="public endpoint to load (default: %(default)s)")
    parser.add_argument("--auth-path", default="/api/appointments",
                        help="authenticated list endpoint, loaded only "
                             "when the token env var is set "
                             "(default: %(default)s)")
    parser.add_argument("--token-env", default="LOAD_API_TOKEN",
                        help="env var holding the bearer JWT for "
                             "--auth-path (default: %(default)s)")
    parser.add_argument("--concurrency", type=int, default=10,
                        help="concurrent workers (default: %(default)s)")
    parser.add_argument("--requests", type=int, default=100,
                        help="requests per endpoint (default: %(default)s)")
    parser.add_argument("--timeout", type=float, default=10.0,
                        help="per-request timeout seconds "
                             "(default: %(default)s)")
    parser.add_argument("--max-error-rate", type=float, default=0.0,
                        help="fail (exit 1) if any endpoint's error rate "
                             "exceeds this fraction (default: %(default)s)")
    parser.add_argument("--allow-remote", action="store_true",
                        help="allow a non-loopback --base-url "
                             "(staging load tests); refused by default")
    parser.add_argument("--json", action="store_true",
                        help="emit the report as JSON instead of text")
    args = parser.parse_args(argv)
    if args.concurrency < 1 or args.requests < 1:
        parser.error("--concurrency and --requests must be >= 1")
    host = urllib.parse.urlparse(args.base_url).hostname or ""
    if host not in LOOPBACK_HOSTS and not args.allow_remote:
        parser.error(
            f"refusing non-loopback target {host!r} without "
            "--allow-remote (this is a load generator)")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    token = os.environ.get(args.token_env) or None

    phases = [(args.path, None)]
    if token:
        phases.append((args.auth_path, token))
    elif not args.json:
        print(f"({args.token_env} not set: skipping authenticated "
              f"{args.auth_path} phase)")

    summaries = [
        run_phase(args.base_url, path, tok, args.concurrency,
                  args.requests, args.timeout)
        for path, tok in phases
    ]

    if args.json:
        print(json.dumps({"base_url": args.base_url,
                          "concurrency": args.concurrency,
                          "endpoints": summaries}, indent=2))
    else:
        print(f"Load check: {args.base_url}  "
              f"concurrency={args.concurrency}  "
              f"requests/endpoint={args.requests}")
        for summary in summaries:
            print_summary(summary)

    failed = [s for s in summaries
              if s["error_rate"] > args.max_error_rate]
    if failed and not args.json:
        print("\nFAIL: error rate above "
              f"{args.max_error_rate:.2%} on "
              + ", ".join(s["path"] for s in failed))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
