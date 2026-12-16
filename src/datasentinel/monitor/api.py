"""The dashboard's web API (FastAPI). The React app (step 2) calls these endpoints.

Local tool: binds to 127.0.0.1 by default and has no login of its own. Responses
contain results only, never credentials (reports use safe URLs; keys stay in .env).

Requests that change something (POST/PUT/PATCH/DELETE) must carry the header
``X-DataSentinel: 1`` and, if the browser sends an Origin, come from this same
address. Other websites open in the same browser can therefore not add connections,
write keys or make this server call other addresses (cross-site request forgery).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from datasentinel import __version__
from datasentinel.config.loader import ConfigError
from datasentinel.config.models import InvestigationConfig
from datasentinel.monitor.events import event_stream
from datasentinel.monitor.overview import connection_summary, overview
from datasentinel.monitor.paths import display_path
from datasentinel.monitor.presets import PRESETS
from datasentinel.monitor.service import MonitorService
from datasentinel.monitor.setup import (
    ConnectionDraft,
    EndpointDraft,
    MappingDraft,
    SecretStore,
    SetupError,
    SetupService,
    suggest_mapping,
)
from datasentinel.reporting.exports import findings_csv, issues_csv, junit_xml
from datasentinel.reporting.qa_report import render_text

CSRF_HEADER = "X-DataSentinel"
_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


class NewIntegration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config_path: str = Field(min_length=1, pattern=r"(?i)\.ya?ml$")
    name: str | None = Field(default=None, max_length=80)
    interval_minutes: float = Field(default=5.0, ge=0.5, le=1440)
    source_platform: str = Field(default="custom", max_length=30)
    destination_platform: str = Field(default="custom", max_length=30)
    data_types: str = Field(default="Products", max_length=120)


class IntegrationChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=80)
    interval_minutes: float | None = Field(default=None, ge=0.5, le=1440)
    enabled: bool | None = None


class SuggestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: dict[str, Any] | None = None        # discovery from /api/setup/test
    destination: dict[str, Any] | None = None
    source_preset: str = "custom"
    destination_preset: str = "custom"


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: EndpointDraft
    destination: EndpointDraft
    mapping: MappingDraft


class RulesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rules: dict[str, Any]
    investigation: dict[str, Any] | None = None


class AiKey(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: SecretStr | None = None    # empty or null: remove the saved key


_DOWNLOADS = {
    "json": ("application/json", "json"),
    "csv": ("text/csv; charset=utf-8", "csv"),
    "junit": ("application/xml", "xml"),
    "text": ("text/plain; charset=utf-8", "txt"),
}


def _download(body: str, kind: str, name: str) -> Response:
    media, ext = _DOWNLOADS[kind]
    return Response(body, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{name}.{ext}"'})


def create_app(service: MonitorService, *, static_dir: Path | None = None,
               setup: SetupService | None = None) -> FastAPI:
    app = FastAPI(title="DataSentinel AI dashboard API", version=__version__)
    store = service.store
    setup = setup or SetupService(service, connections_dir=Path.cwd() / "config" / "connections",
                                  secrets=SecretStore(Path.cwd() / ".env"))

    @app.middleware("http")
    async def same_site_only(request: Request, call_next):
        if request.method in _UNSAFE and request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            if request.headers.get(CSRF_HEADER) != "1" or (
                    origin and urlsplit(origin).netloc != request.headers.get("host")):
                return JSONResponse({"detail": "request refused: send it from the dashboard"},
                                    status_code=403)
        return await call_next(request)

    def _integration_or_404(integration_id: str):
        integration = store.get_integration(integration_id)
        if integration is None:
            raise HTTPException(404, f"unknown integration '{integration_id}'")
        return integration

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__,
                "scheduler_running": service.scheduler_running}

    @app.get("/api/overview")
    def get_overview(days: int = Query(7, ge=1, le=90)) -> dict[str, Any]:
        return overview(service, days=days)

    @app.get("/api/integrations")
    def list_integrations() -> list[dict[str, Any]]:
        return [connection_summary(service, i) for i in store.list_integrations()]

    @app.post("/api/integrations", status_code=201)
    def add_integration(body: NewIntegration) -> dict[str, Any]:
        try:
            integration = service.register(
                body.config_path, name=body.name, interval_minutes=body.interval_minutes,
                source_platform=body.source_platform,
                destination_platform=body.destination_platform, data_types=body.data_types)
        except ConfigError as exc:
            raise HTTPException(422, str(exc)) from exc
        return connection_summary(service, integration)

    @app.get("/api/integrations/{integration_id}")
    def get_integration(integration_id: str) -> dict[str, Any]:
        return connection_summary(service, _integration_or_404(integration_id))

    @app.patch("/api/integrations/{integration_id}")
    def change_integration(integration_id: str, body: IntegrationChanges) -> dict[str, Any]:
        _integration_or_404(integration_id)
        integration = store.update_integration(integration_id, **body.model_dump())
        service.bus.publish("integration.updated", integration_id=integration_id)
        return connection_summary(service, integration)  # type: ignore[arg-type]

    @app.delete("/api/integrations/{integration_id}", status_code=204)
    def delete_integration(integration_id: str) -> None:
        setup.forget(_integration_or_404(integration_id))
        store.delete_integration(integration_id)
        service.bus.publish("integration.removed", integration_id=integration_id)

    @app.post("/api/integrations/{integration_id}/run", status_code=202)
    def run_now(integration_id: str) -> dict[str, Any]:
        _integration_or_404(integration_id)
        started = service.trigger_check(integration_id, trigger="manual")
        return {"started": started,
                "reason": None if started else "a check is already running"}

    # -- connection set-up (step 3) -------------------------------------------
    @app.get("/api/setup/presets")
    def presets() -> list[dict[str, Any]]:
        return list(PRESETS)

    @app.post("/api/setup/test")
    def test_endpoint(body: EndpointDraft) -> dict[str, Any]:
        return setup.test_endpoint(body)

    @app.post("/api/setup/suggest")
    def suggest(body: SuggestRequest) -> dict[str, Any]:
        return suggest_mapping(body.source, body.destination, body.source_preset,
                               body.destination_preset)

    @app.post("/api/setup/preview")
    def preview(body: PreviewRequest) -> dict[str, Any]:
        try:
            return setup.preview(body.source, body.destination, body.mapping)
        except SetupError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/connections", status_code=201)
    def create_connection(body: ConnectionDraft) -> dict[str, Any]:
        try:
            integration = setup.create(body)
        except (SetupError, ConfigError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return connection_summary(service, integration)

    @app.get("/api/connections/{integration_id}")
    def get_connection(integration_id: str) -> dict[str, Any]:
        try:
            return setup.describe(_integration_or_404(integration_id))
        except ConfigError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.put("/api/connections/{integration_id}")
    def update_connection(integration_id: str, body: ConnectionDraft) -> dict[str, Any]:
        try:
            integration = setup.update(_integration_or_404(integration_id), body)
        except (SetupError, ConfigError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return connection_summary(service, integration)

    @app.get("/api/runs")
    def list_runs(integration_id: str | None = None,
                  status: Literal["passed", "failed", "error", "running"] | None = None,
                  limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
        runs = store.list_runs(integration_id=integration_id,
                               limit=limit if status is None else 5000)
        if status:
            runs = [r for r in runs if r["status"] == status][:limit]
        names = {i.id: i.name for i in store.list_integrations()}
        return [{**r, "integration_name": names.get(r["integration_id"])} for r in runs]

    @app.get("/api/runs/{run_id}/download")
    def download_run(run_id: int,
                     format: Literal["json", "csv", "junit", "text"] = "json") -> Response:
        run = store.get_run(run_id, with_report=True)
        if run is None:
            raise HTTPException(404, "unknown check")
        integration = store.get_integration(run["integration_id"])
        connection = integration.name if integration else run["integration_id"]
        name = f"datasentinel-check-{run_id}"
        if format == "junit":
            return _download(junit_xml(run, connection), "junit", name)
        report = run.get("report")
        if not report:
            raise HTTPException(404, "this check stopped before comparing, so it has no "
                                     "report (JUnit XML is still available)")
        if format == "csv":
            return _download(findings_csv(report), "csv", name)
        if format == "text":
            return _download(render_text(report), "text", name)
        return _download(json.dumps(report, indent=2, ensure_ascii=False), "json", name)

    @app.get("/api/export/issues.csv")
    def export_issues(status: Literal["open", "resolved", "all"] = "all",
                      severity: Literal["critical", "high", "medium", "low", "info"] | None = None,
                      integration_id: str | None = None,
                      q: str | None = Query(None, max_length=100)) -> Response:
        issues = store.list_issues(status=None if status == "all" else status,
                                   severity=severity, integration_id=integration_id,
                                   search=q, limit=100000)
        return _download(issues_csv(issues), "csv", f"datasentinel-issues-{status}")

    # -- settings (step 4) ----------------------------------------------------------
    @app.get("/api/settings")
    def settings() -> dict[str, Any]:
        default = InvestigationConfig()
        connections = []
        for integration in store.list_integrations():
            try:
                provider = setup.rules(integration)["investigation"]["provider"]
            except ConfigError:
                provider = None
            connections.append({"id": integration.id, "name": integration.name,
                                "provider": provider})
        return {
            "version": __version__,
            "scheduler_running": service.scheduler_running,
            "database": display_path(store.path),
            "env_file": display_path(setup.secrets.env_file),
            "connections_dir": display_path(setup.connections_dir),
            "ai": {"key_env": default.api_key_env,
                   "key_set": setup.secrets.is_set(default.api_key_env),
                   "model": default.model, "connections": connections},
        }

    @app.put("/api/settings/ai-key")
    def save_ai_key(body: AiKey) -> dict[str, Any]:
        name = InvestigationConfig().api_key_env
        value = body.key.get_secret_value().strip() if body.key else ""
        if "\n" in value or "\r" in value:
            raise HTTPException(422, "the key must be a single line")
        if value:
            setup.secrets.save({name: value})
        else:
            setup.secrets.remove([name], only_generated=False)
        return {"key_env": name, "key_set": bool(value)}

    @app.get("/api/connections/{integration_id}/rules")
    def get_rules(integration_id: str) -> dict[str, Any]:
        try:
            return setup.rules(_integration_or_404(integration_id))
        except ConfigError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.put("/api/connections/{integration_id}/rules")
    def put_rules(integration_id: str, body: RulesUpdate) -> dict[str, Any]:
        integration = _integration_or_404(integration_id)
        try:
            setup.save_rules(integration, body.rules, body.investigation)
            return setup.rules(store.get_integration(integration_id))  # type: ignore[arg-type]
        except (SetupError, ConfigError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: int) -> dict[str, Any]:
        run = store.get_run(run_id, with_report=True)
        if run is None:
            raise HTTPException(404, "unknown run")
        return run

    @app.get("/api/issues")
    def list_issues(status: Literal["open", "resolved", "all"] = "open",
                    severity: Literal["critical", "high", "medium", "low", "info"] | None = None,
                    integration_id: str | None = None, q: str | None = Query(None, max_length=100),
                    limit: int = Query(200, ge=1, le=1000)) -> list[dict[str, Any]]:
        return store.list_issues(status=None if status == "all" else status,
                                 severity=severity, integration_id=integration_id,
                                 search=q, limit=limit)

    @app.get("/api/issues/{issue_id}")
    def get_issue(issue_id: int) -> dict[str, Any]:
        issue = store.get_issue(issue_id)
        if issue is None:
            raise HTTPException(404, "unknown issue")
        return issue

    @app.post("/api/issues/{issue_id}/investigate")
    def investigate(issue_id: int,
                    provider: Literal["auto", "claude", "playbook"] | None = None
                    ) -> dict[str, Any]:
        issue = service.investigate_issue(issue_id, provider=provider)
        if issue is None:
            raise HTTPException(404, "unknown issue")
        return issue

    @app.get("/api/notifications")
    def notifications(hours: float = Query(24, gt=0, le=720)) -> list[dict[str, Any]]:
        return service.notifications(hours=hours)

    @app.get("/api/search")
    def search(q: str = Query(min_length=1, max_length=100)) -> dict[str, Any]:
        needle = q.lower()
        integrations = [i.to_dict() for i in store.list_integrations()
                        if needle in i.name.lower() or needle in i.id]
        return {"integrations": integrations,
                "issues": store.list_issues(status=None, search=q, limit=20)}

    @app.get("/api/events")
    def events() -> StreamingResponse:
        return StreamingResponse(event_stream(service.bus), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache",
                                          "X-Accel-Buffering": "no"})

    if static_dir and (static_dir / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=static_dir / "assets", check_dir=False),
                  name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> FileResponse:
            if path == "api" or path.startswith("api/"):
                raise HTTPException(404, "unknown API endpoint")  # never the page for /api
            candidate = (static_dir / path).resolve()
            if path and candidate.is_file() and static_dir.resolve() in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(static_dir / "index.html")  # React handles the route

    return app
