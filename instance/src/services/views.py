from typing import Any

from instance.src.store.models import ExecutionLine
from instance.src.vcfa.types import parse_type


def line_view(line: ExecutionLine | dict[str, Any]) -> dict[str, Any]:
    """Ligne sérialisée avec, pour chaque entrée et sortie, l'analyse de son type vRO."""
    data = line.model_dump(mode="json") if isinstance(line, ExecutionLine) else dict(line)
    for field in data.get("inputs") or []:
        field["type_info"] = parse_type(field.get("type")).describe()
    for field in data.get("outputs") or []:
        field["type_info"] = parse_type(field.get("type")).describe()
    return data
