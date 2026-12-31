"""Conversion entre les valeurs saisies dans le formulaire et le format Value de l'API vRO.

Format attendu par POST /workflows/{id}/executions et /actions/{id}/executions
(swagger VCFA, schéma Value) : un objet dont la clé unique est le sous-type,
par exemple {"string": {"value": "x"}} ou {"sdk-object": {"type": "VC:VirtualMachine", "id": "..."}}.
"""
from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from typing import Any

from instance.core.config import get_settings
from instance.src.tools.errors import ValidationFailed
from instance.src.vcfa.types import VroType, parse_type

MASK = "********"
_PROPERTY_LIST_KEYS = ("property", "properties")


def is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _number(name: str, value: Any) -> float:
    if isinstance(value, bool):
        raise ValidationFailed(f"{name} : nombre attendu.", fields={name: "nombre attendu"})
    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise ValidationFailed(f"{name} : nombre attendu (reçu {value!r}).", fields={name: "nombre attendu"}) from error


def _boolean(name: str, value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in {"true", "false", "1", "0", "oui", "non"}:
        return value.lower() in {"true", "1", "oui"}
    raise ValidationFailed(f"{name} : booléen attendu (reçu {value!r}).", fields={name: "booléen attendu"})


def coerce_default(vtype: VroType, value: Any) -> Any:
    """Convertit une valeur par défaut statique (toujours du texte dans la présentation vRO) vers son type."""
    if not isinstance(value, str) or vtype.is_array:
        return value
    try:
        if vtype.kind == "boolean":
            return _boolean("default", value)
        if vtype.kind == "number":
            number = _number("default", value)
            return int(number) if number.is_integer() else number
    except ValidationFailed:
        pass
    return value


def _date(name: str, value: Any) -> str:
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValidationFailed(f"{name} : date ISO 8601 attendue (reçu {text!r}).", fields={name: "date invalide"}) from error
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _infer(value: Any) -> VroType:
    if isinstance(value, bool):
        return parse_type("boolean")
    if isinstance(value, (int, float)):
        return parse_type("number")
    if isinstance(value, dict):
        return parse_type("Properties")
    if isinstance(value, list):
        return parse_type("Array/Any")
    return parse_type("string")


def _properties(name: str, value: Any) -> dict:
    if isinstance(value, list):
        pairs = [(str(item.get("key", "")), item.get("value")) for item in value if isinstance(item, dict)]
    elif isinstance(value, dict):
        pairs = list(value.items())
    else:
        raise ValidationFailed(f"{name} : liste clé/valeur attendue.", fields={name: "clé/valeur attendue"})
    entries = [
        {"key": key, "value": encode_value(f"{name}.{key}", _infer(item), item)}
        for key, item in pairs if key and item is not None
    ]
    return {get_settings().vcfa.properties_key: entries}


def _sdk_object(name: str, vtype: VroType, value: Any) -> dict:
    if isinstance(value, str):
        value = {"id": value}
    if not isinstance(value, dict) or not value.get("id"):
        raise ValidationFailed(f"{name} : objet {vtype.sdk_type} attendu (identifiant manquant).",
                               fields={name: "objet attendu"})
    payload = {"type": value.get("type") or vtype.sdk_type, "id": str(value["id"])}
    for key in ("displayValue", "href"):
        if value.get(key):
            payload[key] = value[key]
    return payload


def _composite(name: str, vtype: VroType, value: Any) -> dict:
    if not isinstance(value, dict):
        raise ValidationFailed(f"{name} : objet composite attendu.", fields={name: "composite attendu"})
    properties = []
    for field in vtype.fields:
        item = value.get(field.name)
        if is_empty(item):
            continue
        properties.append({"id": field.name, "value": encode_value(f"{name}.{field.name}", field.type, item)})
    return {"type": vtype.raw, "property": properties}


def _mime(name: str, value: Any) -> dict:
    if not isinstance(value, dict) or not value.get("content"):
        raise ValidationFailed(f"{name} : fichier attendu.", fields={name: "fichier attendu"})
    content = value["content"]
    try:
        base64.b64decode(content, validate=True)
    except ValueError as error:
        raise ValidationFailed(f"{name} : contenu de fichier non base64.", fields={name: "fichier invalide"}) from error
    return {"name": value.get("name") or "attachment", "mime-type": value.get("mimeType") or "application/octet-stream",
            "mime-content": content}


def encode_value(name: str, vtype: VroType, value: Any) -> dict:
    if vtype.is_array:
        items = value if isinstance(value, list) else [value]
        item_type = vtype.item or parse_type("Any")
        return {"array": {"elements": [encode_value(f"{name}[{index}]", item_type, item)
                                       for index, item in enumerate(items) if not is_empty(item)]}}
    kind = vtype.kind
    if kind == "any":
        inferred = _infer(value)
        return encode_value(name, inferred, value) if inferred.kind != "any" else {"string": {"value": str(value)}}
    if kind in ("string", "text", "path", "unknown"):
        return {"string": {"value": value if isinstance(value, str) else str(value)}}
    if kind == "secure-string":
        return {"secure-string": {"value": str(value)}}
    if kind == "encrypted-string":
        return {"encrypted-string": {"value": str(value)}}
    if kind == "regex":
        return {"regex": {"value": str(value)}}
    if kind == "number":
        return {"number": {"value": _number(name, value)}}
    if kind == "boolean":
        return {"boolean": {"value": _boolean(name, value)}}
    if kind == "date":
        return {"date": {"value": _date(name, value)}}
    if kind == "properties":
        return {"properties": _properties(name, value)}
    if kind == "sdk-object":
        return {"sdk-object": _sdk_object(name, vtype, value)}
    if kind == "composite":
        return {"composite": _composite(name, vtype, value)}
    if kind == "mime-attachment":
        return {"mime-attachment": _mime(name, value)}
    raise ValidationFailed(f"{name} : type {vtype.raw} non pris en charge.", fields={name: "type non pris en charge"})


def to_parameter(name: str, raw_type: str, value: Any) -> dict:
    return {"name": name, "type": raw_type, "scope": "local", "value": encode_value(name, parse_type(raw_type), value)}


def decode_value(value: Any, *, mask_secrets: bool = True) -> Any:
    """Convertit un Value vRO en valeur JSON lisible (sortie, journal, valeur par défaut)."""
    if not isinstance(value, dict) or not value:
        return value
    key = next((candidate for candidate in value if candidate != "objectType"), None)
    if key is None:
        return None
    body = value[key]
    if not isinstance(body, dict):
        return body
    if key in ("secure-string", "encrypted-string"):
        return MASK if mask_secrets else body.get("value")
    if key in ("string", "number", "boolean", "date", "regex"):
        return body.get("value")
    if key == "array":
        return [decode_value(item, mask_secrets=mask_secrets) for item in body.get("elements") or []]
    if key == "properties":
        entries = next((body[k] for k in _PROPERTY_LIST_KEYS if isinstance(body.get(k), list)), [])
        return {entry.get("key"): decode_value(entry.get("value"), mask_secrets=mask_secrets)
                for entry in entries if isinstance(entry, dict)}
    if key == "composite":
        entries = next((body[k] for k in ("property", "properties", "CompositeObjectValue")
                        if isinstance(body.get(k), list)), [])
        return {entry.get("id"): decode_value(entry.get("value"), mask_secrets=mask_secrets)
                for entry in entries if isinstance(entry, dict)}
    if key == "sdk-object":
        return {k: body.get(k) for k in ("type", "id", "displayValue", "href") if body.get(k) is not None}
    if key == "mime-attachment":
        content = body.get("mime-content") or ""
        return {"name": body.get("name"), "mimeType": body.get("mime-type"), "size": len(content) * 3 // 4}
    return body


def decode_parameters(parameters: Any, *, mask_secrets: bool = True) -> list[dict]:
    result = []
    for parameter in parameters or []:
        if not isinstance(parameter, dict):
            continue
        raw_type = parameter.get("type") or "string"
        value = decode_value(parameter.get("value"), mask_secrets=mask_secrets)
        if mask_secrets and parse_type(raw_type).kind in ("secure-string", "encrypted-string") and value is not None:
            value = MASK
        result.append({"name": parameter.get("name"), "type": raw_type, "value": value})
    return result


def action_error(data: Any) -> tuple[str, Any] | None:
    # The Swagger documents errorMessage; a real VCFA returned error (captures C12).
    if not isinstance(data, dict):
        return None
    message = data.get("errorMessage") or data.get("error")
    if not message:
        return None
    if not isinstance(message, str):
        message = json.dumps(message, ensure_ascii=False)
    return message, data.get("errorLineNumber")


def mask_inputs(inputs: dict[str, Any], types: dict[str, str]) -> dict[str, Any]:
    masked = {}
    for name, value in inputs.items():
        vtype = parse_type(types.get(name))
        secret = vtype.kind in ("secure-string", "encrypted-string")
        if secret and not is_empty(value):
            masked[name] = [MASK] * len(value) if isinstance(value, list) else MASK
        elif vtype.kind == "mime-attachment" and isinstance(value, dict):
            masked[name] = {"name": value.get("name"), "mimeType": value.get("mimeType")}
        else:
            masked[name] = value
    return masked
