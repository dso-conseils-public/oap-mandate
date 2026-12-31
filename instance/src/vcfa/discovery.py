"""Recherche et introspection des workflows et actions vRO pour l'administrateur.

L'introspection produit un brouillon de ligne d'exécution (entrées, sorties,
libellés, obligatoire, valeurs par défaut, listes de valeurs) à partir de :
1. GET /workflows/{id} ou GET /actions/{id} : paramètres et types (source de vérité) ;
2. GET /workflows/{id}/content : présentation historique (p-param / p-qual) ;
3. GET /forms/{id} : formulaire personnalisé (libellés, obligatoire, listes, actions).
Les étapes 2 et 3 sont facultatives : un échec devient un avertissement.
"""
from __future__ import annotations

import re
import threading
import time
from typing import Any
from urllib.parse import unquote

from instance.src.store.models import ExecutionLine, InputField, OutputField, ValueSource
from instance.src.tools.errors import MandateError, NotFoundError, VcfaError
from instance.src.vcfa.client import VcfaClient
from instance.src.vcfa.types import parse_type
from instance.src.vcfa.values import coerce_default, decode_value

ACTIONS_CACHE_SECONDS = 300
_actions_cache: dict[str, Any] = {"at": 0.0, "items": []}
_actions_lock = threading.Lock()


def attributes(link: dict[str, Any]) -> dict[str, Any]:
    result = {}
    for attribute in link.get("attributes") or []:
        if isinstance(attribute, dict) and attribute.get("name"):
            result[attribute["name"]] = attribute.get("value")
    return result


def _id_from_href(href: str | None) -> str | None:
    if not href:
        return None
    parts = [part for part in href.split("/") if part]
    return unquote(parts[-1]) if parts else None


def _escape_condition(text: str) -> str:
    return text.replace(",", " ").strip()


# ---------------------------------------------------------------- workflows

def search_workflows(client: VcfaClient, query: str = "", category_id: str = "", limit: int = 50) -> list[dict]:
    conditions = []
    if query:
        conditions.append(f"name~{_escape_condition(query)}")
    if category_id:
        conditions.append(f"categoryId={category_id}")
    params: list[tuple[str, Any]] = [("maxResult", limit), ("startIndex", 0), ("queryCount", "false")]
    params += [("conditions", condition) for condition in conditions]
    data = client.get("/workflows", step="recherche de workflows", params=params) or {}
    items = []
    for link in data.get("link") or []:
        attrs = attributes(link)
        items.append({
            "id": attrs.get("id") or _id_from_href(link.get("href")),
            "name": attrs.get("name"),
            "description": attrs.get("description"),
            "category": attrs.get("categoryName"),
            "category_id": attrs.get("categoryId"),
            "version": attrs.get("version"),
        })
    return items


def list_categories(client: VcfaClient, parent_id: str | None = None) -> dict:
    """Retourne les sous-catégories et workflows d'une catégorie (racines si parent_id vide)."""
    if not parent_id:
        data = client.get("/categories", step="catégories racines",
                          params={"categoryType": "WorkflowCategory", "isRoot": "true"}) or {}
        categories = []
        for link in data.get("link") or []:
            attrs = attributes(link)
            categories.append({"id": attrs.get("id") or _id_from_href(link.get("href")), "name": attrs.get("name"),
                               "path": attrs.get("path")})
        return {"category": None, "categories": sorted(categories, key=lambda c: (c["name"] or "").lower()),
                "workflows": []}
    data = client.get(f"/categories/{parent_id}", step="détail de catégorie") or {}
    categories, workflows = [], []
    for link in (data.get("relations") or {}).get("link") or []:
        attrs = attributes(link)
        href = link.get("href") or ""
        kind = (attrs.get("type") or link.get("type") or "").lower()
        entry = {"id": attrs.get("id") or _id_from_href(href), "name": attrs.get("name"),
                 "description": attrs.get("description")}
        if "/workflows/" in href or kind == "workflow":
            workflows.append(entry)
        elif "/categories/" in href or "category" in kind:
            if entry["id"] != parent_id:
                categories.append(entry)
    return {
        "category": {"id": data.get("id"), "name": data.get("name"), "path": data.get("path")},
        "categories": sorted(categories, key=lambda c: (c["name"] or "").lower()),
        "workflows": sorted(workflows, key=lambda w: (w["name"] or "").lower()),
    }


# ---------------------------------------------------------------- actions

def all_actions(client: VcfaClient, refresh: bool = False) -> list[dict]:
    with _actions_lock:
        if not refresh and _actions_cache["items"] and time.monotonic() - _actions_cache["at"] < ACTIONS_CACHE_SECONDS:
            return _actions_cache["items"]
        data = client.get("/actions", step="liste des actions") or {}
        items = []
        for link in data.get("link") or []:
            attrs = attributes(link)
            fqn = attrs.get("fqn") or ""
            module = attrs.get("module") or (fqn.rsplit("/", 1)[0] if "/" in fqn else "")
            items.append({
                "id": attrs.get("id") or _id_from_href(link.get("href")),
                "name": attrs.get("name") or (fqn.rsplit("/", 1)[-1] if fqn else None),
                "module": module,
                "fqn": fqn or f"{module}/{attrs.get('name')}",
                "description": attrs.get("description"),
                "version": attrs.get("version"),
            })
        _actions_cache.update(at=time.monotonic(), items=items)
        return items


def search_actions(client: VcfaClient, query: str = "", module: str = "", limit: int = 100) -> dict:
    items = all_actions(client)
    query_lower, module_lower = query.lower(), module.lower()
    matches = [
        item for item in items
        if (not query_lower or query_lower in (item["name"] or "").lower() or query_lower in (item["fqn"] or "").lower())
        and (not module_lower or module_lower in (item["module"] or "").lower())
    ]
    matches.sort(key=lambda item: (item["fqn"] or "").lower())
    modules = sorted({item["module"] for item in items if item["module"]})
    return {"total": len(matches), "items": matches[:limit], "modules": modules}


def resolve_action(client: VcfaClient, reference: str) -> dict:
    """Accepte un identifiant d'action ou un nom complet "module/nomAction"."""
    reference = reference.strip()
    if "/" in reference:
        module, _, name = reference.rpartition("/")
        data = client.get(f"/actions/{module}/{name}", step="lecture de l'action", allow_404=True)
    else:
        data = client.get(f"/actions/{reference}", step="lecture de l'action", allow_404=True)
    if not data:
        raise NotFoundError(f"Action introuvable : {reference}.",
                            hint="Donner l'identifiant (UUID) ou le nom complet module/action.")
    return data


# ---------------------------------------------------------------- catalogue

def search_catalog(client: VcfaClient, sdk_type: str, query: str = "", limit: int = 100) -> list[dict]:
    namespace, _, object_type = sdk_type.partition(":")
    if not object_type:
        namespace, object_type = "System", sdk_type
    params: list[tuple[str, Any]] = [("maxResult", limit), ("startIndex", 0), ("queryCount", "false")]
    if query:
        params.append(("conditions", f"name~{_escape_condition(query)}"))
    data = client.get(f"/catalog/{namespace}/{object_type}", step=f"inventaire {sdk_type}", params=params) or {}
    items = []
    for link in data.get("link") or []:
        attrs = attributes(link)
        object_id = attrs.get("id") or attrs.get("dunesId") or _id_from_href(link.get("href"))
        label = attrs.get("displayName") or attrs.get("name") or object_id
        items.append({"value": {"type": sdk_type, "id": object_id, "displayValue": label, "href": link.get("href")},
                      "label": label})
    return items


# ---------------------------------------------------------------- introspection

_ENUM_ITEM = re.compile(r"#(?P<type>[^#{};]+)#(?P<value>.*?)#(?=;|\})")


def parse_enumeration(text: str) -> list[str]:
    """Analyse le format vRO statique "#{#string#a#;#string#b#}#"."""
    return [match.group("value") for match in _ENUM_ITEM.finditer(text or "")]


def _qualifiers(pparam: dict) -> list[dict]:
    return [q for q in (pparam.get("p-qual") or []) + (pparam.get("pqual") or []) if isinstance(q, dict)]


def _walk_presentation(presentation: dict, warnings: list[str]) -> dict[str, dict]:
    hints: dict[str, dict] = {}

    def visit(container: dict, group: str | None) -> None:
        for pparam in container.get("p-param") or []:
            name = pparam.get("name")
            if not name:
                continue
            hint: dict[str, Any] = {"label": pparam.get("desc") or "", "group": group}
            for qual in _qualifiers(pparam):
                qname, kind, text = qual.get("name"), qual.get("kind"), qual.get("text") or ""
                if qname == "mandatory" and text.strip().lower() == "true":
                    hint["required"] = True
                elif qname == "defaultValue" and kind == "static":
                    hint["default"] = text
                elif qname == "genericEnumeration" and kind == "static":
                    hint["values"] = parse_enumeration(text)
                elif kind == "ognl" and qname in ("linkedEnumeration", "genericEnumeration", "defaultValue"):
                    warnings.append(f"{name} : valeur calculée par OGNL ({qname}) non reprise, "
                                    "configurer une source de type action si nécessaire.")
            hints[name] = hint
        for pgroup in container.get("p-group") or []:
            visit(pgroup, pgroup.get("title") or group)
        for pstep in container.get("p-step") or []:
            visit(pstep, pstep.get("title") or group)

    visit(presentation or {}, None)
    return hints


def _walk_form(form: Any, warnings: list[str]) -> dict[str, dict]:
    hints: dict[str, dict] = {}
    if not isinstance(form, dict):
        return hints
    schema = form.get("schema")
    if not isinstance(schema, dict):
        return hints
    for name, field in schema.items():
        if not isinstance(field, dict):
            continue
        hint: dict[str, Any] = {}
        if field.get("label"):
            hint["label"] = field["label"]
        if field.get("description"):
            hint["description"] = field["description"]
        constraints = field.get("constraints") or {}
        if isinstance(constraints, dict) and constraints.get("required") is True:
            hint["required"] = True
        default = field.get("default")
        if default is not None and not isinstance(default, dict):
            hint["default"] = default
        value_list = field.get("valueList")
        if isinstance(value_list, list):
            values = [item.get("value", item.get("label")) if isinstance(item, dict) else item for item in value_list]
            hint["values"] = [value for value in values if value is not None]
        elif isinstance(value_list, dict) and value_list.get("type") == "scriptAction":
            reference = value_list.get("id") or "/".join(filter(None, [value_list.get("category"), value_list.get("name")]))
            params: dict[str, Any] = {}
            for parameter in value_list.get("parameters") or []:
                if isinstance(parameter, dict):
                    params.update({str(key): value for key, value in parameter.items()})
            hint["action_ref"] = reference
            hint["action_params"] = params
            warnings.append(f"{name} : liste alimentée par l'action {reference} dans le formulaire vRO "
                            "(paramètres repris à vérifier).")
        if hint:
            hints[name] = hint
    return hints


def _optional(call, warnings: list[str], label: str) -> Any:
    try:
        return call()
    except VcfaError as error:
        status = error.details.get("http_status")
        if status != 404:
            warnings.append(f"{label} indisponible ({error.message}).")
        return None


def _build_inputs(parameters: list[dict], hints: dict[str, dict], form_hints: dict[str, dict], client: VcfaClient,
                  warnings: list[str]) -> list[InputField]:
    inputs = []
    for parameter in parameters or []:
        name = parameter.get("name")
        if not name:
            continue
        raw_type = parameter.get("type") or "string"
        vtype = parse_type(raw_type)
        hint = {**hints.get(name, {}), **form_hints.get(name, {})}
        source = ValueSource()
        if hint.get("values"):
            source = ValueSource(kind="list", values=hint["values"])
        elif hint.get("action_ref"):
            try:
                action = resolve_action(client, hint["action_ref"])
                source = ValueSource(kind="action", action_id=action.get("id"), action_name=action.get("fqn"),
                                     action_params=hint.get("action_params") or {})
            except MandateError:
                warnings.append(f"{name} : action {hint['action_ref']} introuvable, source laissée en saisie libre.")
        elif vtype.kind == "sdk-object" or (vtype.item and vtype.item.kind == "sdk-object"):
            target = vtype.item if vtype.is_array and vtype.item else vtype
            source = ValueSource(kind="catalog", catalog_type=target.sdk_type)
        default = hint.get("default")
        if default is None and isinstance(parameter.get("value"), dict):
            default = decode_value(parameter["value"])
        if vtype.kind in ("secure-string", "encrypted-string"):
            default = None
        default = coerce_default(vtype, default)
        if not vtype.describe()["supported"]:
            warnings.append(f"{name} : type {raw_type} non reconnu, saisi comme texte.")
        inputs.append(InputField(
            name=name,
            type=raw_type,
            label=hint.get("label") or name,
            description=hint.get("description") or parameter.get("description") or "",
            required=bool(hint.get("required")),
            default=default,
            group=hint.get("group"),
            source=source,
        ))
    names = {field.name for field in inputs}
    for field in inputs:
        if field.source.kind == "action":
            field.source.action_params = {
                key: f"${value}" if isinstance(value, str) and value in names and value != field.name else value
                for key, value in field.source.action_params.items()
            }
    return inputs


def introspect_workflow(client: VcfaClient, workflow_id: str) -> dict:
    warnings: list[str] = []
    workflow = client.get(f"/workflows/{workflow_id}", step="lecture du workflow", allow_404=True)
    if not workflow:
        raise NotFoundError(f"Workflow introuvable : {workflow_id}.",
                            hint="Vérifier l'identifiant (UUID visible dans le client vRO) et les droits du compte.")
    content = _optional(lambda: client.get(f"/workflows/{workflow_id}/content", step="schéma du workflow"),
                        warnings, "Présentation du workflow") or {}
    hints = _walk_presentation(content.get("presentation") or {}, warnings)
    for param in ((content.get("input") or {}).get("param") or []):
        if isinstance(param, dict) and param.get("name") and param.get("description"):
            hints.setdefault(param["name"], {}).setdefault("description", param["description"])
    form = _optional(lambda: client.get(f"/forms/{workflow_id}", step="formulaire du workflow"),
                     warnings, "Formulaire personnalisé")
    form_hints = _walk_form(form, warnings)
    parameters = workflow.get("inputParameters") or (content.get("input") or {}).get("param") or []
    outputs_raw = workflow.get("outputParameters") or (content.get("output") or {}).get("param") or []
    category = ""
    if workflow.get("category-id"):
        category_data = _optional(lambda: client.get(f"/categories/{workflow['category-id']}", step="catégorie"),
                                  warnings, "Catégorie")
        category = (category_data or {}).get("path") or (category_data or {}).get("name") or ""
    line = ExecutionLine(
        id="",
        kind="workflow",
        target_id=workflow.get("id") or workflow_id,
        target_name=workflow.get("name") or "",
        target_path=category,
        name=workflow.get("name") or workflow_id,
        description=workflow.get("description") or "",
        inputs=_build_inputs(parameters, hints, form_hints, client, warnings),
        outputs=[OutputField(name=p["name"], type=p.get("type") or "string", label=p["name"],
                             description=p.get("description") or "") for p in outputs_raw if p.get("name")],
    )
    return {"line": line.model_dump(mode="json"), "warnings": warnings,
            "sources": {"presentation": bool(hints), "form": bool(form_hints)}}


def introspect_action(client: VcfaClient, reference: str) -> dict:
    warnings: list[str] = []
    action = resolve_action(client, reference)
    output_type = action.get("output-type") or action.get("outputParameterType") or "void"
    line = ExecutionLine(
        id="",
        kind="action",
        target_id=action.get("id") or reference,
        target_name=action.get("fqn") or action.get("name") or reference,
        target_path=action.get("module") or "",
        name=action.get("name") or reference,
        description=action.get("description") or "",
        inputs=_build_inputs(action.get("input-parameters") or [], {}, {}, client, warnings),
        outputs=[] if output_type == "void" else [OutputField(name="result", type=output_type, label="Résultat")],
    )
    if action.get("runtime") and action.get("runtime") not in ("javascript", "rhino"):
        warnings.append(f"Action en runtime {action['runtime']} : vérifier le délai d'exécution (runtimeTimeout).")
    return {"line": line.model_dump(mode="json"), "warnings": warnings, "sources": {}}
