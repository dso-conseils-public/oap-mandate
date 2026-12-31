from typing import Any, Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from instance.src.security.auth import actor, is_admin
from instance.src.services import executor
from instance.src.services.options import options_for
from instance.src.services.views import line_view
from instance.src.store.models import ExecutionLine
from instance.src.store.store import get_store
from instance.src.tools.errors import NotFoundError

router = APIRouter(prefix="/api", tags=["exécutions"])


class ExecuteRequest(BaseModel):
    inputs: dict[str, Any] = Field(default_factory=dict)


class OptionsRequest(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    query: str = ""


def _visible_line(request: Request, line_id: str) -> ExecutionLine:
    line = get_store().get_line(line_id)
    if not line.enabled and not is_admin(request):
        raise NotFoundError(f"Ligne d'exécution inconnue : {line_id}.")
    return line


def summary(line: ExecutionLine) -> dict:
    return {
        "id": line.id,
        "kind": line.kind,
        "name": line.name,
        "description": line.description,
        "target_name": line.target_name,
        "target_path": line.target_path,
        "enabled": line.enabled,
        "inputs": len(line.inputs),
        "updated_at": line.updated_at,
    }


@router.get("/lines")
def list_lines(request: Request, kind: Literal["workflow", "action"] | None = None):
    lines = get_store().list_lines(kind=kind, enabled_only=not is_admin(request))
    return [summary(line) for line in lines]


@router.get("/lines/{line_id}")
def get_line(line_id: str, request: Request):
    return line_view(_visible_line(request, line_id))


@router.post("/lines/{line_id}/execute", status_code=201)
def execute(line_id: str, payload: ExecuteRequest, request: Request):
    line = _visible_line(request, line_id)
    return executor.start(line, payload.inputs, actor(request))


@router.post("/lines/{line_id}/inputs/{input_name}/options")
def input_options(line_id: str, input_name: str, payload: OptionsRequest, request: Request):
    line = _visible_line(request, line_id)
    return options_for(line, input_name, payload.values, payload.query)


@router.get("/executions")
def list_executions(request: Request, ids: str = "", line_id: str | None = None, limit: int = 100):
    store = get_store()
    if is_admin(request) and not ids:
        records = store.list_executions(line_id=line_id, limit=min(limit, 1000))
    else:
        wanted = [item for item in ids.split(",") if item][:200]
        records = store.list_executions(ids=wanted, line_id=line_id, limit=min(limit, 200))
    return [record.model_dump(mode="json", exclude={"logs", "outputs"}) for record in records]


@router.get("/executions/{execution_id}")
def get_execution(execution_id: str, refresh: bool = True):
    record = get_store().get_execution(execution_id)
    return executor.refresh(record) if refresh else record


@router.post("/executions/{execution_id}/cancel")
def cancel_execution(execution_id: str, request: Request):
    record = get_store().get_execution(execution_id)
    executor.logger.info("Annulation de %s demandée par %s.", execution_id, actor(request))
    return executor.cancel(record)
