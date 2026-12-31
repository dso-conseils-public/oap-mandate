"""Stockage de la configuration (lignes d'exécution) et de l'historique.

Deux modes, sans base de données :
- mémoire (défaut) : la configuration est amorcée au démarrage depuis le fichier
  monté par la ConfigMap (réglage storage.config_file) ; les modifications vivent en
  mémoire jusqu'à l'export YAML ; l'historique est perdu au redémarrage.
- volume (réglage storage.data_dir) : configuration et historique sont écrits dans le
  volume persistant ; la ConfigMap ne sert qu'à l'amorçage d'un volume vide.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import unicodedata
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import Any, Iterable

import yaml
from pydantic import ValidationError

from instance.core.config import Settings, get_settings
from instance.src.store.models import ExecutionLine, ExecutionRecord, MandateConfiguration, utc_now
from instance.src.tools.errors import MandateError, NotFoundError
from instance.src.tools.logger import get_logger

logger = get_logger("store")

CONFIG_FILE_NAME = "mandate.yaml"
HISTORY_FILE_NAME = "executions.json"


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(content)
        os.replace(temp, path)
    except Exception:
        Path(temp).unlink(missing_ok=True)
        raise


def slugify(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug[:48] or "ligne"


class _BlockDumper(yaml.SafeDumper):
    pass


def _represent_str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_BlockDumper.add_representer(str, _represent_str)


def dump_yaml(data: Any) -> str:
    return yaml.dump(data, Dumper=_BlockDumper, allow_unicode=True, sort_keys=False, width=120)


def _prune(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _prune(item) for key, item in value.items() if item not in ([], {}, None, "")}
    if isinstance(value, list):
        return [_prune(item) for item in value]
    return value


def parse_configuration(text: str, origin: str) -> MandateConfiguration:
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as error:
        raise MandateError(f"YAML invalide ({origin}) : {error}", code="config_yaml", status_code=422,
                           hint="Vérifier l'indentation ; repartir d'un export de la page Administration.") from error
    if isinstance(data, dict) and data.get("kind") == "ConfigMap":
        key = get_settings().storage.configmap_key
        embedded = (data.get("data") or {}).get(key)
        if not embedded:
            raise MandateError(f"ConfigMap sans clé {key} ({origin}).", code="config_yaml",
                               status_code=422)
        return parse_configuration(embedded, origin)
    if not isinstance(data, dict):
        raise MandateError(f"Le document doit être un objet YAML ({origin}).", code="config_yaml", status_code=422)
    try:
        return MandateConfiguration.model_validate(data)
    except ValidationError as error:
        problems = [f"{'.'.join(str(p) for p in item['loc'])} : {item['msg']}" for item in error.errors()[:20]]
        raise MandateError(f"Configuration invalide ({origin}).", code="config_invalid", status_code=422,
                           details={"errors": problems},
                           hint="Comparer avec un export récent (apiVersion oap-mandate/v1).") from error


class Store:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = threading.RLock()
        self.lines: dict[str, ExecutionLine] = {}
        self.executions: OrderedDict[str, ExecutionRecord] = OrderedDict()
        self.loaded_from: str = "vide"
        self.dirty = False
        self.warnings: list[str] = []

    # ------------------------------------------------------------ chemins

    @property
    def data_dir(self) -> Path | None:
        return self.settings.storage.data_dir

    @property
    def persistent(self) -> bool:
        return self.data_dir is not None

    def _config_path(self) -> Path | None:
        return self.data_dir / CONFIG_FILE_NAME if self.data_dir else None

    def _history_path(self) -> Path | None:
        return self.data_dir / HISTORY_FILE_NAME if self.data_dir else None

    # ------------------------------------------------------------ chargement

    def load(self) -> None:
        with self._lock:
            volume_config = self._config_path()
            seed = self.settings.storage.config_file
            if volume_config and volume_config.is_file():
                self._load_file(volume_config, "volume")
                if seed and seed.is_file():
                    logger.info("Configuration lue depuis le volume ; le fichier %s (ConfigMap) est ignoré.", seed)
            elif seed and seed.is_file():
                self._load_file(seed, "configmap")
                if volume_config:
                    self._write_config()
            else:
                if seed:
                    self.warnings.append(f"Fichier de configuration absent : {seed} (démarrage sans ligne).")
                logger.info("Aucune configuration initiale : démarrage sans ligne d'exécution.")
            self._load_history()
            self.dirty = False

    def _load_file(self, path: Path, origin: str) -> None:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as error:
            self.warnings.append(f"Lecture impossible de {path} : {error}")
            logger.error("Lecture impossible de %s : %s", path, error)
            return
        if not text.strip():
            logger.info("%s est vide : démarrage sans ligne.", path)
            return
        try:
            configuration = parse_configuration(text, str(path))
        except MandateError as error:
            self.warnings.append(f"{error.message} {error.details.get('errors', '')}")
            logger.error("%s %s", error.message, error.details)
            return
        self.lines = {line.id: line for line in configuration.lines}
        self.loaded_from = f"{origin} ({path})"
        logger.info("%d ligne(s) chargée(s) depuis %s.", len(self.lines), path)

    def _load_history(self) -> None:
        path = self._history_path()
        if not path or not path.is_file():
            return
        try:
            items = json.loads(path.read_text(encoding="utf-8"))
            for item in items:
                record = ExecutionRecord.model_validate(item)
                self.executions[record.id] = record
            logger.info("%d exécution(s) chargée(s) depuis %s.", len(self.executions), path)
        except (OSError, ValueError, ValidationError) as error:
            self.warnings.append(f"Historique illisible ({path}) : {error}")
            logger.error("Historique illisible (%s) : %s", path, error)

    # ------------------------------------------------------------ écriture

    def _write_config(self) -> None:
        path = self._config_path()
        if path:
            _atomic_write(path, self.export_yaml())
            self.dirty = False

    def _write_history(self) -> None:
        path = self._history_path()
        if path:
            payload = [record.model_dump(mode="json") for record in self.executions.values()]
            _atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=1))

    def _after_config_change(self) -> None:
        self.dirty = True
        if self.persistent:
            try:
                self._write_config()
            except OSError as error:
                raise MandateError(f"Écriture impossible dans le volume : {error}", code="storage_write",
                                   status_code=500, hint="Vérifier le montage du PVC et les droits (fsGroup).") from error

    # ------------------------------------------------------------ lignes

    def list_lines(self, kind: str | None = None, enabled_only: bool = False) -> list[ExecutionLine]:
        with self._lock:
            lines = [line for line in self.lines.values()
                     if (not kind or line.kind == kind) and (line.enabled or not enabled_only)]
        return sorted(lines, key=lambda line: line.name.lower())

    def get_line(self, line_id: str) -> ExecutionLine:
        line = self.lines.get(line_id)
        if not line:
            raise NotFoundError(f"Ligne d'exécution inconnue : {line_id}.")
        return line

    def new_line_id(self, kind: str, name: str) -> str:
        base = f"{'wf' if kind == 'workflow' else 'act'}-{slugify(name)}"
        candidate = base
        while candidate in self.lines:
            candidate = f"{base}-{uuid.uuid4().hex[:4]}"
        return candidate

    def save_line(self, line: ExecutionLine, *, creating: bool) -> ExecutionLine:
        with self._lock:
            if creating:
                if not line.id or line.id in self.lines:
                    line.id = self.new_line_id(line.kind, line.name)
                line.created_at = utc_now()
            else:
                previous = self.get_line(line.id)
                line.created_at = previous.created_at
            line.updated_at = utc_now()
            self.lines[line.id] = line
            self._after_config_change()
            return line

    def delete_line(self, line_id: str) -> None:
        with self._lock:
            self.get_line(line_id)
            del self.lines[line_id]
            self._after_config_change()

    # ------------------------------------------------------------ export / import

    def configuration(self) -> MandateConfiguration:
        return MandateConfiguration(
            metadata={"exportedAt": utc_now().isoformat(), "application": self.settings.project_name,
                      "version": self.settings.version},
            lines=self.list_lines(),
        )

    def export_yaml(self) -> str:
        return dump_yaml(_prune(self.configuration().model_dump(mode="json")))

    def export_configmap(self, namespace: str | None = None) -> str:
        metadata: dict[str, Any] = {"name": self.settings.storage.configmap_name,
                                    "labels": {"app.kubernetes.io/name": "oap-mandate"}}
        if namespace:
            metadata["namespace"] = namespace
        manifest = {"apiVersion": "v1", "kind": "ConfigMap", "metadata": metadata,
                    "data": {self.settings.storage.configmap_key: self.export_yaml()}}
        return dump_yaml(manifest)

    def mark_exported(self) -> None:
        self.dirty = False

    def import_configuration(self, text: str, mode: str) -> dict[str, int]:
        configuration = parse_configuration(text, "import")
        with self._lock:
            if mode == "replace":
                removed = len(self.lines)
                self.lines = {}
            else:
                removed = 0
            added = updated = 0
            for line in configuration.lines:
                if line.id in self.lines:
                    updated += 1
                else:
                    added += 1
                line.updated_at = utc_now()
                self.lines[line.id] = line
            self.loaded_from = f"import ({mode})"
            self._after_config_change()
        return {"added": added, "updated": updated, "removed": removed, "total": len(self.lines)}

    # ------------------------------------------------------------ historique

    def add_execution(self, record: ExecutionRecord) -> None:
        with self._lock:
            self.executions[record.id] = record
            self.executions.move_to_end(record.id, last=False)
            while len(self.executions) > self.settings.executions.history_max:
                self.executions.popitem(last=True)
            self._persist_history()

    def update_execution(self, record: ExecutionRecord) -> None:
        with self._lock:
            if record.id in self.executions:
                self.executions[record.id] = record
                self._persist_history()

    def _persist_history(self) -> None:
        if not self.persistent:
            return
        try:
            self._write_history()
        except OSError as error:
            logger.error("Écriture de l'historique impossible : %s", error)

    def get_execution(self, execution_id: str) -> ExecutionRecord:
        record = self.executions.get(execution_id)
        if not record:
            raise NotFoundError(f"Exécution inconnue : {execution_id}.",
                                hint="Sans volume persistant, l'historique est perdu au redémarrage du pod.")
        return record

    def list_executions(self, ids: Iterable[str] | None = None, line_id: str | None = None,
                        limit: int = 100) -> list[ExecutionRecord]:
        with self._lock:
            records = list(self.executions.values())
        if ids is not None:
            wanted = set(ids)
            records = [record for record in records if record.id in wanted]
        if line_id:
            records = [record for record in records if record.line_id == line_id]
        return records[:limit]

    def status(self) -> dict[str, Any]:
        return {
            "mode": self.settings.storage_mode,
            "data_dir": str(self.data_dir) if self.data_dir else None,
            "config_file": str(self.settings.storage.config_file) if self.settings.storage.config_file else None,
            "loaded_from": self.loaded_from,
            "lines": len(self.lines),
            "executions": len(self.executions),
            "history_max": self.settings.executions.history_max,
            "unsaved_changes": self.dirty and not self.persistent,
            "warnings": self.warnings,
        }


_store: Store | None = None


def get_store() -> Store:
    global _store
    if _store is None:
        _store = Store(get_settings())
        _store.load()
    return _store
