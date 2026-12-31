from typing import Optional
from uuid import UUID

from starlette.middleware.base import BaseHTTPMiddleware

from fastapi import Request

from instance.src.tools.session import cookie, backend, verifier


class CustomSessionMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        session_id: Optional[UUID] = cookie(request)
        request.state.session_data = None

        if session_id:
            session = await backend.read(session_id)
            if session and verifier.verify_session(session):
                # Injecte les données de session dans request.state
                request.state.session_data = session
            elif session:
                await backend.delete(session_id)
        response = await call_next(request)
        return response
