"""Réglages d'OAP-MANDATE, lus dans config/settings.yaml.

Chargement identique en local et sous Kubernetes :
1. config/settings.yaml : valeurs par défaut livrées avec l'application ;
2. config/settings.override.yaml s'il existe, fusionné par-dessus (écrit à la main en local, généré par
   le chart Helm depuis le bloc « settings » des values) ;
3. ${NOM} est remplacé par la variable d'environnement NOM (secrets et valeurs propres à l'environnement).

Les modèles pydantic décrivent et valident la structure : aucune valeur par défaut n'est définie ici.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULTS_FILE = PROJECT_ROOT / "config" / "settings.yaml"
OVERRIDE_FILE = PROJECT_ROOT / "config" / "settings.override.yaml"
PROJECT_NAME = "OAP-MANDATE"
VERSION = "1.0.0"

ENV_REFERENCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
# Clé de réglage -> variable(s) d'environnement référencée(s) dans les fichiers, pour les messages d'aide.
ENV_SOURCES: dict[str, str] = {}
LOADED_FILES: list[Path] = []


class SettingsError(RuntimeError):
    """Réglages illisibles ou invalides : l'application ne démarre pas."""


def setting_label(key: str) -> str:
    variable = ENV_SOURCES.get(key)
    return f"{key} ({variable})" if variable else key


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class VcfaSettings(_Section):
    url: str
    org: str
    refresh_token: str = Field(repr=False)
    verify_tls: bool
    api_path: str
    token_path: str
    connect_timeout: int = Field(gt=0)
    read_timeout: int = Field(gt=0)
    properties_key: str

    @property
    def base_url(self) -> str:
        url = self.url.rstrip("/")
        if url and not url.startswith(("http://", "https://")):
            url = f"https://{url}"
        return url

    @property
    def api_url(self) -> str:
        return f"{self.base_url}/{self.api_path.strip('/')}"

    @property
    def token_url(self) -> str:
        path = self.token_path.replace("{org}", self.org)
        return f"{self.base_url}/{path.lstrip('/')}"

    def missing(self) -> list[str]:
        return [setting_label(f"vcfa.{name}") for name in ("url", "org", "refresh_token") if not getattr(self, name)]

    @property
    def configured(self) -> bool:
        return not self.missing()


class AdminSettings(_Section):
    username: str
    password_hash: str = Field(repr=False)
    password: str = Field(repr=False)

    @property
    def enabled(self) -> bool:
        return bool(self.username and (self.password or self.password_hash))


class SessionSettings(_Section):
    minutes: int = Field(gt=0)
    secret: str = Field(repr=False)
    cookie_secure: bool


class StorageSettings(_Section):
    data_dir: Path | None
    config_file: Path | None
    configmap_name: str
    configmap_key: str

    @field_validator("data_dir", "config_file", mode="before")
    @classmethod
    def _project_path(cls, value: Any) -> Any:
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        path = Path(str(value).strip())
        return path if path.is_absolute() else PROJECT_ROOT / path


class ExecutionSettings(_Section):
    history_max: int = Field(gt=0)
    poll_min_seconds: int = Field(gt=0)


class ServerSettings(_Section):
    host: str
    port: int = Field(gt=0, lt=65536)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
    forwarded_allow_ips: str

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper(cls, value: Any) -> Any:
        return value.strip().upper() if isinstance(value, str) else value


class Settings(_Section):
    vcfa: VcfaSettings
    admin: AdminSettings
    session: SessionSettings
    storage: StorageSettings
    executions: ExecutionSettings
    server: ServerSettings

    @property
    def project_name(self) -> str:
        return PROJECT_NAME

    @property
    def version(self) -> str:
        return VERSION

    @property
    def storage_mode(self) -> str:
        return "volume" if self.storage.data_dir else "memory"


def validate_deployment_mode(settings: Settings) -> None:
    mode = os.environ.get("MANDATE_DEPLOYMENT_MODE", "real")
    if mode not in ("real", "mock"):
        raise SettingsError("MANDATE_DEPLOYMENT_MODE doit valoir real ou mock.")
    if mode != "mock":
        return
    target = os.environ.get("MANDATE_LOCKED_MOCK_URL", "").rstrip("/")
    try:
        parsed = urlsplit(target)
        origin = (parsed.scheme, parsed.hostname, parsed.port or 80)
        configured = urlsplit(settings.vcfa.base_url)
        actual = (configured.scheme, configured.hostname, configured.port or 80)
    except ValueError as error:
        raise SettingsError(f"Adresse du mock invalide : {error}") from error
    if (parsed.scheme != "http" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.path or parsed.query or parsed.fragment):
        raise SettingsError("MANDATE_LOCKED_MOCK_URL doit être une origine HTTP sans identifiants ni chemin.")
    if (actual != origin or configured.username is not None or configured.password is not None
            or configured.path or configured.query or configured.fragment):
        raise SettingsError("En mode mock, vcfa.url doit désigner uniquement MANDATE_LOCKED_MOCK_URL.")


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise SettingsError(f"Fichier de réglages illisible : {path} ({error}).") from error
    except yaml.YAMLError as error:
        raise SettingsError(f"YAML invalide dans {path} : {error}") from error
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise SettingsError(f"{path} doit contenir un objet YAML (clé: valeur).")
    return data


def _merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    for key, value in extra.items():
        current = base.get(key)
        base[key] = _merge(current, value) if isinstance(current, dict) and isinstance(value, dict) else value
    return base


def _expand(value: Any, key: str = "") -> Any:
    if isinstance(value, dict):
        return {name: _expand(item, f"{key}.{name}" if key else str(name)) for name, item in value.items()}
    if value is None:
        return ""
    if isinstance(value, str):
        names = ENV_REFERENCE.findall(value)
        if names:
            ENV_SOURCES[key] = ", ".join(names)
        return ENV_REFERENCE.sub(lambda match: os.environ.get(match.group(1), "").strip(), value)
    return value


def _describe(error: ValidationError) -> str:
    problems = []
    for item in error.errors():
        key = ".".join(str(part) for part in item["loc"])
        if item["type"] == "extra_forbidden":
            message = "clé inconnue (faute de frappe ? clés autorisées : config/settings.yaml)"
        elif item["type"] == "missing":
            message = "clé absente"
        else:
            message = item["msg"]
        problems.append(f"  - {setting_label(key)} : {message}")
    return "\n".join(problems)


@lru_cache
def get_settings() -> Settings:
    ENV_SOURCES.clear()
    LOADED_FILES.clear()
    data = _read_yaml(DEFAULTS_FILE)
    LOADED_FILES.append(DEFAULTS_FILE)
    if OVERRIDE_FILE.is_file():
        _merge(data, _read_yaml(OVERRIDE_FILE))
        LOADED_FILES.append(OVERRIDE_FILE)
    try:
        settings = Settings.model_validate(_expand(data))
        validate_deployment_mode(settings)
        return settings
    except ValidationError as error:
        files = " + ".join(str(path) for path in LOADED_FILES)
        raise SettingsError(f"Réglages invalides ({files}) :\n{_describe(error)}") from None
