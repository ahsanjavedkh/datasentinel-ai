"""Structured QA reports for a comparison run: JSON (for machines) and text (for people).

Reports contain product data and API names/URLs only. URLs pass through
safe_url(), and no credential value is ever available to this module.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from datasentinel import __version__
from datasentinel.config.models import DataSentinelConfig
from datasentinel.connectors.errors import safe_url
from datasentinel.pipeline import RunResult, SideRun

if TYPE_CHECKING:
    from datasentinel.investigation import InvestigationReport

REPORT_VERSION = 2  # 2: severity, rule and quality gate (Phase 6)


def _side_info(endpoint_url: str, side: SideRun) -> dict[str, Any]:
    return {
        "name": side.fetch.api_name,
        "url": safe_url(endpoint_url),
        "records_fetched": len(side.fetch.items),
        "pages": side.fetch.pages,
        "requests": side.fetch.requests,
        "canonical_products": len(side.mapping.products),
        "unmappable_records": len(side.mapping.unmappable),
    }


def build_report(
    config: DataSentinelConfig,
    run: RunResult,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    investigations: InvestigationReport | None = None,
) -> dict[str, Any]:
    comparison = run.comparison
    report = {
        "report_version": REPORT_VERSION,
        "tool": f"DataSentinel AI {__version__}",
        "generated_at": now().isoformat(timespec="seconds"),
        "project": config.project.name,
        "source": _side_info(config.source.products_url, run.source),
        "destination": _side_info(config.destination.products_url, run.destination),
        "comparison_settings": {
            "decimal_tolerance": str(config.comparison.decimal_tolerance),
            "case_insensitive_fields": list(config.comparison.case_insensitive_fields),
            "ignore_fields": list(config.comparison.ignore_fields),
            "compare_variants": config.comparison.compare_variants,
        },
        "rules_settings": {
            "fail_on": config.rules.fail_on.value,
            "type_severity_overrides": {
                k.value: v.value for k, v in config.rules.type_severity.items()
            },
            "rules": [r.name for r in config.rules.rules],
        },
        "summary": comparison.summary(),
        "quality_gate": run.rules.summary(),
        "clean_skus": list(comparison.clean_skus),
        "discrepancies": [c.to_dict() for c in run.rules.items],
    }
    if investigations is not None:
        report["investigations"] = investigations.to_dict()
    return report


def write_json_report(report: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def default_report_path(reports_dir: Path, now: datetime | None = None) -> Path:
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return reports_dir / f"comparison-{stamp}.json"


def render_text(report: dict[str, Any]) -> str:
    """A compact, human-readable summary, grouped by SKU."""
    s, src, dst = report["summary"], report["source"], report["destination"]
    lines = [
        f"DataSentinel comparison: {src['name']} -> {dst['name']}  ({report['project']})",
        f"  source: {src['canonical_products']} products | "
        f"destination: {dst['canonical_products']} products",
        f"  matched SKUs: {s['matched_skus']} | clean: {s['clean_skus']} | "
        f"with issues: {s['skus_with_issues']} | "
        f"missing in destination: {s['missing_in_destination']} | "
        f"unexpected in destination: {s['unexpected_in_destination']}",
        f"  discrepancies: {s['total_discrepancies']}",
    ]
    gate = report["quality_gate"]
    lines.insert(1, f"  verdict: {gate['verdict']}  ({gate['blocking']} issue(s) at or above "
                    f"'{gate['fail_on']}'; highest: {gate['highest_severity'] or 'none'})")
    lines.append("  by severity: " + " | ".join(
        f"{level} {count}" for level, count in gate["by_severity"].items()))
    if gate["suppressed"]:
        lines.append(f"  accepted (suppressed by rules): {gate['suppressed']}")
    for kind, count in s["by_type"].items():
        lines.append(f"    {kind:<26}{count:>4}")

    current = object()
    for d in report["discrepancies"]:
        if d["sku"] != current:
            current = d["sku"]
            lines.append("")
            lines.append(d["sku"] or "(no SKU)")
        where = ".".join(p for p in (d["variant_sku"], d["field"]) if p) or "-"
        label = "accepted" if d["suppressed"] else d["severity"].upper()
        rule = f"  [rule: {d['rule']}]" if d["rule"] != "default" else ""
        lines.append(f"  {label:<9} {d['type']:<26} {where:<22} {d['detail']}{rule}")

    first = [d for d in report["discrepancies"]
             if not d["suppressed"] and d["severity"] == gate["highest_severity"]]
    if first:
        skus = list(dict.fromkeys(d["sku"] or "(no SKU)" for d in first))
        lines += ["", f"Fix first ({gate['highest_severity']}): {', '.join(skus)}"]

    if report["clean_skus"]:
        lines += ["", f"Clean (identical on both sides): {', '.join(report['clean_skus'])}"]
    return "\n".join(lines)


def render_investigations(report: dict[str, Any]) -> str:
    """Human-readable explanations (Phase 8), most severe products first."""
    inv = report.get("investigations")
    if not inv:
        return ""
    who = f"Claude ({inv['model']})" if inv["provider"] == "claude" else "built-in playbook"
    lines = [f"Investigation by {who}: {len(inv['items'])} product(s) at or above "
             f"'{inv['min_severity']}'"]
    lines += [f"  note: {n}" for n in inv["notes"]]
    for item in inv["items"]:
        by = "" if item["source"] == inv["provider"] else f"  [{item['source']}]"
        lines += [
            "",
            f"{item['sku']}  {item['severity'].upper()}  ({item['findings']} finding(s), "
            f"confidence: {item['confidence']}){by}",
            f"  Likely cause:  {item['likely_cause']}",
            f"  Suggested fix: {item['suggested_fix']}",
        ]
        lines += [f"  Check:         {c}" for c in item["checks"]]
        if item["note"]:
            lines.append(f"  Note:          {item['note']}")
    return "\n".join(lines)
