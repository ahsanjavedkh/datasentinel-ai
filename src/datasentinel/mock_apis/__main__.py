"""Start the mock APIs:  python -m datasentinel.mock_apis [source|destination|both|demo|all]

both (default): the fixed shop (8001) and marketplace (8002) with 12 planted defects.
demo: three drifting demo stores on one server (8003) whose data changes over time.
all:  both of the above.

Credentials come from the environment (or ./.env), using the same variable
names the YAML config refers to: SOURCE_API_KEY and DESTINATION_API_TOKEN.
Servers bind to 127.0.0.1 by default so they are not exposed to the network.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

from datasentinel.mock_apis.data import DEFECTS, destination_items, resolve_defects
from datasentinel.mock_apis.destination_api import create_destination_app
from datasentinel.mock_apis.drift import DEFAULT_TICK_SECONDS, DemoWorld, create_demo_app
from datasentinel.mock_apis.faults import ALLOWED_FAIL_STATUSES, FaultConfig
from datasentinel.mock_apis.source_api import create_source_app

SOURCE_KEY_ENV = "SOURCE_API_KEY"
DESTINATION_TOKEN_ENV = "DESTINATION_API_TOKEN"  # noqa: S105 - env var name, not a secret


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="datasentinel-mocks", description=__doc__)
    parser.add_argument("which", nargs="?",
                        choices=["source", "destination", "both", "demo", "all"],
                        default="both")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--source-port", type=int, default=8001)
    parser.add_argument("--destination-port", type=int, default=8002)
    parser.add_argument("--demo-port", type=int, default=8003)
    parser.add_argument("--change-seconds", type=float, default=DEFAULT_TICK_SECONDS,
                        help="demo stores: seconds between data changes (default 60)")
    parser.add_argument("--delay", type=float, default=0.0,
                        help="seconds to delay every API response")
    parser.add_argument("--fail-first-n", type=int, default=0,
                        help="return --fail-status for the first N requests per server")
    parser.add_argument("--fail-status", type=int, default=503,
                        choices=sorted(ALLOWED_FAIL_STATUSES))
    parser.add_argument("--defects", default="all",
                        help="defects the destination serves: all (default), none, or a "
                             f"comma-separated list of: {', '.join(DEFECTS)}")
    return parser.parse_args(argv)


def _parse_defects(value: str) -> frozenset[str]:
    value = value.strip().lower()
    if value == "all":
        return resolve_defects(None)
    if value == "none":
        return frozenset()
    return resolve_defects(part.strip() for part in value.split(",") if part.strip())


def _require_env(name: str) -> str | None:
    value = os.environ.get(name, "")
    if not value:
        print(f"error: environment variable {name} is not set (see .env.example)",
              file=sys.stderr)
        return None
    return value


async def _serve_all(servers: list[uvicorn.Server]) -> None:
    await asyncio.gather(*(server.serve() for server in servers))


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    load_dotenv(Path.cwd() / ".env")  # explicit path: never pick up a stray .env
    faults = FaultConfig(args.delay, args.fail_first_n, args.fail_status)
    try:
        defects = _parse_defects(args.defects)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.change_seconds < 1:
        print("error: --change-seconds must be at least 1", file=sys.stderr)
        return 2
    fixed = args.which in ("source", "destination", "both", "all")
    servers: list[uvicorn.Server] = []
    if args.which in ("source", "both", "all"):
        key = _require_env(SOURCE_KEY_ENV)
        if key is None:
            return 1
        app = create_source_app(key, faults=faults)
        servers.append(uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.source_port)))
    if args.which in ("destination", "both", "all"):
        token = _require_env(DESTINATION_TOKEN_ENV)
        if token is None:
            return 1
        app = create_destination_app(token, faults=faults, items=destination_items(defects))
        servers.append(
            uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.destination_port))
        )

    if args.which in ("demo", "all"):
        key, token = _require_env(SOURCE_KEY_ENV), _require_env(DESTINATION_TOKEN_ENV)
        if key is None or token is None:
            return 1
        world = DemoWorld(tick_seconds=args.change_seconds)
        app = create_demo_app(key, token, world)
        servers.append(uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.demo_port,
                                                     log_level="warning")))

    for server in servers:
        port = server.config.port
        if args.which in ("demo", "all") and port == args.demo_port:
            print(f"Starting drifting demo stores on http://{server.config.host}:{port}"
                  f"  (what is broken right now: /status; data changes every "
                  f"{args.change_seconds:g} s)")
        else:
            print(f"Starting mock API on http://{server.config.host}:{port}  (docs: /docs)")
    if fixed and args.which != "source" and len(defects) != len(DEFECTS):
        print(f"Destination defects: {', '.join(sorted(defects)) or 'none (clean copy)'}")
    try:
        asyncio.run(_serve_all(servers))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
