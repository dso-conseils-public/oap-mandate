from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from instance.core.config import ENV_SOURCES, get_settings
from instance.src.security.auth import require_admin
from instance.src.services.views import line_view
from instance.src.store.models import ExecutionLine
from instance.src.store.store import get_store
from instance.src.tools.errors import ValidationFailed
from instance.src.tools.session import SessionData
from instance.src.vcfa import discovery
from instance.src.vcfa.client import get_client
from instance.src.vcfa.types import parse_type

router = APIRouter(prefix="/api/admin", tags=["administration"], dependencies=[Depends(require_admin)])


class IntrospectRequest(BaseModel):
    kind: Literal["workflow", "action"]
    reference: str


class ImportRequest(BaseModel):
    content: str
    mode: Literal["merge", "replace"] = "merge"


# ---------------------------------------------------------------- état

@router.get("/status")
def status(session: SessionData = Depends(require_admin)):
    settings = get_settings()
    vcfa = settings.vcfa
    return {
        "application": {"name": settings.project_name, "version": settings.version},
        "admin": {"username": session.username, "hashed_password": bool(settings.admin.password_hash),
                  "session_minutes": settings.session.minutes},
        "vcfa": {
            "url": vcfa.base_url,
            "org": vcfa.org,
            "api_url": vcfa.api_url if vcfa.url else None,
            "token_url": vcfa.token_url if vcfa.url else None,
            "refresh_token_defined": bool(vcfa.refresh_token),
            "verify_tls": vcfa.verify_tls,
            "timeouts": {"connect": vcfa.connect_timeout, "read": vcfa.read_timeout},
            "properties_key": vcfa.properties_key,
            "missing": vcfa.missing(),
            "token": get_client().token_status(),
        },
        "storage": get_store().status(),
        "sources": dict(ENV_SOURCES),
    }


@router.post("/vcfa/test")
def test_vcfa():
    return get_client().test_connection()


@router.get("/diagnostics")
def diagnostics(limit: int = 100):
    return list(get_client().trace)[:limit]


# ---------------------------------------------------------------- recherche vRO

@router.get("/vro/workflows")
def vro_workflows(q: str = "", category: str = "", limit: int = 50):
    return discovery.search_workflows(get_client(), q, category, min(limit, 200))


@router.get("/vro/categories")
def vro_categories(parent: str = ""):
    return discovery.list_categories(get_client(), parent or None)


@router.get("/vro/actions")
def vro_actions(q: str = "", module: str = "", refresh: bool = False, limit: int = 100):
    if refresh:
        discovery.all_actions(get_client(), refresh=True)
    return discovery.search_actions(get_client(), q, module, min(limit, 500))


@router.get("/vro/catalog")
def vro_catalog(type: str, q: str = "", limit: int = 50):
    return discovery.search_catalog(get_client(), type, q, min(limit, 200))


@router.post("/vro/introspect")
def vro_introspect(payload: IntrospectRequest):
    reference = payload.reference.strip()
    if not reference:
        raise ValidationFailed("Identifiant manquant.", fields={"reference": "obligatoire"})
    if payload.kind == "workflow":
        result = discovery.introspect_workflow(get_client(), reference)
    else:
        result = discovery.introspect_action(get_client(), reference)
    result["line"] = line_view(result["line"])
    return result


@router.get("/types/describe")
def describe_type(type: str):
    return parse_type(type).describe()


# ---------------------------------------------------------------- lignes

def _check_line(line: ExecutionLine) -> None:
    errors: dict[str, str] = {}
    if not line.name.strip():
        errors["name"] = "obligatoire"
    if not line.target_id.strip():
        errors["target_id"] = "obligatoire"
    names = [field.name for field in line.inputs]
    for name in {name for name in names if names.count(name) > 1}:
        errors[f"inputs.{name}"] = "entrée en double"
    for field in line.inputs:
        source = field.source
        if source.kind == "action" and not source.action_id:
            errors[f"inputs.{field.name}"] = "source action sans action"
        if source.kind == "list" and not source.values:
            errors[f"inputs.{field.name}"] = "liste de valeurs vide"
        if source.kind == "catalog":
            vtype = parse_type(field.type)
            target = vtype.item if vtype.is_array and vtype.item else vtype
            if not (source.catalog_type or target.sdk_type):
                errors[f"inputs.{field.name}"] = "type d'inventaire manquant"
    if errors:
        raise ValidationFailed("Ligne d'exécution invalide.", fields=errors)


@router.get("/lines")
def admin_lines():
    return get_store().list_lines()


@router.post("/lines", status_code=201)
def create_line(line: ExecutionLine):
    _check_line(line)
    return get_store().save_line(line, creating=True)


@router.put("/lines/{line_id}")
def update_line(line_id: str, line: ExecutionLine):
    line.id = line_id
    _check_line(line)
    return get_store().save_line(line, creating=False)


@router.delete("/lines/{line_id}", status_code=204)
def delete_line(line_id: str):
    get_store().delete_line(line_id)


@router.get("/lines/{line_id}/compare")
def compare_line(line_id: str):
    """Compare la ligne enregistrée avec la définition actuelle dans vRO."""
    line = get_store().get_line(line_id)
    current = (discovery.introspect_workflow(get_client(), line.target_id) if line.kind == "workflow"
               else discovery.introspect_action(get_client(), line.target_id))
    fresh = {field["name"]: field["type"] for field in current["line"]["inputs"]}
    saved = line.input_types()
    return {
        "added": sorted(set(fresh) - set(saved)),
        "removed": sorted(set(saved) - set(fresh)),
        "type_changed": sorted(name for name in set(fresh) & set(saved) if fresh[name] != saved[name]),
        "definition": current,
    }


# ---------------------------------------------------------------- configuration

@router.get("/config/export", response_class=PlainTextResponse)
def export_config(format: Literal["file", "configmap"] = "file", namespace: str = "", download: bool = False):
    store = get_store()
    content = store.export_configmap(namespace or None) if format == "configmap" else store.export_yaml()
    store.mark_exported()
    filename = f"{get_settings().storage.configmap_name}.yaml" if format == "configmap" else "mandate.yaml"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'} if download else {}
    return PlainTextResponse(content, media_type="application/yaml; charset=utf-8", headers=headers)


@router.post("/config/import")
def import_config(payload: ImportRequest):
    return get_store().import_configuration(payload.content, payload.mode)


# ---------------------------------------------------------------- historique

@router.get("/executions")
def admin_executions(line_id: str | None = None, limit: int = 200):
    records = get_store().list_executions(line_id=line_id, limit=min(limit, 1000))
    return [record.model_dump(mode="json", exclude={"logs", "outputs"}) for record in records]
