"""Analyse des types vRO (chaînes du type "Array/VC:VirtualMachine").

Formes rencontrées dans les exports GRDF :
- scalaires : string, Text, SecureString, EncryptedString, number, boolean, Date,
  Properties, Any, Path, Regexp, MimeAttachment, void
- objets de plugin : "VC:VirtualMachine", "REST:RESTHost", "PowerShell:PowerShellHost"
- objets système : ConfigurationElement, ResourceElement, Workflow, Action...
- composites : "CompositeType(cmd:string,arg:string):CommandLine"
- tableaux : préfixe "Array/" devant n'importe laquelle des formes ci-dessus
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Kind = Literal[
    "string", "text", "secure-string", "encrypted-string", "number", "boolean", "date", "regex",
    "properties", "any", "path", "sdk-object", "composite", "mime-attachment", "void", "unknown",
]

_SCALARS: dict[str, Kind] = {
    "string": "string",
    "text": "text",
    "securestring": "secure-string",
    "encryptedstring": "encrypted-string",
    "number": "number",
    "boolean": "boolean",
    "date": "date",
    "regexp": "regex",
    "properties": "properties",
    "any": "any",
    "path": "path",
    "mimeattachment": "mime-attachment",
    "void": "void",
}

SYSTEM_OBJECTS = {
    "ConfigurationElement", "ConfigurationElementCategory", "ResourceElement", "ResourceElementCategory",
    "Workflow", "WorkflowCategory", "WorkflowToken", "Action", "Task", "Policy", "PolicyTemplate",
    "LdapUser", "LdapGroup", "LdapUserGroup", "LdapElement",
}


class CompositeField(BaseModel):
    name: str
    type: "VroType"


class VroType(BaseModel):
    raw: str
    kind: Kind
    is_array: bool = False
    item: "VroType | None" = None
    namespace: str | None = None
    object_type: str | None = None
    composite_name: str | None = None
    fields: list[CompositeField] = Field(default_factory=list)

    @property
    def sdk_type(self) -> str | None:
        if self.kind != "sdk-object":
            return None
        return f"{self.namespace}:{self.object_type}" if self.namespace and self.namespace != "System" else self.object_type

    @property
    def widget(self) -> str:
        if self.is_array:
            return "list"
        return {
            "string": "text", "text": "textarea", "secure-string": "password", "encrypted-string": "password",
            "number": "number", "boolean": "toggle", "date": "datetime", "regex": "text", "properties": "keyvalue",
            "any": "text", "path": "text", "sdk-object": "object", "composite": "composite",
            "mime-attachment": "file", "void": "none", "unknown": "text",
        }[self.kind]

    def describe(self) -> dict:
        return {
            "raw": self.raw,
            "kind": self.kind,
            "widget": self.widget,
            "is_array": self.is_array,
            "item": self.item.describe() if self.item else None,
            "sdk_type": self.sdk_type,
            "namespace": self.namespace,
            "composite_name": self.composite_name,
            "fields": [{"name": field.name, "type": field.type.describe()} for field in self.fields],
            "supported": self.kind != "unknown" and (self.item is None or self.item.kind != "unknown"),
        }


def _split_top_level(text: str) -> list[str]:
    parts, depth, current = [], 0, []
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    if current:
        parts.append("".join(current))
    return [part.strip() for part in parts if part.strip()]


def _parse_composite(raw: str) -> VroType:
    # CompositeType(a:string,b:Array/number):Name
    inner_start = raw.index("(") + 1
    depth, inner_end = 1, inner_start
    while inner_end < len(raw) and depth:
        if raw[inner_end] == "(":
            depth += 1
        elif raw[inner_end] == ")":
            depth -= 1
        inner_end += 1
    inner = raw[inner_start:inner_end - 1]
    rest = raw[inner_end:]
    name = rest[1:] if rest.startswith(":") else None
    fields = []
    for part in _split_top_level(inner):
        field_name, _, field_type = part.partition(":")
        fields.append(CompositeField(name=field_name.strip(), type=parse_type(field_type.strip() or "string")))
    return VroType(raw=raw, kind="composite", composite_name=name, fields=fields)


def parse_type(raw: str | None) -> VroType:
    text = (raw or "string").strip()
    if text.lower().startswith("array/"):
        item = parse_type(text[6:])
        return VroType(raw=text, kind=item.kind, is_array=True, item=item)
    if text.lower() == "array":
        item = parse_type("Any")
        return VroType(raw=text, kind="any", is_array=True, item=item)
    if text.startswith("CompositeType("):
        return _parse_composite(text)
    scalar = _SCALARS.get(text.lower())
    if scalar:
        return VroType(raw=text, kind=scalar)
    if ":" in text:
        namespace, _, object_type = text.partition(":")
        return VroType(raw=text, kind="sdk-object", namespace=namespace, object_type=object_type)
    if text in SYSTEM_OBJECTS:
        return VroType(raw=text, kind="sdk-object", namespace="System", object_type=text)
    return VroType(raw=text, kind="unknown")


CompositeField.model_rebuild()
VroType.model_rebuild()
