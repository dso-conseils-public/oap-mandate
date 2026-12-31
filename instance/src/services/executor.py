"""Exécution des lignes (workflow ou action vRO) et suivi des exécutions."""
from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Any

from instance.core.config import get_settings
from instance.src.store.models import FINAL_STATES, ExecutionLine, ExecutionRecord, utc_now
from instance.src.store.store import get_store
from instance.src.tools.errors import MandateError, ValidationFailed, redact
from instance.src.tools.logger import get_logger
from instance.src.vcfa.client import VcfaClient, get_client
from instance.src.vcfa.types import parse_type
from instance.src.vcfa.values import action_error, decode_parameters, decode_value, is_empty, mask_inputs, to_parameter

logger = get_logger("executor")

LOGS_MAX = 1000
_record_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(record_id: str) -> threading.Lock:
    with _locks_guard:
        return _record_locks.setdefault(record_id, threading.Lock())


def build_parameters(line: ExecutionLine, raw_inputs: dict[str, Any]) -> tuple[list[dict], dict[str, Any]]:
    """Valide les saisies et les convertit en WsParameter. Retourne (paramètres, saisies effectives)."""
    errors: dict[str, str] = {}
    parameters: list[dict] = []
    effective: dict[str, Any] = {}
    for field in line.inputs:
        value = raw_inputs.get(field.name)
        if is_empty(value) and not is_empty(field.default):
            value = field.default
        if is_empty(value):
            if field.required:
                errors[field.name] = "obligatoire"
            continue
        if field.source.kind == "list" and field.source.values:
            allowed = [item.get("value") if isinstance(item, dict) else item for item in field.source.values]
            candidates = value if parse_type(field.type).is_array and isinstance(value, list) else [value]
            if any(candidate not in allowed for candidate in candidates):
                errors[field.name] = "valeur hors de la liste autorisée"
                continue
        try:
            parameters.append(to_parameter(field.name, field.type, value))
            effective[field.name] = value
        except ValidationFailed as error:
            errors.update(error.details.get("fields") or {field.name: error.message})
    if errors:
        labels = {field.name: field.label or field.name for field in line.inputs}
        raise ValidationFailed(
            "Saisie incomplète ou invalide : " + ", ".join(f"{labels.get(k, k)} ({v})" for k, v in errors.items()),
            fields=errors,
        )
    return parameters, effective


def _masked_body(parameters: list[dict]) -> str:
    return redact(json.dumps({"parameters": parameters}, ensure_ascii=False), 4000)


def _normalize_logs(data: Any, origin: str) -> list[dict]:
    logs = []
    for entry in (data or {}).get("logs") or []:
        if isinstance(entry, dict) and isinstance(entry.get("entry"), dict):
            entry = entry["entry"]
        if not isinstance(entry, dict):
            continue
        logs.append({
            "time": entry.get("time-stamp"),
            "severity": entry.get("severity") or "info",
            "origin": entry.get("origin") or origin,
            "user": entry.get("userName") or entry.get("user"),
            "message": entry.get("short-description") or "",
            "detail": entry.get("long-description") or None,
        })
    logs.sort(key=lambda item: item.get("time") or "")
    return logs[-LOGS_MAX:]


def _location_id(headers: Any) -> str | None:
    location = (headers or {}).get("Location") or (headers or {}).get("location")
    if not location:
        return None
    parts = [part for part in location.split("/") if part]
    return parts[-1] if parts else None


# ---------------------------------------------------------------- démarrage

def start(line: ExecutionLine, raw_inputs: dict[str, Any], started_by: str) -> ExecutionRecord:
    if not line.enabled:
        raise MandateError("Cette ligne d'exécution est désactivée.", code="line_disabled", status_code=409)
    client = get_client()
    client.ensure_configured()
    parameters, effective = build_parameters(line, raw_inputs)
    record = ExecutionRecord(
        id=uuid.uuid4().hex,
        line_id=line.id,
        line_name=line.name,
        kind=line.kind,
        target_id=line.target_id,
        target_name=line.target_name,
        inputs=mask_inputs(effective, line.input_types()),
        started_by=started_by,
    )
    store = get_store()
    try:
        if line.kind == "workflow":
            _start_workflow(client, line, parameters, record)
        else:
            _start_action(client, line, parameters, record)
    except MandateError as error:
        record.state = "error"
        record.error = error.to_dict()
        record.error.setdefault("details", {})["request_body"] = _masked_body(parameters)
        record.ended_at = utc_now()
        logger.warning("Échec du démarrage de %s par %s : %s", line.id, started_by, error.message)
    store.add_execution(record)
    logger.info("Exécution %s (%s %s) démarrée par %s : état %s, id VCFA %s", record.id, line.kind, line.target_id,
                started_by, record.state, record.vcfa_execution_id)
    return record


def _start_workflow(client: VcfaClient, line: ExecutionLine, parameters: list[dict], record: ExecutionRecord) -> None:
    data, headers = client.post(f"/workflows/{line.target_id}/executions", {"parameters": parameters},
                                step="démarrage du workflow", with_headers=True)
    execution_id = (data or {}).get("id") or _location_id(headers)
    if not execution_id:
        raise MandateError(
            "VCFA a accepté la demande mais n'a renvoyé aucun identifiant d'exécution.",
            code="vcfa_no_execution_id", status_code=502, step="démarrage du workflow",
            hint="Consulter l'historique d'exécution du workflow dans vRO ; signaler le format de réponse.",
            details={"response_excerpt": redact(json.dumps(data)[:1000]), "location": (headers or {}).get("Location")},
        )
    record.vcfa_execution_id = execution_id
    record.state = (data or {}).get("state") or "running"


def _apply_action_result(record: ExecutionRecord, data: dict, line: ExecutionLine | None = None) -> None:
    record.vcfa_execution_id = data.get("execution-id") or record.vcfa_execution_id
    state = (data.get("state") or "").lower()
    failure = action_error(data)
    if failure:
        record.state = "failed"
        record.error = {"code": "vro_action_failed", "message": failure[0],
                        "step": "exécution de l'action",
                        "details": {"line": failure[1]} if failure[1] else {}}
    else:
        record.state = state or "completed"
    if "value" in data or record.state == "completed":
        output_type = data.get("type") or (line.outputs[0].type if line and line.outputs else "Any")
        record.outputs = [{"name": "result", "type": output_type, "value": decode_value(data.get("value"))}]
    if record.state in FINAL_STATES:
        record.ended_at = record.ended_at or utc_now()


def _start_action(client: VcfaClient, line: ExecutionLine, parameters: list[dict], record: ExecutionRecord) -> None:
    body = {"parameters": parameters, "async-execution": False}
    data = client.post(f"/actions/{line.target_id}/executions", body, step="exécution de l'action") or {}
    _apply_action_result(record, data, line)
    if record.vcfa_execution_id:
        _refresh_action_logs(client, record)
    record.refreshed_at = utc_now()


# ---------------------------------------------------------------- suivi

def _refresh_action_logs(client: VcfaClient, record: ExecutionRecord) -> None:
    try:
        data = client.get(f"/actions/{record.vcfa_execution_id}/logs", step="journaux de l'action",
                          params={"maxResult": LOGS_MAX})
        record.logs = _normalize_logs(data, "action")
    except MandateError as error:
        record.logs = record.logs or []
        record.logs.append({"time": utc_now().isoformat(), "severity": "warning", "origin": "oap-mandate",
                            "message": f"Journaux indisponibles : {error.message}", "detail": None})


def _refresh_workflow(client: VcfaClient, line: ExecutionLine | None, record: ExecutionRecord) -> None:
    base = f"/workflows/{record.target_id}/executions/{record.vcfa_execution_id}"
    data = client.get(base, step="état de l'exécution", params={"showDetails": "true"}) or {}
    record.state = data.get("state") or record.state
    record.business_state = data.get("business-state")
    record.current_item = data.get("current-item-display-name")
    record.outputs = decode_parameters(data.get("outputParameters"))
    if data.get("content-exception"):
        record.error = {"code": "vro_workflow_failed", "message": data["content-exception"],
                        "step": "exécution du workflow", "details": {}}
    if data.get("end-date"):
        record.ended_at = record.ended_at or utc_now()
    logs = []
    try:
        logs = _normalize_logs(client.get(f"{base}/logs", step="journaux du workflow", params={"maxResult": LOGS_MAX}),
                               "workflow")
        if line and line.show_system_logs:
            logs += _normalize_logs(client.get(f"{base}/syslogs", step="journaux système",
                                               params={"maxResult": LOGS_MAX}), "système")
            logs.sort(key=lambda item: item.get("time") or "")
    except MandateError as error:
        logs = record.logs + [{"time": utc_now().isoformat(), "severity": "warning", "origin": "oap-mandate",
                               "message": f"Journaux indisponibles : {error.message}", "detail": None}]
    record.logs = logs[-LOGS_MAX:]


def refresh(record: ExecutionRecord, force: bool = False) -> ExecutionRecord:
    if not record.vcfa_execution_id or record.state == "error":
        return record
    if record.finished and record.refreshed_at and not force:
        return record
    poll = get_settings().executions.poll_min_seconds
    if not force and record.refreshed_at and (utc_now() - record.refreshed_at).total_seconds() < poll:
        return record
    lock = _lock_for(record.id)
    if not lock.acquire(timeout=30):
        return record
    try:
        client = get_client()
        line = get_store().lines.get(record.line_id)
        try:
            if record.kind == "workflow":
                _refresh_workflow(client, line, record)
            else:
                data = client.get(f"/actions/runs/{record.vcfa_execution_id}", step="état de l'action",
                                  allow_404=True)
                if data:
                    _apply_action_result(record, data, line)
                _refresh_action_logs(client, record)
        except MandateError as error:
            record.error = {**error.to_dict(), "transient": True}
            logger.warning("Rafraîchissement de %s impossible : %s", record.id, error.message)
        else:
            if record.error and record.error.get("transient"):
                record.error = None
        if record.finished:
            record.ended_at = record.ended_at or utc_now()
        record.refreshed_at = utc_now()
        get_store().update_execution(record)
        return record
    finally:
        lock.release()


def cancel(record: ExecutionRecord) -> ExecutionRecord:
    if record.finished or not record.vcfa_execution_id:
        raise MandateError("Cette exécution n'est plus en cours.", code="not_running", status_code=409)
    client = get_client()
    if record.kind == "workflow":
        client.delete(f"/workflows/{record.target_id}/executions/{record.vcfa_execution_id}/state",
                      step="annulation du workflow")
    else:
        client.delete(f"/actions/runs/{record.vcfa_execution_id}", step="annulation de l'action")
    time.sleep(0.5)
    return refresh(record, force=True)
