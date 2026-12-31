"""Client HTTP VCFA (API vRO /vco/api) avec authentification par refresh token.

- Échange du refresh token contre un bearer (POST {url}/oauth/tenant/{org}/token),
  mis en cache jusqu'à son expiration, renouvelé une fois en cas de 401.
- Toute erreur est convertie en VcfaError : étape, méthode, URL, code HTTP,
  extrait de réponse (secrets masqués) et piste de résolution.
- Les derniers appels sont conservés en mémoire pour la page de diagnostic.
"""
from __future__ import annotations

import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

import requests
import urllib3

from instance.core.config import VcfaSettings, get_settings, setting_label
from instance.src.tools.errors import MandateError, VcfaError, redact
from instance.src.tools.logger import get_logger

logger = get_logger("vcfa")

TOKEN_SAFETY_SECONDS = 60
DEFAULT_TOKEN_LIFETIME = 600
TRACE_SIZE = 100


def _vro_message(response: requests.Response) -> str | None:
    try:
        body = response.json()
    except ValueError:
        return None
    if isinstance(body, dict):
        for key in ("message", "error_description", "error", "details"):
            value = body.get(key)
            if isinstance(value, str) and value:
                return value
    return None


class VcfaClient:
    def __init__(self, settings: VcfaSettings):
        self.settings = settings
        self._session = requests.Session()
        self._session.verify = settings.verify_tls
        self._session.headers.update({"Accept": "application/json"})
        self._token: str | None = None
        self._token_expires_at = 0.0
        self._token_obtained_at: datetime | None = None
        self._lock = threading.Lock()
        self.trace: deque[dict[str, Any]] = deque(maxlen=TRACE_SIZE)
        if not settings.verify_tls:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    @property
    def timeout(self) -> tuple[int, int]:
        return (self.settings.connect_timeout, self.settings.read_timeout)

    def ensure_configured(self) -> None:
        missing = self.settings.missing()
        if missing:
            raise MandateError(
                "La connexion VCFA n'est pas configurée.",
                code="vcfa_not_configured",
                status_code=503,
                step="configuration",
                hint="Réglages vides : " + ", ".join(missing)
                + ". Sous Kubernetes : value vcfa.url, settings.vcfa.org et clé vcfa-refresh-token du Secret.",
                details={"missing": missing},
            )

    def _record(self, method: str, url: str, step: str, status: int | None, started: float, error: str | None = None) -> int:
        duration_ms = int((time.monotonic() - started) * 1000)
        self.trace.appendleft({
            "time": datetime.now(timezone.utc).isoformat(),
            "step": step,
            "method": method,
            "url": url,
            "status": status,
            "duration_ms": duration_ms,
            "error": redact(error, 500) if error else None,
        })
        log = logger.warning if error or (status and status >= 400) else logger.debug
        log("%s %s %s -> %s (%d ms)%s", step, method, url, status, duration_ms, f" : {redact(error, 300)}" if error else "")
        return duration_ms

    def _network_error(self, error: Exception, *, step: str, method: str, url: str, duration_ms: int) -> VcfaError:
        if isinstance(error, requests.exceptions.SSLError):
            return VcfaError(
                "Échec de la négociation TLS avec VCFA.", step=step, method=method, url=url, duration_ms=duration_ms,
                code="vcfa_tls", excerpt=str(error),
                hint="Certificat non reconnu : laisser vcfa.verify_tls à false ou ajouter l'autorité dans "
                "REQUESTS_CA_BUNDLE.",
            )
        if isinstance(error, requests.exceptions.ConnectTimeout):
            return VcfaError(
                "Délai de connexion à VCFA dépassé.", step=step, method=method, url=url, duration_ms=duration_ms,
                code="vcfa_timeout", excerpt=str(error),
                hint="Vérifier le réseau / proxy (HTTPS_PROXY, NO_PROXY) et vcfa.connect_timeout.",
            )
        if isinstance(error, requests.exceptions.ReadTimeout):
            return VcfaError(
                "VCFA n'a pas répondu dans le délai imparti.", step=step, method=method, url=url, duration_ms=duration_ms,
                code="vcfa_timeout", excerpt=str(error),
                hint="Augmenter vcfa.read_timeout ou vérifier la charge de l'instance.",
            )
        if isinstance(error, requests.exceptions.ConnectionError):
            return VcfaError(
                "Impossible de joindre VCFA.", step=step, method=method, url=url, duration_ms=duration_ms,
                code="vcfa_unreachable", excerpt=str(error),
                hint=f"Vérifier {setting_label('vcfa.url')}, la résolution DNS, le proxy et les règles réseau "
                "depuis le pod.",
            )
        return VcfaError(
            f"Erreur réseau inattendue : {type(error).__name__}.", step=step, method=method, url=url,
            duration_ms=duration_ms, code="vcfa_network", excerpt=str(error),
        )

    # ---------------------------------------------------------------- token

    def _fetch_token(self) -> None:
        self.ensure_configured()
        url = self.settings.token_url
        step = "authentification"
        started = time.monotonic()
        try:
            response = self._session.post(
                url,
                headers={"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
                data={"grant_type": "refresh_token", "refresh_token": self.settings.refresh_token},
                timeout=self.timeout,
                allow_redirects=os.environ.get("MANDATE_DEPLOYMENT_MODE", "real") != "mock",
            )
        except requests.RequestException as error:
            duration = self._record("POST", url, step, None, started, str(error))
            raise self._network_error(error, step=step, method="POST", url=url, duration_ms=duration) from error
        duration = self._record("POST", url, step, response.status_code, started)
        if os.environ.get("MANDATE_DEPLOYMENT_MODE", "real") == "mock" and 300 <= response.status_code < 400:
            raise VcfaError("Redirection VCFA refusée.", step=step, method="POST", url=url,
                            http_status=response.status_code, duration_ms=duration, code="vcfa_redirect")
        if response.status_code >= 400:
            hint = None
            if response.status_code in (400, 401):
                hint = ("Refresh token refusé (invalide, expiré ou d'une autre organisation) : régénérer le jeton "
                        f"et vérifier {setting_label('vcfa.org')}.")
            elif response.status_code == 404:
                hint = (f"Endpoint OAuth introuvable : vérifier {setting_label('vcfa.org')} et vcfa.token_path "
                        "(/oauth/tenant/{org}/token, ou /oauth/provider/token pour l'organisation provider).")
            raise VcfaError(
                f"Échec de l'échange du refresh token (HTTP {response.status_code}).",
                step=step, method="POST", url=url, http_status=response.status_code, excerpt=response.text,
                duration_ms=duration, hint=hint, code="vcfa_auth",
            )
        try:
            body = response.json()
        except ValueError as error:
            raise VcfaError(
                "La réponse d'authentification n'est pas du JSON.", step=step, method="POST", url=url,
                http_status=response.status_code, excerpt=response.text, duration_ms=duration, code="vcfa_auth",
                hint=f"L'URL pointe peut-être vers une page de login ou un proxy : vérifier {setting_label('vcfa.url')}.",
            ) from error
        token = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not token:
            raise VcfaError(
                "La réponse d'authentification ne contient pas access_token.", step=step, method="POST", url=url,
                http_status=response.status_code, excerpt=response.text, duration_ms=duration, code="vcfa_auth",
            )
        try:
            lifetime = int(body.get("expires_in") or DEFAULT_TOKEN_LIFETIME)
        except (TypeError, ValueError):
            lifetime = DEFAULT_TOKEN_LIFETIME
        self._token = token
        self._token_expires_at = time.monotonic() + max(lifetime - TOKEN_SAFETY_SECONDS, 30)
        self._token_obtained_at = datetime.now(timezone.utc)
        logger.info("Bearer VCFA obtenu (validité %s s).", lifetime)

    def bearer(self, force: bool = False) -> str:
        with self._lock:
            if force or not self._token or time.monotonic() >= self._token_expires_at:
                self._fetch_token()
            return self._token or ""

    def token_status(self) -> dict[str, Any]:
        remaining = int(self._token_expires_at - time.monotonic()) if self._token else None
        return {
            "cached": bool(self._token) and (remaining or 0) > 0,
            "obtained_at": self._token_obtained_at.isoformat() if self._token_obtained_at else None,
            "remaining_seconds": max(remaining, 0) if remaining is not None else None,
        }

    # ------------------------------------------------------------- requests

    def request(
        self,
        method: str,
        path: str,
        *,
        step: str,
        params: dict[str, Any] | list[tuple[str, Any]] | None = None,
        json: Any = None,
        allow_404: bool = False,
        with_headers: bool = False,
    ) -> Any:
        url = f"{self.settings.api_url}/{path.lstrip('/')}"
        for attempt in (1, 2):
            headers = {"Authorization": f"Bearer {self.bearer(force=attempt == 2)}"}
            if json is not None:
                headers["Content-Type"] = "application/json"
            started = time.monotonic()
            try:
                response = self._session.request(
                    method, url, params=params, json=json, headers=headers, timeout=self.timeout,
                    allow_redirects=os.environ.get("MANDATE_DEPLOYMENT_MODE", "real") != "mock",
                )
            except requests.RequestException as error:
                duration = self._record(method, url, step, None, started, str(error))
                raise self._network_error(error, step=step, method=method, url=url, duration_ms=duration) from error
            duration = self._record(method, response.url, step, response.status_code, started)
            if response.status_code == 401 and attempt == 1:
                logger.info("401 sur %s : renouvellement du bearer puis nouvel essai.", url)
                continue
            break
        if allow_404 and response.status_code == 404:
            return None
        if os.environ.get("MANDATE_DEPLOYMENT_MODE", "real") == "mock" and 300 <= response.status_code < 400:
            raise VcfaError("Redirection VCFA refusée.", step=step, method=method, url=response.url,
                            http_status=response.status_code, duration_ms=duration, code="vcfa_redirect")
        if response.status_code >= 400:
            detail = _vro_message(response)
            raise VcfaError(
                f"VCFA a répondu HTTP {response.status_code} ({step})" + (f" : {redact(detail, 300)}" if detail else "."),
                step=step, method=method, url=response.url, http_status=response.status_code,
                excerpt=response.text, duration_ms=duration,
            )
        if not response.content:
            return ({}, response.headers) if with_headers else {}
        try:
            data = response.json()
        except ValueError as error:
            raise VcfaError(
                f"Réponse non JSON reçue ({step}).", step=step, method=method, url=response.url,
                http_status=response.status_code, excerpt=response.text, duration_ms=duration, code="vcfa_invalid_json",
                hint="Vérifier vcfa.api_path : l'URL ne semble pas pointer vers l'API vRO.",
            ) from error
        return (data, response.headers) if with_headers else data

    def get(self, path: str, *, step: str, params: Any = None, allow_404: bool = False) -> Any:
        return self.request("GET", path, step=step, params=params, allow_404=allow_404)

    def post(self, path: str, body: Any, *, step: str, with_headers: bool = False) -> Any:
        return self.request("POST", path, step=step, json=body, with_headers=with_headers)

    def delete(self, path: str, *, step: str) -> Any:
        return self.request("DELETE", path, step=step)

    # ------------------------------------------------------------- tests

    def test_connection(self) -> dict[str, Any]:
        steps: list[dict[str, Any]] = []
        result: dict[str, Any] = {"ok": False, "steps": steps}
        missing = self.settings.missing()
        steps.append({"name": "configuration", "ok": not missing, "message": "Réglages présents" if not missing
                      else "Réglages vides : " + ", ".join(missing)})
        if missing:
            return result
        for name, action in (
            ("authentification", lambda: self.bearer(force=True) and {"token_url": self.settings.token_url}),
            ("api /about", lambda: self.get("/about", step="test /about")),
        ):
            started = time.monotonic()
            try:
                data = action()
            except MandateError as error:
                steps.append({"name": name, "ok": False, "message": error.message, "error": error.to_dict(),
                              "duration_ms": int((time.monotonic() - started) * 1000)})
                return result
            steps.append({"name": name, "ok": True, "duration_ms": int((time.monotonic() - started) * 1000),
                          "data": data if isinstance(data, dict) else None})
        result["ok"] = True
        about = steps[-1].get("data") or {}
        result["about"] = {key: about.get(key) for key in ("version", "build-number", "build-date", "api-version") if key in about}
        return result


_client: VcfaClient | None = None
_client_lock = threading.Lock()


def get_client() -> VcfaClient:
    global _client
    with _client_lock:
        if _client is None:
            _client = VcfaClient(get_settings().vcfa)
        return _client
