"""Download formats for stored check results: CSV (spreadsheets) and JUnit XML (CI tools).

Values come from external APIs, so they are untrusted: CSV cells that a spreadsheet
would run as a formula are prefixed with an apostrophe, and XML is built with
ElementTree so every value is escaped.
"""

from __future__ import annotations

import csv
import io
import json
import xml.etree.ElementTree as ET  # noqa: S405 - building XML, never parsing it
from collections.abc import Iterable
from typing import Any

from datasentinel.core.enums import Severity

_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False) if isinstance(value, dict | list) \
            else str(value)
    if value.startswith(_FORMULA_START):
        return "'" + value                   # shown as text, never run as a formula
    return value


def _csv(header: list[str], rows: Iterable[list[Any]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([_cell(v) for v in row])
    return "﻿" + out.getvalue()        # BOM: Excel opens UTF-8 correctly


def findings_csv(report: dict[str, Any]) -> str:
    """Every finding of one check, one row each."""
    header = ["sku", "severity", "type", "variant_sku", "field", "source_value",
              "destination_value", "detail", "rule", "accepted"]
    rows = ([d["sku"], d["severity"], d["type"], d["variant_sku"], d["field"],
             d["source_value"], d["destination_value"], d["detail"], d["rule"],
             "yes" if d["suppressed"] else "no"]
            for d in report.get("discrepancies", []))
    return _csv(header, rows)


def issues_csv(issues: list[dict[str, Any]]) -> str:
    """Tracked issues (open and/or resolved) with their history."""
    header = ["id", "connection", "sku", "severity", "type", "location", "status",
              "source_value", "destination_value", "detail", "first_seen", "last_seen",
              "resolved_at", "seen_in_checks", "rule", "explanation"]
    rows = ([i["id"], i.get("integration_name"), i["sku"], i["severity"], i["type"],
             i["location"], i["status"], i["source_value"], i["destination_value"],
             i["detail"], i["first_seen"], i["last_seen"], i["resolved_at"],
             i["occurrences"], i["rule"],
             (i.get("explanation") or {}).get("likely_cause")]
            for i in issues)
    return _csv(header, rows)


def junit_xml(run: dict[str, Any], connection: str) -> str:
    """One test case per product: it fails when a finding reaches the quality gate.

    A check that could not run (API down, bad key) is reported as one test error.
    """
    suite = ET.Element("testsuite", name=f"DataSentinel: {connection}",
                       timestamp=run["started_at"] or "",
                       time=f"{(run.get('duration_ms') or 0) / 1000:.3f}")
    report = run.get("report")
    tests = failures = errors = 0
    if run["status"] == "error" or not report:
        case = ET.SubElement(suite, "testcase", classname="datasentinel.check",
                             name="fetch and compare")
        ET.SubElement(case, "error", message=run.get("error") or "check did not finish")
        tests, errors = 1, 1
    else:
        gate = Severity(report["quality_gate"]["fail_on"])
        by_sku: dict[str, list[dict[str, Any]]] = {}
        for d in report["discrepancies"]:
            by_sku.setdefault(d["sku"] or "(no SKU)", []).append(d)
        for sku in sorted(set(by_sku) | set(report.get("clean_skus", []))):
            tests += 1
            case = ET.SubElement(suite, "testcase", classname=f"datasentinel.{connection}",
                                 name=sku)
            found = by_sku.get(sku, [])
            blocking = [d for d in found if not d["suppressed"]
                        and Severity(d["severity"]).at_least(gate)]
            lines = [f"{d['severity'].upper()} {d['type']} "
                     f"{'.'.join(p for p in (d['variant_sku'], d['field']) if p) or '-'}: "
                     f"{d['detail']}" for d in found]
            if blocking:
                failures += 1
                failure = ET.SubElement(case, "failure", type="data_integrity",
                                        message=f"{len(blocking)} finding(s) at or above "
                                                f"'{gate.value}'")
                failure.text = "\n".join(lines)
            elif lines:
                ET.SubElement(case, "system-out").text = "\n".join(lines)
    suite.set("tests", str(tests))
    suite.set("failures", str(failures))
    suite.set("errors", str(errors))
    root = ET.Element("testsuites")
    root.append(suite)
    ET.indent(root)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")
