"""Valeurs proposées pour une entrée (liste fixe, action vRO, inventaire vRO).

L'action exécutée et ses paramètres viennent exclusivement de la configuration
de la ligne : le navigateur ne fournit que les valeurs courantes du formulaire,
utilisées pour résoudre les références "$nomEntrée".
"""
from __future__ import annotations

import threading
import time
from typing import Any

from instance.src.store.models import ExecutionLine, InputField
from instance.src.tools.errors import MandateError, NotFoundError
from instance.src.vcfa.client import get_client
from instance.src.vcfa.discovery import search_catalog
from instance.src.vcfa.types import parse_type
from instance.src.vcfa.values import action_error, decode_value, is_empty, to_parameter

ACTION_CACHE_SECONDS = 300
_definitions: dict[str, tuple[float, dict]] = {}
_definitions_lock = threading.Lock()


def _action_definition(action_id: str) -> dict:
    with _definitions_lock:
        cached = _definitions.get(action_id)
        if cached and time.monotonic() - cached[0] < ACTION_CACHE_SECONDS:
            return cached[1]
    data = get_client().get(f"/actions/{action_id}", step="définition de l'action de liste", allow_404=True)
    if not data:
        raise NotFoundError(f"Action de liste introuvable : {action_id}.",
                            hint="Corriger la source de l'entrée dans la page Administration.")
    with _definitions_lock:
        _definitions[action_id] = (time.monotonic(), data)
    return data


def _item(value: Any) -> dict:
    if isinstance(value, dict):
        if "id" in value and ("type" in value or "displayValue" in value):
            return {"value": value, "label": value.get("displayValue") or value.get("id")}
        if "value" in value:
            return {"value": value["value"], "label": str(value.get("label", value["value"]))}
        return {"value": value, "label": ", ".join(f"{k}={v}" for k, v in value.items())}
    return {"value": value, "label": "" if value is None else str(value)}


def _filter(items: list[dict], query: str) -> list[dict]:
    if not query:
        return items
    query = query.lower()
    return [item for item in items if query in str(item.get("label", "")).lower()]


def _run_list_action(field: InputField, current: dict[str, Any]) -> list[dict]:
    source = field.source
    definition = _action_definition(source.action_id or "")
    types = {p.get("name"): p.get("type") or "string" for p in definition.get("input-parameters") or []}
    parameters, missing = [], []
    for name, raw in (source.action_params or {}).items():
        value = raw
        if isinstance(raw, str) and raw.startswith("$"):
            value = current.get(raw[1:])
            if is_empty(value):
                missing.append(raw[1:])
                continue
        if is_empty(value):
            continue
        parameters.append(to_parameter(name, types.get(name, "string"), value))
    if missing:
        return []
    data = get_client().post(f"/actions/{source.action_id}/executions",
                             {"parameters": parameters, "async-execution": False},
                             step=f"action de liste {source.action_name or source.action_id}") or {}
    failure = action_error(data)
    if failure:
        raise MandateError(f"L'action de liste a échoué : {failure[0]}", code="vro_action_failed",
                           status_code=502, step="action de liste",
                           details={"action": source.action_name or source.action_id, "line": failure[1]})
    result = decode_value(data.get("value"))
    if result is None:
        return []
    values = result if isinstance(result, list) else [result]
    return [_item(value) for value in values]


def options_for(line: ExecutionLine, input_name: str, current: dict[str, Any], query: str = "") -> dict:
    field = next((item for item in line.inputs if item.name == input_name), None)
    if not field:
        raise NotFoundError(f"Entrée inconnue : {input_name}.")
    source = field.source
    if source.kind == "list":
        return {"items": _filter([_item(value) for value in source.values], query), "complete": True}
    if source.kind == "action":
        if not source.action_id:
            raise MandateError("Aucune action configurée pour cette entrée.", code="source_invalid", status_code=409)
        items = _run_list_action(field, current)
        waiting = [raw[1:] for raw in (source.action_params or {}).values()
                   if isinstance(raw, str) and raw.startswith("$") and is_empty(current.get(raw[1:]))]
        return {"items": _filter(items, query), "complete": True, "waiting_for": waiting}
    if source.kind == "catalog":
        vtype = parse_type(field.type)
        target = vtype.item if vtype.is_array and vtype.item else vtype
        sdk_type = source.catalog_type or target.sdk_type
        if not sdk_type:
            raise MandateError("Type d'inventaire non défini pour cette entrée.", code="source_invalid",
                               status_code=409)
        search = " ".join(filter(None, [source.catalog_filter, query])).strip()
        items = search_catalog(get_client(), sdk_type, search, limit=100)
        return {"items": items, "complete": len(items) < 100}
    return {"items": [], "complete": True}
