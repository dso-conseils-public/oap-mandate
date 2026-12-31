import time
from collections import defaultdict, deque
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel

from instance.core.config import get_settings
from instance.src.security.auth import ROLE_ADMIN, admin_enabled, check_admin_credentials, get_role
from instance.src.tools.errors import MandateError
from instance.src.tools.logger import get_logger
from instance.src.tools.session import SessionData, backend, cookie

logger = get_logger("session")
router = APIRouter(prefix="/api/session", tags=["session"])

MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 300
_failures: dict[str, deque[float]] = defaultdict(deque)


class LoginRequest(BaseModel):
    username: str
    password: str


def _client(request: Request) -> str:
    return request.client.host if request.client else "inconnu"


def _recent_failures(client: str) -> deque[float]:
    attempts = _failures[client]
    while attempts and time.monotonic() - attempts[0] > FAILURE_WINDOW_SECONDS:
        attempts.popleft()
    return attempts


@router.get("")
def session_info(request: Request):
    settings = get_settings()
    session = getattr(request.state, "session_data", None)
    role = get_role(request)
    return {
        "role": role,
        "username": session.username if role == ROLE_ADMIN and session else None,
        "admin_enabled": admin_enabled(),
        "application": {"name": settings.project_name, "version": settings.version},
        "vcfa_configured": settings.vcfa.configured,
        "storage": settings.storage_mode,
    }


@router.post("/login")
async def login(payload: LoginRequest, request: Request, response: Response):
    if not admin_enabled():
        raise MandateError("Aucun compte administrateur n'est configuré sur cette instance.", code="admin_disabled",
                           status_code=403,
                           hint="Créer le Secret Kubernetes (admin-username / admin-password ou admin-password-hash).")
    client = _client(request)
    attempts = _recent_failures(client)
    if len(attempts) >= MAX_FAILURES:
        raise MandateError("Trop de tentatives échouées : réessayer dans quelques minutes.", code="too_many_attempts",
                           status_code=429)
    if not check_admin_credentials(payload.username, payload.password):
        attempts.append(time.monotonic())
        logger.warning("Échec de connexion administrateur depuis %s (utilisateur %r).", client, payload.username)
        raise MandateError("Identifiant ou mot de passe incorrect.", code="bad_credentials", status_code=401)
    attempts.clear()
    session_id = uuid4()
    await backend.create(session_id, SessionData(username=payload.username, role=ROLE_ADMIN))
    cookie.attach_to_response(response, session_id)
    logger.info("Connexion administrateur de %s depuis %s.", payload.username, client)
    return {"role": ROLE_ADMIN, "username": payload.username}


@router.post("/logout")
async def logout(response: Response, session_id: UUID | None = Depends(cookie)):
    if isinstance(session_id, UUID):
        try:
            await backend.delete(session_id)
        except Exception:
            pass
    cookie.delete_from_response(response)
    return {"role": "anonymous"}
