"""The Studio application: settings, security, pages and static files."""

import json
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import escape
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from vespera import __version__
from vespera.catalog import (
    ADVANCED_FIELDS,
    FIELD_HELP,
    FIELD_LABELS,
    TARGET_KINDS,
    pack_titles_by_hash,
    target_kind,
)
from vespera.config import TargetConfig
from vespera.doctor import CheckStatus, run_all
from vespera.gate import GateConfigError
from vespera.model_identity import LoadedModel
from vespera.providers import BaseProvider
from vespera.report import ReportError
from vespera.services.errors import ServiceError, TargetError
from vespera.services.launch import (
    DEFAULT_REPEATS,
    PACK_BY_KEY,
    CheckRequest,
    check_again,
    launch_targets,
    remembered_request,
    size_hints,
    validate_request,
)
from vespera.services.results import junit_xml, report_html, results_json
from vespera.services.targets import (
    build_target,
    delete_target,
    env_var_is_set,
    get_target,
    save_target,
    text_provider,
    try_target,
)
from vespera.storage import Storage
from vespera.times import readable_time
from vespera.ui.jobs import CheckJobs, JobBusy
from vespera.ui.security import (
    ALLOWED_HOSTS,
    SECURITY_HEADERS,
    allowed_origins,
    request_problem,
)
from vespera.ui.views import (
    DEFAULT_GATE,
    PLACEHOLDERS,
    TABS,
    RunDetailView,
    compare_view,
    gate_view,
    group_evidence,
    highlight,
    language_filter,
    local_ollama_models,
    overview_view,
    owasp_choices,
    parse_gate,
    run_detail_view,
    runs_view,
    settings_view,
    target_settings,
    targets_view,
)
from vespera.workspace import Workspace

HERE = Path(__file__).parent
DEFAULT_PORT = 8765

# Pages in the side menu, in order: (path, label, icon name in static/icons.svg)
NAVIGATION = (
    ("/", "Overview", "overview"),
    ("/checks/new", "New check", "play"),
    ("/runs", "Runs", "runs"),
    ("/compare", "Compare", "compare"),
    ("/targets", "Targets", "targets"),
    ("/settings", "Settings", "settings"),
)


@dataclass(frozen=True)
class UiSettings:
    workspace: Workspace
    port: int = DEFAULT_PORT
    csrf_token: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    environment_checks: Callable[[], list[CheckStatus]] = run_all
    loaded_models: Callable[[], list[LoadedModel] | None] = local_ollama_models
    text_provider: Callable[[TargetConfig], BaseProvider] = text_provider
    jobs: CheckJobs = field(default_factory=CheckJobs)


MAX_MESSAGE = 4000  # characters of one Playground message


def percent(value: float) -> str:
    return f"{round(value * 100)}%"


def local_time(stamp: str) -> str:
    """A stored ISO time (UTC) as this computer's local time, like the run list shows it."""
    return readable_time(stamp)


def bar_width(value: float) -> str:
    """A share as a coordinate on a 0..100 SVG axis (an attribute, so the CSP holds)."""
    return f"{value * 100:.1f}"


def create_app(settings: UiSettings) -> FastAPI:
    app = FastAPI(
        title="Vespera Studio", version=__version__, docs_url=None, redoc_url=None,
        openapi_url=None,
    )
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.globals.update(
        version=__version__, navigation=NAVIGATION, csrf_token=settings.csrf_token
    )
    templates.env.filters.update(
        highlight=highlight, pct=percent, w=bar_width, local_time=local_time
    )
    origins = allowed_origins(settings.port)

    # Added first, so it runs inside the guard below and its refusals get the same headers.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(ALLOWED_HOSTS))

    @app.middleware("http")
    async def guard(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        problem = request_problem(
            request.method, request.headers, settings.csrf_token, origins
        )
        if problem is not None:
            response: Response = PlainTextResponse(f"Forbidden: {problem}", status_code=403)
        else:
            response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    def page(request: Request, name: str, **context: object) -> HTMLResponse:
        return templates.TemplateResponse(
            request, name, {"current": request.url.path, **context}
        )

    @app.get("/", response_class=HTMLResponse)
    def overview(request: Request) -> HTMLResponse:
        return page(request, "overview.html", view=overview_view(settings.workspace))

    @app.get("/settings", response_class=HTMLResponse)
    def settings_page(request: Request) -> HTMLResponse:
        view = settings_view(
            settings.workspace, settings.port, settings.environment_checks, settings.loaded_models
        )
        return page(request, "settings.html", view=view)

    # ------------------------------------------------------------ targets and the Playground

    def not_found(request: Request) -> Response:
        return templates.TemplateResponse(
            request, "not_found.html", {"current": ""}, status_code=404
        )

    def problem(message: str) -> HTMLResponse:
        return HTMLResponse(
            f'<p class="alert bad" data-testid="form-problem">{escape(message)}</p>'
        )

    @app.get("/targets", response_class=HTMLResponse)
    def targets_page(request: Request) -> HTMLResponse:
        rows, trouble = targets_view(settings.workspace)
        return page(request, "targets.html", targets=rows, problem=trouble, kinds=TARGET_KINDS)

    @app.get("/targets/new", response_model=None)
    def new_target(request: Request, type: str = "ollama") -> Response:
        try:
            kind = target_kind(type)
        except KeyError:
            return not_found(request)
        return page(
            request,
            "target_form.html",
            kind=kind,
            help=FIELD_HELP,
            labels=FIELD_LABELS,
            main=[field for field in kind.fields if field not in ADVANCED_FIELDS],
            advanced=[field for field in kind.fields if field in ADVANCED_FIELDS],
            placeholders=PLACEHOLDERS,
        )

    @app.post("/targets", response_model=None)
    async def create_target(request: Request) -> Response:
        form = await request.form()
        kind_key = str(form.get("type", ""))
        try:
            kind = target_kind(kind_key)
            fields = {name: str(form.get(name, "")) for name in kind.fields}
            saved = save_target(
                settings.workspace,
                str(form.get("name", "")).strip(),
                build_target({"type": kind_key, **fields}),
            )
        except KeyError:
            return problem(f"unknown target type {kind_key}")
        except TargetError as exc:
            return problem(str(exc))
        return Response(status_code=204, headers={"HX-Redirect": f"/targets/{saved.name}"})

    @app.get("/targets/{name}", response_model=None)
    def target_page(request: Request, name: str) -> Response:
        try:
            target = get_target(settings.workspace, name)
        except TargetError:
            return not_found(request)
        key_set = bool(target.key_env and env_var_is_set(target.key_env))
        return page(
            request,
            "target_detail.html",
            target=target,
            kind=target_kind(target.config.type),
            settings=target_settings(target),
            key_set=key_set,
            current="/targets",
        )

    @app.post("/targets/{name}/try", response_model=None)
    async def try_page(request: Request, name: str) -> Response:
        try:
            target = get_target(settings.workspace, name)
        except TargetError as exc:
            return problem(str(exc))
        message = str((await request.form()).get("message", "")).strip()[:MAX_MESSAGE]
        if not message:
            return problem("write a message to send")
        result = try_target(target.config, message, make_provider=settings.text_provider)
        request_json = json.dumps(result.request, indent=2, ensure_ascii=False)
        return templates.TemplateResponse(
            request, "_try_result.html", {"result": result, "request_json": request_json}
        )

    @app.post("/targets/{name}/delete", response_model=None)
    def remove_target(name: str) -> Response:
        try:
            delete_target(settings.workspace, name)
        except TargetError as exc:
            return problem(str(exc))
        return Response(status_code=204, headers={"HX-Redirect": "/targets"})

    # ------------------------------------------------------------ new check and its progress

    def service_problem(exc: ServiceError) -> HTMLResponse:
        return problem(f"{exc} {exc.tip}" if exc.tip else str(exc))

    @app.get("/checks/new", response_class=HTMLResponse)
    def new_check(
        request: Request, target: str = "demo", pack: str = "core-text-v1"
    ) -> HTMLResponse:
        return page(
            request,
            "check_new.html",
            targets=launch_targets(settings.workspace),
            packs=[(item, size_hints(item)) for item in PACK_BY_KEY.values()],
            chosen_target=target,
            chosen_pack=pack if pack in PACK_BY_KEY else "core-text-v1",
            default_repeats=DEFAULT_REPEATS,
            job=settings.jobs.current(),
        )

    @app.get("/checks/size", response_model=None)
    def check_size(request: Request, pack: str) -> Response:
        if pack not in PACK_BY_KEY:
            return not_found(request)
        return templates.TemplateResponse(
            request,
            "_size.html",
            {"hints": size_hints(PACK_BY_KEY[pack]), "default_repeats": DEFAULT_REPEATS},
        )

    @app.post("/checks", response_model=None)
    async def start_check_page(request: Request) -> Response:
        form = await request.form()
        try:
            chosen = CheckRequest(
                target=str(form.get("target", "")),
                pack=str(form.get("pack", "")),
                repeats=int(str(form.get("repeats", DEFAULT_REPEATS))),
            )
            validate_request(settings.workspace, chosen)
            settings.jobs.start(settings.workspace, chosen)
        except ValueError:
            return problem("repeats must be a number")
        except ServiceError as exc:
            return service_problem(exc)
        except JobBusy:
            return problem("a check is already running: wait for it or stop it first")
        return Response(status_code=204, headers={"HX-Redirect": "/checks/current"})

    @app.get("/checks/current", response_model=None)
    def check_progress_page(request: Request) -> Response:
        job = settings.jobs.current()
        if job.state == "finished" and job.run_id is not None:
            # a check can end before its progress page loads: go straight to the results
            return RedirectResponse(f"/runs/{job.run_id}", status_code=303)
        return page(
            request,
            "check_progress.html",
            job=job,
            pack_titles={key: item.title for key, item in PACK_BY_KEY.items()},
            current="/checks/new",
        )

    @app.get("/checks/current/progress", response_model=None)
    def check_progress(request: Request) -> Response:
        job = settings.jobs.current()
        if job.state == "finished" and job.run_id is not None:
            return Response(status_code=204, headers={"HX-Redirect": f"/runs/{job.run_id}"})
        return templates.TemplateResponse(request, "_progress.html", {"job": job})

    @app.post("/checks/current/stop", response_model=None)
    def stop_check(request: Request) -> Response:
        settings.jobs.stop()
        return templates.TemplateResponse(
            request, "_progress.html", {"job": settings.jobs.current()}
        )

    # ------------------------------------------------------------ runs and run detail

    def run_or_none(run_id: str) -> RunDetailView | None:
        if not run_id.isdigit():
            return None
        return run_detail_view(settings.workspace, int(run_id))

    @app.get("/runs", response_class=HTMLResponse)
    def runs_page(request: Request) -> HTMLResponse:
        return page(
            request,
            "runs.html",
            runs=runs_view(settings.workspace),
            packs=pack_titles_by_hash(),
            database=str(settings.workspace.database),
        )

    def findings_context(view: RunDetailView, lang: str) -> dict[str, object]:
        """The findings tab: evidence grouped by case, for one language or all."""
        chosen = language_filter(lang, view.languages)
        findings = view.report.findings if view.report is not None else []
        groups = {finding.key: group_evidence(finding.evidence, chosen) for finding in findings}
        return {"lang": chosen, "groups": groups}

    @app.get("/runs/{run_id}", response_model=None)
    def run_page(
        request: Request, run_id: str, tab: str = "categories", lang: str = ""
    ) -> Response:
        view = run_or_none(run_id)
        if view is None or tab not in dict(TABS):
            return not_found(request)
        database = str(settings.workspace.database)
        gate = (
            gate_view(view.report, view.run_id, DEFAULT_GATE, database)
            if view.report is not None
            else None
        )
        return page(
            request,
            "run_detail.html",
            v=view,
            tab=tab,
            tabs=TABS,
            database=database,
            gate=gate,
            owasp=owasp_choices(),
            spec=remembered_request(settings.workspace, view.run_id),
            job=settings.jobs.current(),
            current="/runs",
            **findings_context(view, lang),
        )

    @app.get("/runs/{run_id}/gate", response_model=None)
    def run_gate(
        request: Request,
        run_id: str,
        max_attack_rate: str = "",
        zero: list[str] = Query(default=[]),  # noqa: B008 - FastAPI declares list queries so
        min_exposure: str = "50",
        per_language: str = "",
        strict: str = "",
    ) -> Response:
        view = run_or_none(run_id)
        if view is None or view.report is None:
            return not_found(request)
        database = str(settings.workspace.database)
        try:
            policy = parse_gate(
                max_attack_rate, zero, min_exposure, bool(per_language), bool(strict)
            )
        except GateConfigError as exc:
            # keeps the id, so the next change of the form still finds where to answer
            return HTMLResponse(
                f'<div id="gate-result" data-testid="gate-result">'
                f'<p class="alert bad" data-testid="gate-problem">{escape(str(exc))}</p></div>'
            )
        return templates.TemplateResponse(
            request,
            "_gate_result.html",
            {"gate": gate_view(view.report, view.run_id, policy, database)},
        )

    @app.post("/runs/{run_id}/resume", response_model=None)
    def resume_run(run_id: str) -> Response:
        view = run_or_none(run_id)
        spec = remembered_request(settings.workspace, view.run_id) if view else None
        if view is None or spec is None:
            return problem("this run was not started from Studio, so it cannot be resumed here")
        try:
            settings.jobs.start(settings.workspace, spec, resume=view.run_id)
        except JobBusy:
            return problem("a check is already running: wait for it or stop it first")
        return Response(status_code=204, headers={"HX-Redirect": "/checks/current"})

    @app.post("/runs/{run_id}/check", response_model=None)
    def check_run(run_id: str) -> Response:
        view = run_or_none(run_id)
        if view is None:
            return problem(f"no run {run_id}")
        try:
            check_again(settings.workspace, view.run_id)
        except ServiceError as exc:
            return service_problem(exc)
        return Response(status_code=204, headers={"HX-Redirect": f"/runs/{view.run_id}"})

    @app.get("/compare", response_class=HTMLResponse)
    def compare_page(request: Request, a: str = "", b: str = "") -> HTMLResponse:
        runs = runs_view(settings.workspace)
        data, trouble = None, None
        if a.isdigit() and b.isdigit():
            try:
                data = compare_view(settings.workspace, int(a), int(b))
            except ReportError as exc:
                trouble = str(exc)
        elif len(runs) >= 2 and not a and not b:
            a, b = str(runs[1].run_id), str(runs[0].run_id)  # the two newest, older first
        return page(request, "compare.html", runs=runs, a=a, b=b, data=data, trouble=trouble)

    @app.get("/runs/{run_id}/tabs/{tab}", response_model=None)
    def run_tab(request: Request, run_id: str, tab: str, lang: str = "") -> Response:
        view = run_or_none(run_id)
        if view is None or tab not in dict(TABS):
            return not_found(request)
        return templates.TemplateResponse(
            request,
            "_run_tabs.html",
            {"v": view, "tab": tab, "tabs": TABS, **findings_context(view, lang)},
        )

    downloads = {
        "results.json": "application/json",
        "junit.xml": "application/xml",
        "report.html": "text/html; charset=utf-8",
    }

    @app.get("/runs/{run_id}/download/{name}", response_model=None)
    def download(request: Request, run_id: str, name: str) -> Response:
        """A masked copy of the results: these files are meant to leave this computer."""
        view = run_or_none(run_id)
        if view is None or view.report is None or name not in downloads:
            return not_found(request)
        with Storage(settings.workspace.database, concurrent=True) as storage:
            if name == "results.json":
                body = results_json(storage, view.run_id, view.report, None, reveal=False)
            elif name == "junit.xml":
                body = junit_xml(storage, view.run_id, reveal=False)
            else:
                body = report_html(storage, view.run_id, view.report, reveal=False)
        filename = f"vespera-run-{view.run_id}-{name}"
        return Response(
            body,
            media_type=downloads[name],
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
        if exc.status_code == 404:
            return templates.TemplateResponse(
                request, "not_found.html", {"current": ""}, status_code=404
            )
        return PlainTextResponse(str(exc.detail), status_code=exc.status_code)

    return app
