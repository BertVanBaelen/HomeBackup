import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import ConfigInvalid
from .models import (
    BackupType,
    ConfigStatus,
    Device,
    Item,
    ItemCheck,
    ItemView,
    Listing,
    LogLine,
    Plan,
    RestoreItem,
    Result,
    RunDetail,
    RunSummary,
    Settings,
    Status,
    Target,
    TargetIn,
    TargetTest,
    TargetView,
)
from .restore import restorable
from .scheduler import Scheduler
from .store import BadPath, Conflict, InUse, Refused, Store
from .typeload import PlanError


class TypeSource(BaseModel):
    fingerprint: str
    files: dict[str, str]


class Approve(BaseModel):
    fingerprint: str


class Acknowledge(BaseModel):
    source: str
    where: str


class RunPage(BaseModel):
    runs: list[RunSummary]
    total: int
    counts: dict[str, int]
    restorable: list[str]  # ids of each existing item's newest good run: only those rows offer Restore


class RestoreStart(BaseModel):
    dry_run_id: str
    item_ids: list[str]


class RestoreStarted(BaseModel):
    run_id: str


class RunWithLog(BaseModel):
    run: RunDetail
    log: list[LogLine]


def build_api(store: Store) -> APIRouter:
    api = APIRouter(prefix="/api/v1")

    def item_or_404(item_id: str) -> Item:
        if item := store.items.get(item_id):
            return item
        raise HTTPException(404, "Item not found")

    # --- status and items ----------------------------------------------------------------
    @api.get("/status")
    def status() -> Status:
        return store.status()

    @api.get("/items")
    def items() -> list[ItemView]:
        return store.item_views()

    @api.get("/items/{item_id}")
    def item(item_id: str) -> Item:
        return item_or_404(item_id)

    @api.post("/items", status_code=201)
    def create_item(item: Item) -> Item:
        try:
            return store.save_item(item)
        except KeyError:
            raise HTTPException(422, "Unknown target")
        except Refused as e:
            raise HTTPException(422, {"code": e.message.code, "params": e.message.params}) from None

    @api.put("/items/{item_id}")
    def update_item(item_id: str, item: Item) -> Item:
        item_or_404(item_id)
        try:
            return store.save_item(item, item_id)
        except KeyError:
            raise HTTPException(422, "Unknown target")
        except Refused as e:
            raise HTTPException(422, {"code": e.message.code, "params": e.message.params}) from None

    @api.post("/items/{item_id}/acknowledge")
    def acknowledge(item_id: str, body: Acknowledge) -> Item:
        item_or_404(item_id)
        try:
            return store.acknowledge(item_id, body.source, body.where)
        except Refused as e:
            raise HTTPException(409, {"code": e.message.code, "params": e.message.params}) from None

    @api.delete("/items/{item_id}", status_code=204)
    def delete_item(item_id: str):
        item_or_404(item_id)
        try:
            store.delete_item(item_id)
        except InUse:
            raise HTTPException(409, "Item is running")
        return Response(status_code=204)

    @api.post("/items/check")
    def check_item(item: Item) -> ItemCheck:
        """Checks for unsaved editor values: nothing is stored."""
        return store.check_item(item)

    @api.post("/plans")
    def plan_unsaved(item: Item, dry_run: bool = False) -> Plan:
        if item.target_id not in store.targets:
            raise HTTPException(422, "Unknown target")
        return store.plan_for(item, dry_run, notes=True)

    @api.get("/items/{item_id}/plan")
    def plan(item_id: str, dry_run: bool = False) -> Plan:
        return store.plan_for(item_or_404(item_id), dry_run, notes=True)

    @api.post("/items/{item_id}/run")
    def run_now(item_id: str, dry_run: bool = False) -> Status:
        try:
            store.runner.request(item_id, "dry_run" if dry_run else "manual")
        except KeyError:
            raise HTTPException(404, "Item not found")
        except Conflict:
            raise HTTPException(409, "Item is already running or queued")
        return store.status()

    # --- runs ------------------------------------------------------------------------------
    @api.get("/runs")
    def runs(item_id: str | None = None, status: Result | None = None,
             limit: int = Query(12, ge=1, le=200), offset: int = Query(0, ge=0)) -> RunPage:
        rows, total, counts = store.history.query(item_id, status, limit, offset)
        newest = [good.id for i in store.items if (good := store.history.newest(i, good=True))]
        return RunPage(runs=rows, total=total, counts=counts, restorable=newest)

    @api.get("/runs/{run_id}")
    def run(run_id: str) -> RunWithLog:
        r = store.runner.current if store.runner.current and store.runner.current.id == run_id else store.history.get(run_id)
        if r is None:
            raise HTTPException(404, "Run not found")
        return RunWithLog(run=r, log=store.history.read_log(run_id)[-5000:])

    @api.post("/runs/{run_id}/cancel", status_code=202)
    def cancel(run_id: str) -> Status:
        try:
            store.runner.cancel(run_id)
        except Conflict:
            raise HTTPException(409, "Run is not running")
        return store.status()

    # --- targets ---------------------------------------------------------------------------
    @api.get("/targets")
    async def targets() -> list[TargetView]:
        return await store.target_views()

    @api.post("/targets", status_code=201)
    async def create_target(t: TargetIn) -> Target:
        try:
            return await store.save_target(t)
        except Refused as e:
            raise HTTPException(422, {"code": e.message.code, "params": e.message.params}) from None

    @api.put("/targets/{target_id}")
    async def update_target(target_id: str, t: TargetIn) -> Target:
        if target_id not in store.targets:
            raise HTTPException(404, "Target not found")
        try:
            return await store.save_target(t, target_id)
        except KeyError:
            raise HTTPException(404, "Target not found") from None
        except Refused as e:
            raise HTTPException(422, {"code": e.message.code, "params": e.message.params}) from None

    @api.delete("/targets/{target_id}", status_code=204)
    def delete_target(target_id: str):
        if target_id not in store.targets:
            raise HTTPException(404, "Target not found")
        try:
            store.delete_target(target_id)
        except InUse:
            raise HTTPException(409, "Target is used by an item")
        return Response(status_code=204)

    @api.post("/targets/test")
    async def test_target(t: TargetIn) -> TargetTest:
        try:
            return await store.test_target(t)
        except InUse:
            raise HTTPException(409, {"code": "target_busy", "params": {"target": t.name}}) from None

    # --- restore -----------------------------------------------------------------------------
    def target_or_404(target_id: str) -> Target:
        if t := store.targets.get(target_id):
            return t
        raise HTTPException(404, "Target not found")

    def start(target_id: str, dry_run_id: str | None = None, item_ids: list[str] | None = None) -> RestoreStarted:
        target_or_404(target_id)
        try:
            return RestoreStarted(run_id=store.start_restore(target_id, dry_run_id, item_ids))
        except Refused as e:
            raise HTTPException(409, {"code": e.message.code, "params": e.message.params}) from None

    @api.get("/targets/{target_id}/restore")
    def restore_items(target_id: str) -> list[RestoreItem]:
        return restorable(store, target_or_404(target_id))

    @api.post("/targets/{target_id}/restore/dry-run")
    def restore_dry_run(target_id: str) -> RestoreStarted:
        return start(target_id)

    @api.post("/targets/{target_id}/restore")
    def start_restore(target_id: str, body: RestoreStart) -> RestoreStarted:
        return start(target_id, body.dry_run_id, body.item_ids)

    @api.get("/browse")
    def browse(path: str | None = None) -> Listing:
        try:
            return store.browse(path)
        except BadPath:
            raise HTTPException(400, "Only the mapped source folders can be browsed")
        except KeyError:
            raise HTTPException(404, "Folder not found")

    @api.get("/devices")
    async def devices() -> list[Device]:
        return await store.devices()

    # --- settings, config, types, scripts ----------------------------------------------------
    @api.get("/settings")
    def settings() -> Settings:
        return store.settings

    @api.put("/settings")
    def save_settings(s: Settings) -> Settings:
        return store.save_settings(s)

    @api.get("/config")
    def config_status() -> ConfigStatus:
        return store.config_status()

    @api.post("/config/check")
    def config_check() -> ConfigStatus:
        return store.reload_config()

    @api.get("/types")
    def types() -> list[BackupType]:
        return store.backup_types()

    @api.post("/types/refresh")
    def refresh_types() -> list[BackupType]:
        return store.refresh_types()

    @api.get("/types/{type_id:path}/source")
    def type_source(type_id: str) -> TypeSource:
        try:
            return TypeSource(**store.type_source(type_id))
        except KeyError:
            raise HTTPException(404, "Type not found") from None
        except PlanError:
            raise HTTPException(409, "Type files cannot be read") from None

    @api.post("/types/{type_id:path}/approve")
    def approve_type(type_id: str, body: Approve) -> list[BackupType]:
        try:
            return store.approve_type(type_id, body.fingerprint)
        except KeyError:
            raise HTTPException(404, "Type not found") from None
        except (Conflict, PlanError):
            raise HTTPException(409, "The type changed since you looked at it") from None

    @api.delete("/types/{type_id:path}/approve")
    def revoke_type(type_id: str) -> list[BackupType]:
        try:
            return store.revoke_type(type_id)
        except KeyError:
            raise HTTPException(404, "Type not found") from None

    @api.get("/scripts")
    def scripts() -> list[str]:
        return store.scripts()


    return api


INGRESS_PROXY = "172.30.32.2"


def create_app(static_dir: Path | None = None, store: Store | None = None,
               extra_clients: tuple[str, ...] = ()) -> FastAPI:
    store = store or Store.from_env()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        await store.check_archive_tools()
        worker = asyncio.create_task(store.runner.worker())
        sched = asyncio.create_task(Scheduler(store).loop()) if store.scheduler_enabled else None
        yield
        worker.cancel()
        if sched:
            sched.cancel()

    # No /docs: Swagger UI loads from a CDN and the add-on makes no outside requests.
    # the add-on version comes from the image build (Dockerfile ARG BUILD_VERSION); outside the image it is unknown
    app = FastAPI(title="HomeBackup", version=os.environ.get("BUILD_VERSION") or "0.0.0-dev", openapi_url="/api/v1/openapi.json",
                  docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.store = store
    allowed = {INGRESS_PROXY, "127.0.0.1", "::1", *extra_clients}

    @app.middleware("http")
    async def ingress_only(request: Request, call_next):
        # No auth of our own: only HA's Ingress proxy (and localhost for dev) may talk to us.
        if request.client is None or request.client.host not in allowed:
            return PlainTextResponse("Forbidden", status_code=403)
        response = await call_next(request)
        if request.url.path in ("/", "/index.html"):
            response.headers["Cache-Control"] = "no-cache"  # assets are hashed; the page must pick up add-on updates
        return response

    @app.exception_handler(ConfigInvalid)
    async def config_invalid(_: Request, e: ConfigInvalid):
        return JSONResponse({"detail": {"code": "config_invalid", "error": str(e)}}, status_code=409)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, e: RequestValidationError):
        # FastAPI's own answer repeats the request, a typed password included
        return JSONResponse({"detail": [{k: err[k] for k in ("type", "loc", "msg")} for err in e.errors()]}, status_code=422)

    app.include_router(build_api(store))
    if static_dir:
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="ui")
    return app


def app_factory() -> FastAPI:
    """Entry point: `uvicorn homebackup.main:app_factory --factory`."""
    # uvicorn configures only its own loggers: without a handler ours would print warnings and errors only
    logger = logging.getLogger("homebackup")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
    # HA's s6 init may start us without the image's ENV, so fall back to where the Dockerfile puts the UI
    static = Path(os.environ.get("HOMEBACKUP_STATIC") or "/app/static")
    return create_app(static if static.is_dir() else None)
