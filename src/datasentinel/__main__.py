"""Command-line entry point: `python -m datasentinel` or `datasentinel`.

Commands:
  check-config   validate the YAML file and show which credential env vars are set
  fetch          fetch products from the configured APIs and print a summary
  map            fetch both APIs and map records onto the canonical product model
  compare        fetch, map, compare and classify; print and save a QA report
  qa             run the data QA suite (pytest): one test per product, JUnit XML report
  investigate    compare, then explain the likely cause of serious findings (Claude/playbook)
  serve          live monitoring + dashboard API: checks every integration on a timer

Credentials are read from the environment, after loading ./.env if present.
Values are never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from datasentinel import __version__
from datasentinel.config.loader import ConfigError, load_config
from datasentinel.connectors import ConnectorError, RestApiConnector
from datasentinel.core.enums import Severity
from datasentinel.core.logging import configure_logging, get_logger
from datasentinel.core.settings import get_settings

log = get_logger("cli")


def _check_config(path: Path) -> int:
    try:
        config = load_config(path)
    except ConfigError as exc:
        log.error("%s", exc)
        return 1

    print(f"Config OK: project '{config.project.name}' (match key: {config.project.match_key})")
    for side in (config.source, config.destination):
        print(
            f"  {side.name}: {side.base_url} "
            f"path={side.products_path} auth={side.auth.type.value} "
            f"pagination={side.pagination.type.value}"
        )
        for env_name in side.auth.referenced_env_vars():
            state = "set" if os.environ.get(env_name) else "NOT SET"
            print(f"    env {env_name}: {state}")
    return 0


def _fetch(path: Path, side: str, show: int, output: Path | None) -> int:
    try:
        config = load_config(path)
    except ConfigError as exc:
        log.error("%s", exc)
        return 1

    endpoints = {"source": config.source, "destination": config.destination}
    selected = endpoints if side == "both" else {side: endpoints[side]}
    dump: dict[str, list] = {}

    for role, endpoint in selected.items():
        try:
            with RestApiConnector(endpoint) as connector:
                result = connector.fetch_products()
        except ConnectorError as exc:
            log.error("%s", exc)
            return 1

        print(
            f"{role} '{result.api_name}': {len(result.items)} items, {result.pages} page(s), "
            f"{result.requests} request(s), {result.elapsed_seconds:.2f}s"
        )
        if result.items:
            print(f"  fields: {', '.join(result.items[0].keys())}")
        for item in result.items[:show]:
            print(f"  {json.dumps(item, ensure_ascii=False)[:160]}")
        dump[role] = result.items

    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(dump, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"Raw data written to {output}")
    return 0


def _map(path: Path, output: Path | None, show_all: bool) -> int:
    from datasentinel.mapping.engine import FieldMapper  # keep CLI start-up light

    try:
        config = load_config(path)
    except ConfigError as exc:
        log.error("%s", exc)
        return 1
    if config.mapping is None:
        log.error("No 'mapping' section in %s", path)
        return 1

    sides = {
        "source": (config.source, config.mapping.source),
        "destination": (config.destination, config.mapping.destination),
    }
    dump: dict[str, dict] = {}
    for role, (endpoint, side_mapping) in sides.items():
        try:
            with RestApiConnector(endpoint) as connector:
                fetched = connector.fetch_products()
        except ConnectorError as exc:
            log.error("%s", exc)
            return 1

        result = FieldMapper(side_mapping).map_records(endpoint.name, fetched.items)
        dump[role] = result.to_dict()
        print(f"\n{role} '{endpoint.name}': {len(fetched.items)} records -> "
              f"{len(result.products)} canonical products, {len(result.unmappable)} unmappable")

        for product in result.products:
            issues = [f"{n}={fv.status.value} ({fv.message})" for n, fv in product.field_issues()]
            if product.sku_was_normalised:
                issues.append(f"sku normalised from {product.raw_sku!r}")
            issues += list(product.variant_issues)
            if issues or show_all:
                summary = "; ".join(issues) if issues else "ok"
                print(f"  {product.sku:<10} variants={len(product.variants)}  {summary}")
        for record in result.unmappable:
            print(f"  [unmappable] record #{record.index}: {record.reason}")

    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(dump, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nCanonical data written to {output}")
    return 0


def _compare(path: Path, output: Path | None, save: bool, fail_on_discrepancy: bool,
             reports_dir: Path, fail_on: str | None = None) -> int:
    from datasentinel.pipeline import PipelineError, apply_fail_on, run_pipeline
    from datasentinel.reporting.qa_report import (
        build_report,
        default_report_path,
        render_text,
        write_json_report,
    )

    try:
        config = apply_fail_on(load_config(path), fail_on)
        run = run_pipeline(config)
    except (ConfigError, ConnectorError, PipelineError) as exc:
        log.error("%s", exc)
        return 1

    report = build_report(config, run)
    print(render_text(report))
    if save:
        target = write_json_report(report, output or default_report_path(reports_dir))
        print()
        print(f"JSON report written to {target}")

    if fail_on_discrepancy and run.rules.active:
        return 3
    if fail_on and not run.rules.passed:
        return 3
    return 0


def _qa(path: Path, junit: Path | None, save: bool, reports_dir: Path,
        fail_on: str | None, pytest_args: list[str]) -> int:
    """Run the pipeline once, then evaluate it as pytest test cases.

    Exit codes: 0 all checks passed, 3 data checks failed, 1 run/config error.
    """
    from datetime import datetime

    import pytest

    from datasentinel.qa_suite import SUITE_DIR
    from datasentinel.qa_suite.session import PreloadedSession, load_session
    from datasentinel.reporting.qa_report import build_report, write_json_report

    session = load_session(path, fail_on=fail_on)
    if not session.ok or session.config is None or session.run is None:
        log.error("%s", session.error)
        return 1

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    # -vv: one line per check and untruncated failure reasons; xunit1 keeps the
    # per-product "issue" properties in the JUnit XML.
    args = [".", f"--rootdir={SUITE_DIR}", "-vv", "--tb=no", "-rfE",
            "-p", "no:cacheprovider", "-p", "no:anyio",
            "-W", "ignore::pytest.PytestAssertRewriteWarning",
            "-o", "junit_suite_name=datasentinel-qa", "-o", "junit_family=xunit1",
            "--ds-config", str(path.resolve())]
    if save:
        junit = (junit or reports_dir / f"qa-{stamp}.xml").resolve()
        junit.parent.mkdir(parents=True, exist_ok=True)
        args.append(f"--junitxml={junit}")
    reports_dir = reports_dir.resolve()
    cwd = Path.cwd()
    os.chdir(SUITE_DIR)  # short test names in the output: test_product[SKU-1002]
    try:
        code = pytest.main([*args, *pytest_args], plugins=[PreloadedSession(session)])
    finally:
        os.chdir(cwd)

    gate = session.run.rules
    print()
    print(f"DataSentinel QA verdict: {gate.verdict} "
          f"({len(gate.blocking)} issue(s) at or above '{gate.fail_on.value}')")
    if save:
        report = build_report(session.config, session.run)
        target = write_json_report(report, reports_dir / f"comparison-{stamp}.json")
        print(f"JUnit report written to {junit}")
        print(f"JSON report written to {target}")

    if code == pytest.ExitCode.OK:
        return 0
    if code == pytest.ExitCode.TESTS_FAILED:
        return 3
    return 1


def _investigate(path: Path, output: Path | None, save: bool, reports_dir: Path,
                 provider: str | None, max_products: int | None,
                 min_severity: str | None) -> int:
    from datasentinel.investigation import InvestigationEngine, build_investigator
    from datasentinel.pipeline import PipelineError, run_pipeline
    from datasentinel.reporting.qa_report import (
        build_report,
        default_report_path,
        render_investigations,
        render_text,
        write_json_report,
    )

    try:
        config = load_config(path)
        changes = {k: v for k, v in (("provider", provider), ("max_products", max_products),
                                     ("min_severity", min_severity)) if v is not None}
        if changes:
            settings = config.investigation.model_validate(
                {**config.investigation.model_dump(), **changes})
            config = config.model_copy(update={"investigation": settings})
        run = run_pipeline(config)
    except (ConfigError, ConnectorError, PipelineError, ValueError) as exc:
        log.error("%s", exc)
        return 1

    investigator, note = build_investigator(config.investigation)
    investigations = InvestigationEngine(config.investigation, investigator, note).investigate(run)
    report = build_report(config, run, investigations=investigations)
    print(render_text(report))
    print()
    print(render_investigations(report))
    if save:
        target = write_json_report(report, output or default_report_path(reports_dir))
        print()
        print(f"JSON report written to {target}")
    return 0


def _serve(config_path: Path, data_dir: Path, host: str, port: int, interval: float,
           monitor: bool, demo: bool = False) -> int:
    import uvicorn

    from datasentinel.monitor import MonitorService, Store
    from datasentinel.monitor.api import create_app

    if host not in ("127.0.0.1", "localhost", "::1"):
        log.warning("Serving on %s: the dashboard has no login, so anyone who can reach "
                    "this address can see results and start checks.", host)
    store = Store(data_dir / "datasentinel.db")
    service = MonitorService(store)
    if not store.list_integrations():
        try:
            integration = service.register(config_path, interval_minutes=interval)
        except ConfigError as exc:
            log.error("%s", exc)
            return 1
        log.info("Added integration '%s' from %s", integration.name, config_path)
    if demo:
        from datasentinel.monitor.demo import add_demo_connections

        demo_dir = Path.cwd() / "config" / "demo"
        if not demo_dir.is_dir():
            log.error("%s not found: run this from the project folder", demo_dir)
            return 1
        for integration in add_demo_connections(service, demo_dir, interval):
            # plain "->": a Windows console (cp1252) cannot print the arrow
            print(f"Added demo connection: {integration.name.replace('→', '->')}")
    if monitor:
        service.start_scheduler()
    web_dist = Path.cwd() / "web" / "dist"
    app = create_app(service, static_dir=web_dist if web_dist.is_dir() else None)
    print(f"DataSentinel dashboard API on http://{host}:{port}  "
          f"(live monitoring: {'on' if monitor else 'off'})  - press Ctrl+C to stop")
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    finally:
        service.shutdown(wait=False)
        store.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    load_dotenv(Path.cwd() / ".env")  # explicit path: never pick up a stray .env
    settings = get_settings()
    configure_logging(settings.log_level)

    parser = argparse.ArgumentParser(prog="datasentinel", description="DataSentinel AI")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    check = sub.add_parser("check-config", help="validate a YAML run configuration")
    check.add_argument("--config", type=Path, default=settings.config_path)

    fetch = sub.add_parser("fetch", help="fetch products from the configured APIs")
    fetch.add_argument("--config", type=Path, default=settings.config_path)
    fetch.add_argument("--side", choices=["source", "destination", "both"], default="both")
    fetch.add_argument("--show", type=int, default=3, help="print the first N items")
    fetch.add_argument("--output", type=Path, help="write raw items to this JSON file")

    mapcmd = sub.add_parser("map", help="fetch both APIs and map records to canonical products")
    mapcmd.add_argument("--config", type=Path, default=settings.config_path)
    mapcmd.add_argument("--all", action="store_true", help="list every product, not only issues")
    mapcmd.add_argument("--output", type=Path, help="write canonical products to this JSON file")

    compare = sub.add_parser("compare", help="fetch, map and compare both APIs (QA report)")
    compare.add_argument("--config", type=Path, default=settings.config_path)
    compare.add_argument("--output", type=Path, help="JSON report path (default: reports/)")
    compare.add_argument("--no-save", action="store_true", help="print only, write no file")
    compare.add_argument("--fail-on-discrepancy", action="store_true",
                         help="exit with code 3 if any (not suppressed) discrepancy is found")
    compare.add_argument("--fail-on", nargs="?", const="config",
                         choices=["config", *[s.value for s in Severity]],
                         help="exit with code 3 if the quality gate fails; optional level "
                              "overrides rules.fail_on from the YAML (for CI)")

    qa = sub.add_parser("qa", help="run the data QA suite with pytest (one test per product)")
    qa.add_argument("--config", type=Path, default=settings.config_path)
    qa.add_argument("--junit", type=Path, help="JUnit XML path (default: reports/qa-*.xml)")
    qa.add_argument("--no-save", action="store_true", help="print only, write no files")
    qa.add_argument("--fail-on", choices=[s.value for s in Severity],
                    help="override rules.fail_on from the YAML")
    qa.add_argument("pytest_args", nargs="*",
                    help="extra pytest arguments after --, e.g. -- -k SKU-1002")

    inv = sub.add_parser("investigate",
                         help="compare, then explain likely causes (Claude or playbook)")
    inv.add_argument("--config", type=Path, default=settings.config_path)
    inv.add_argument("--output", type=Path, help="JSON report path (default: reports/)")
    inv.add_argument("--no-save", action="store_true", help="print only, write no file")
    inv.add_argument("--provider", choices=["auto", "claude", "playbook"],
                     help="override investigation.provider from the YAML")
    inv.add_argument("--max-products", type=int, help="override investigation.max_products")
    inv.add_argument("--min-severity", choices=[s.value for s in Severity],
                     help="override investigation.min_severity")

    serve = sub.add_parser("serve", help="live monitoring + dashboard API")
    serve.add_argument("--config", type=Path, default=settings.config_path,
                       help="YAML used to create the first integration if there is none")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--interval", type=float, default=5.0,
                       help="minutes between checks for a new integration (default 5)")
    serve.add_argument("--no-monitor", action="store_true",
                       help="serve the API without automatic checks")
    serve.add_argument("--demo", action="store_true",
                       help="also add the drifting demo stores (start them with "
                            "`python -m datasentinel.mock_apis all`)")

    args = parser.parse_args(argv)
    if args.command == "check-config":
        return _check_config(args.config)
    if args.command == "fetch":
        return _fetch(args.config, args.side, args.show, args.output)
    if args.command == "map":
        return _map(args.config, args.output, args.all)
    if args.command == "compare":
        return _compare(args.config, args.output, not args.no_save,
                        args.fail_on_discrepancy, settings.reports_dir, args.fail_on)
    if args.command == "serve":
        return _serve(args.config, settings.data_dir, args.host, args.port, args.interval,
                      not args.no_monitor, args.demo)
    if args.command == "investigate":
        return _investigate(args.config, args.output, not args.no_save, settings.reports_dir,
                            args.provider, args.max_products, args.min_severity)
    if args.command == "qa":
        return _qa(args.config, args.junit, not args.no_save, settings.reports_dir,
                   args.fail_on, args.pytest_args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
