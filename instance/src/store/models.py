from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

LineKind = Literal["workflow", "action"]
SourceKind = Literal["free", "list", "action", "catalog"]

FINAL_STATES = {"completed", "failed", "canceled", "cancelled", "error"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ValueSource(BaseModel):
    """Origine des valeurs proposées pour une entrée.

    - free    : saisie libre (comportement par défaut)
    - list    : liste fixe définie par l'administrateur
    - action  : action vRO exécutée pour peupler la liste ; ses paramètres sont
                des littéraux ou des références "$nomEntrée" vers d'autres entrées
    - catalog : recherche dans l'inventaire vRO (GET /catalog/{namespace}/{type})
    """

    kind: SourceKind = "free"
    values: list[Any] = Field(default_factory=list)
    action_id: str | None = None
    action_name: str | None = None
    action_params: dict[str, Any] = Field(default_factory=dict)
    catalog_type: str | None = None
    catalog_filter: str | None = None


class InputField(BaseModel):
    name: str
    type: str = "string"
    label: str = ""
    description: str = ""
    required: bool = False
    default: Any = None
    group: str | None = None
    source: ValueSource = Field(default_factory=ValueSource)


class OutputField(BaseModel):
    name: str
    type: str = "string"
    label: str = ""
    description: str = ""


class ExecutionLine(BaseModel):
    id: str
    kind: LineKind
    target_id: str
    target_name: str = ""
    target_path: str = ""
    name: str
    description: str = ""
    enabled: bool = True
    inputs: list[InputField] = Field(default_factory=list)
    outputs: list[OutputField] = Field(default_factory=list)
    show_system_logs: bool = False
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    def input_types(self) -> dict[str, str]:
        return {field.name: field.type for field in self.inputs}


class ExecutionRecord(BaseModel):
    id: str
    line_id: str
    line_name: str
    kind: LineKind
    target_id: str
    target_name: str = ""
    vcfa_execution_id: str | None = None
    state: str = "initializing"
    business_state: str | None = None
    current_item: str | None = None
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: list[dict[str, Any]] = Field(default_factory=list)
    logs: list[dict[str, Any]] = Field(default_factory=list)
    error: dict[str, Any] | None = None
    started_by: str = "anonyme"
    started_at: datetime = Field(default_factory=utc_now)
    ended_at: datetime | None = None
    refreshed_at: datetime | None = None

    @property
    def finished(self) -> bool:
        return self.state in FINAL_STATES


class MandateConfiguration(BaseModel):
    apiVersion: str = "oap-mandate/v1"
    kind: str = "MandateConfiguration"
    metadata: dict[str, Any] = Field(default_factory=dict)
    lines: list[ExecutionLine] = Field(default_factory=list)
