from datetime import datetime, timedelta, timezone
from typing import Union
from uuid import UUID
import secrets

from fastapi_sessions.frontends.implementations import SessionCookie, CookieParameters
from fastapi_sessions.frontends.session_frontend import ID, FrontendError
from fastapi_sessions.backends.implementations import InMemoryBackend
from fastapi_sessions.backends.session_backend import BackendError
from fastapi_sessions.session_verifier import SessionVerifier
from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

from instance.core.config import get_settings, setting_label
from instance.src.tools.logger import get_logger

logger = get_logger("session")
settings = get_settings().session


class SessionData(BaseModel):
    username: str
    role: str = "admin"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


if settings.secret:
    SECRET_KEY = settings.secret
else:
    SECRET_KEY = secrets.token_urlsafe(64)
    logger.info("%s vide : clé de session aléatoire générée pour ce démarrage.", setting_label("session.secret"))

SESSION_MAX_AGE_SECONDES = 60 * settings.minutes

#   Cookie value = signed UUID (key for the session data in the backend)
cookie_params = CookieParameters()
COOKIE_NAME = "oap_mandate_session"
cookie_params.max_age = SESSION_MAX_AGE_SECONDES
cookie_params.secure = settings.cookie_secure

cookie = SessionCookie(
    cookie_name=COOKIE_NAME,
    identifier="general_verifier",
    auto_error=False,
    secret_key=SECRET_KEY,
    cookie_params=cookie_params,
)

#   Stores the session data in the server's memory.
backend = InMemoryBackend[UUID, SessionData]()


#   Verifies that the session exists in the backend.
class BasicVerifier(SessionVerifier[UUID, SessionData]):
    def __init__(
        self,
        *,
        identifier: str,
        cookie_name: str,
        auto_error: bool,
        backend: InMemoryBackend[UUID, SessionData],
        auth_http_exception: HTTPException,
    ):
        self._identifier = identifier
        self._cookie_name = cookie_name
        self._auto_error = auto_error
        self._backend = backend
        self._auth_http_exception = auth_http_exception

    @property
    def identifier(self):
        return self._identifier

    @property
    def backend(self):
        return self._backend

    @property
    def auto_error(self):
        return self._auto_error

    @property
    def auth_http_exception(self):
        return self._auth_http_exception

    def verify_session(self, model: SessionData) -> bool:
        """The session is valid until session.minutes after login."""
        age = datetime.now(timezone.utc) - model.created_at
        return age < timedelta(seconds=SESSION_MAX_AGE_SECONDES)

    async def __call__(self, request: Request):
        try:
            session_id: Union[ID, FrontendError] = request.state.session_ids[self.identifier]
        except Exception:
            if self.auto_error:
                raise HTTPException(
                    status_code=500, detail="internal failure of session verification"
                )
            return BackendError(
                "failed to extract the {} session from state", self.identifier
            )

        if isinstance(session_id, FrontendError):
            if self.auto_error:
                raise self.auth_http_exception
            return

        session_data = await self.backend.read(session_id)
        if not session_data or not self.verify_session(session_data):
            if self.auto_error:
                raise self.auth_http_exception
            return

        return session_data


verifier = BasicVerifier(
    identifier="general_verifier",
    auto_error=False,
    backend=backend,
    cookie_name=COOKIE_NAME,
    auth_http_exception=HTTPException(status_code=403, detail="invalid session"),
)
