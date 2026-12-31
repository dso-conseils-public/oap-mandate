"""Erreurs applicatives porteuses d'un diagnostic exploitable à distance.

Chaque erreur est renvoyée au navigateur sous la forme
``{"error": {"code", "message", "step", "hint", "details"}}`` et journalisée
côté serveur. Les secrets (jetons, mots de passe) sont masqués avant toute
sortie.
"""
from __future__ import annotations

import re
from typing import Any

from instance.core.config import setting_label

_SECRET_PATTERNS = [
    (re.compile(r'("(?:access_token|refresh_token|id_token|token|password|refreshToken)"\s*:\s*")[^"]*(")', re.I), r"\1[REDACTED]\2"),
    (re.compile(r'("(?:secure-string|encrypted-string)"\s*:\s*\{\s*"value"\s*:\s*")[^"]*(")', re.I), r"\1[REDACTED]\2"),
    (re.compile(r"((?:refresh_token|access_token|password)=)[^&\s]+", re.I), r"\1[REDACTED]"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.I), r"\1[REDACTED]"),
    (re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"), "[REDACTED]"),
]


def redact(text: str | None, limit: int = 2000) -> str:
    if not text:
        return ""
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text if len(text) <= limit else f"{text[:limit]}… ({len(text)} caractères)"


class MandateError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: str = "error",
        status_code: int = 400,
        step: str | None = None,
        hint: str | None = None,
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.step = step
        self.hint = hint
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "step": self.step,
            "hint": self.hint,
            "details": self.details,
        }


class NotFoundError(MandateError):
    def __init__(self, message: str, **kwargs: Any):
        super().__init__(message, code="not_found", status_code=404, **kwargs)


class ValidationFailed(MandateError):
    def __init__(self, message: str, *, fields: dict[str, str] | None = None, **kwargs: Any):
        details = kwargs.pop("details", {}) or {}
        if fields:
            details["fields"] = fields
        super().__init__(message, code="validation", status_code=422, details=details, **kwargs)


class VcfaError(MandateError):
    """Échec d'un appel vers VCFA : étape, requête, code HTTP et extrait de réponse."""

    def __init__(
        self,
        message: str,
        *,
        step: str,
        method: str | None = None,
        url: str | None = None,
        http_status: int | None = None,
        excerpt: str | None = None,
        duration_ms: int | None = None,
        hint: str | None = None,
        code: str = "vcfa_error",
    ):
        details: dict[str, Any] = {
            "method": method,
            "url": url,
            "http_status": http_status,
            "duration_ms": duration_ms,
            "response_excerpt": redact(excerpt),
        }
        super().__init__(
            message,
            code=code,
            status_code=502,
            step=step,
            hint=hint or hint_for_status(http_status),
            details={key: value for key, value in details.items() if value not in (None, "")},
        )


def hint_for_status(status: int | None) -> str | None:
    return {
        400: "Requête refusée par VCFA : comparer le corps envoyé (paramètres, types) avec le swagger /vco/api/docs.",
        401: f"Jeton refusé : vérifier {setting_label('vcfa.refresh_token')}, {setting_label('vcfa.org')} "
             "et l'expiration du refresh token.",
        403: "Le compte associé au refresh token n'a pas le droit d'effectuer cette opération dans vRO.",
        404: "Objet introuvable : vérifier l'identifiant, ou le chemin d'API (vcfa.api_path, par défaut /vco/api).",
        405: "Méthode non supportée par cette version de VCFA : comparer avec le swagger de l'instance.",
        409: "Conflit côté VCFA (exécution déjà terminée ou annulée ?).",
        500: "Erreur interne VCFA : consulter les journaux vRO (Control Center) à l'heure indiquée.",
        502: "Passerelle VCFA indisponible : réessayer, puis vérifier l'état de l'instance.",
        503: "VCFA indisponible ou en maintenance.",
    }.get(status or 0)
