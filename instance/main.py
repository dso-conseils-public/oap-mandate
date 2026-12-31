"""Point d'entrée FastAPI d'OAP-MANDATE."""
import traceback

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from instance.core.config import LOADED_FILES, get_settings
from instance.src.routers.admin import router as admin_router
from instance.src.routers.executions import router as executions_router
from instance.src.routers.root import root
from instance.src.routers.session import router as session_router
from instance.src.store.store import get_store
from instance.src.tools.errors import MandateError
from instance.src.tools.logger import get_logger
from instance.src.tools.middleware import CustomSessionMiddleware

logger = get_logger("api")

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}


def _error(status: int, code: str, message: str, **extra) -> JSONResponse:
    body = {"code": code, "message": message, "step": None, "hint": None, "details": {}}
    body.update(extra)
    return JSONResponse({"error": body}, status_code=status)


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(MandateError)
    async def mandate_error(request: Request, error: MandateError):
        level = logger.error if error.status_code >= 500 else logger.info
        level("%s %s -> %s %s : %s", request.method, request.url.path, error.status_code, error.code, error.message)
        return JSONResponse({"error": error.to_dict()}, status_code=error.status_code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        fields = {".".join(str(part) for part in item["loc"]): item["msg"] for item in error.errors()}
        return _error(422, "validation", "Requête invalide.", details={"fields": fields})

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, error: StarletteHTTPException):
        return _error(error.status_code, "http", str(error.detail))

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, error: Exception):
        logger.error("Erreur inattendue sur %s %s : %s\n%s", request.method, request.url.path, error,
                     traceback.format_exc())
        return _error(500, "internal", f"Erreur interne : {type(error).__name__}.",
                      hint="Consulter les journaux du pod (kubectl logs) à l'heure indiquée.")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.project_name, version=settings.version, docs_url=None, redoc_url=None)

    app.add_middleware(CustomSessionMiddleware)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    register_error_handlers(app)

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"status": "ok", "version": settings.version}

    app.include_router(session_router)
    app.include_router(executions_router)
    app.include_router(admin_router)
    app.include_router(root)

    @app.on_event("startup")
    def startup() -> None:
        store = get_store()
        vcfa = settings.vcfa
        logger.info("%s %s démarré : réglages %s, stockage %s, %d ligne(s), administration %s, VCFA %s.",
                    settings.project_name, settings.version, " + ".join(path.name for path in LOADED_FILES),
                    settings.storage_mode, len(store.lines),
                    "activée" if settings.admin.enabled else "désactivée (aucun compte)",
                    vcfa.base_url if vcfa.configured else "non configuré (" + ", ".join(vcfa.missing()) + ")")
        for warning in store.warnings:
            logger.warning(warning)

    return app


app = create_app()
