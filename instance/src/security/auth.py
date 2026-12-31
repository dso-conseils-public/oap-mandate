"""Authentification de l'unique compte administrateur.

Le compte provient du Secret Kubernetes (ou des variables d'environnement en
local), via les réglages admin.* de config/settings.yaml. Sans compte
configuré, l'application fonctionne en mode anonyme seul.
"""
from __future__ import annotations

import secrets

import bcrypt
from fastapi import Request

from instance.core.config import get_settings, setting_label
from instance.src.tools.errors import MandateError
from instance.src.tools.logger import get_logger
from instance.src.tools.session import SessionData

logger = get_logger("security")

ROLE_ADMIN = "admin"
ROLE_ANONYMOUS = "anonymous"


def admin_enabled() -> bool:
    return get_settings().admin.enabled


def check_admin_credentials(username: str, password: str) -> bool:
    admin = get_settings().admin
    if not admin.enabled:
        return False
    username_ok = secrets.compare_digest(username.encode(), admin.username.encode())
    if admin.password_hash:
        try:
            password_ok = bcrypt.checkpw(password.encode(), admin.password_hash.encode())
        except ValueError:
            logger.error("%s n'est pas un hash bcrypt valide (attendu : $2b$...).", setting_label("admin.password_hash"))
            password_ok = False
    else:
        password_ok = secrets.compare_digest(password.encode(), admin.password.encode())
    return username_ok and password_ok


def current_session(request: Request) -> SessionData | None:
    return getattr(request.state, "session_data", None)


def get_role(request: Request) -> str:
    session = current_session(request)
    return ROLE_ADMIN if session and session.role == ROLE_ADMIN and admin_enabled() else ROLE_ANONYMOUS


def is_admin(request: Request) -> bool:
    return get_role(request) == ROLE_ADMIN


def require_admin(request: Request) -> SessionData:
    if not admin_enabled():
        raise MandateError(
            "L'administration est désactivée : aucun compte administrateur n'est configuré.",
            code="admin_disabled",
            status_code=403,
            hint="Créer le Secret avec admin-username et admin-password (ou admin-password-hash), "
            f"ou renseigner {setting_label('admin.username')} et {setting_label('admin.password')} en local.",
        )
    session = current_session(request)
    if not session or session.role != ROLE_ADMIN:
        raise MandateError(
            "Authentification administrateur requise.",
            code="admin_required",
            status_code=401,
            hint="Se connecter via l'icône utilisateur en haut à droite.",
        )
    return session


def actor(request: Request) -> str:
    session = current_session(request)
    who = session.username if session and session.role == ROLE_ADMIN else "anonyme"
    client = request.client.host if request.client else ""
    return f"{who}@{client}" if client else who
