import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
import sqlite3
from starlette.exceptions import HTTPException

from app.db import DEFAULT_DATABASE_PATH, database, initialize_database
from app.api import LocalRequestGuard, error_response, router, validation_response
from app.business_service import BusinessService
from app.repository import Repository, RepositoryError
from app.postgres_execution_owner import PostgresExecutionOwner, ExecutionOwnershipMiddleware, check_dispatch


@asynccontextmanager
async def lifespan(app: FastAPI):
    path = app.state.database_path or os.environ.get('DATABASE_URL') or DEFAULT_DATABASE_PATH
    from app.execution_lock import sqlite_execution_owner
    from app.postgres import is_postgres
    owner_context = PostgresExecutionOwner(path) if is_postgres(path) else sqlite_execution_owner(path)
    with owner_context as owner:
        with database(path) as connection:
            initialize_database(connection)
        app.state.active_database_path = path

        def bootstrap(connection=None):
            app.state.business_service = BusinessService(Repository(path))
            from app.agent_host import AgentHost
            app.state.agent_host = AgentHost(app.state.business_service, app.state.agent_client_factory)
            app.state.agent_host.recover(connection)

        if owner is not None:
            owner.claim(bootstrap)
        else:
            bootstrap()
        app.state.execution_owner = owner
        import asyncio
        watcher = asyncio.create_task(owner.watch(app.state.agent_host)) if owner is not None else None
        try:
            yield
        finally:
            await app.state.agent_host.drain_preparations()
            tasks = [runtime.task for runtime in app.state.agent_host.active.values() if runtime.task]
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            if watcher is not None:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)


def create_app(database_path=None, *, agent_client_factory=None):
    from app.auth import RemoteSettings, RemoteAccessGuard
    remote = RemoteSettings.from_environment()
    application = FastAPI(lifespan=lifespan)
    application.state.database_path = database_path
    application.state.agent_client_factory = agent_client_factory
    application.add_middleware(ExecutionOwnershipMiddleware, state=application.state)
    application.add_middleware(LocalRequestGuard, remote=remote is not None)
    if remote:
        from app.account_profile import router as profile_router
        from app.admin import router as admin_router
        from app.feedback import router as feedback_router
        from starlette.responses import Response
        application.state.remote_settings = remote
        application.include_router(profile_router)
        application.include_router(admin_router)
        application.include_router(feedback_router)

        @application.get('/api/admin/access', status_code=204)
        def admin_access():
            return Response(status_code=204, headers={'Cache-Control': 'no-store'})

        from starlette.middleware.cors import CORSMiddleware
        application.add_middleware(RemoteAccessGuard, settings=remote)
        application.add_middleware(CORSMiddleware, allow_origins=list(remote.origins),
                                   allow_methods=['GET','POST','PUT','PATCH','DELETE','OPTIONS'],
                                   allow_headers=['Authorization','Content-Type'], expose_headers=['Allow'])
    application.include_router(router)
    from app.web_router import router as web_router
    application.include_router(web_router)
    from app.voice_router import router as voice_router
    application.include_router(voice_router)
    from app.agent_host import create_agent_router
    # Resolve the lifespan-owned Host per request, not at module import.
    class HostProxy:
        def __getattr__(self, name):
            return getattr(application.state.agent_host, name)
    application.include_router(create_agent_router(HostProxy()))

    @application.exception_handler(RepositoryError)
    async def business_error(request: Request, error: RepositoryError):
        status = {"session_not_found": 404, "source_not_found": 404, "scope_violation": 403,
                  "stale_state": 409, "request_conflict": 409, "unsupported_format": 415,
                  "storage_failed": 503, "cancelled": 409, "agent_unavailable": 503,
                  "execution_unavailable": 503,
                  "run_busy": 409}.get(error.code, 422)
        return error_response(error.code, error.message, status, recoverable=error.recoverable)

    @application.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError):
        return validation_response(error)

    @application.exception_handler(sqlite3.Error)
    @application.exception_handler(OSError)
    async def storage_error(request: Request, error: Exception):
        return error_response("storage_failed", "本地保存或读取失败，当前操作未确认成功。", 503)

    @application.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException):
        return error_response("http_error", "接口不存在或不支持此请求方式。", error.status_code)

    @application.exception_handler(Exception)
    async def internal_error(request: Request, error: Exception):
        return error_response("internal_error", "服务处理失败，请保留输入后重试。", 500)

    def health():
        check_dispatch()
        return get_health()
    application.add_api_route("/api/health", health, methods=["GET"])
    return application


def get_health():
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()

    return {
        "status": "ok",
        "model_configured": bool(api_key),
    }


app = create_app()
