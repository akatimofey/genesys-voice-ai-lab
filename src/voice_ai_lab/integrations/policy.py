"""Static approval, validation and projection shared by tool integrations."""

import json
import re
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

from ..configuration import read_secret_file
from ..contracts import ToolSpec

ARGUMENT_BYTES = 4096
SCHEMA_BYTES = 8192
RESPONSE_BYTES = 65_536
OPERATION_SECONDS = 5.0
TOKEN = re.compile(r"[A-Za-z0-9_-]{1,64}")
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
BEARER = re.compile(r"[A-Za-z0-9._~+/-]{1,4096}=*")

_COMMON_SCHEMA_KEYS = {"type", "description", "title", "enum", "const"}
_TYPE_SCHEMA_KEYS = {
    "object": {"properties", "required", "additionalProperties"},
    "array": {"items", "minItems", "maxItems", "uniqueItems"},
    "string": {"minLength", "maxLength", "x-mcp-header"},
    "integer": {"minimum", "maximum", "x-mcp-header"},
    "number": {"minimum", "maximum"},
    "boolean": {"x-mcp-header"},
    "null": set(),
}


class ToolError(Exception):
    """A message safe to forward to the model as a generic tool failure."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def object_value(value: Any, reason: str) -> dict:
    if not isinstance(value, dict):
        raise ToolError(reason)
    return value


def list_value(value: Any, maximum: int, reason: str) -> list:
    if not isinstance(value, list) or len(value) > maximum:
        raise ToolError(reason)
    return value


def match_string(value: Any, pattern: re.Pattern, reason: str) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ToolError(reason)
    return value


def section(config: Mapping, key: str) -> dict | None:
    entry = object_value(config.get(key, {}), "invalid_tool_config")
    enabled = entry.get("enabled", False)
    if type(enabled) is not bool:
        raise ToolError("invalid_tool_config")
    return entry if enabled else None


def load_secret(entry: dict, key: str, environ: Mapping[str, str]) -> str:
    env_key, file_key = f"{key}_env", f"{key}_file"
    if file_key in entry:
        path = entry[file_key]
        if env_key in entry or not isinstance(path, str) or not 1 <= len(path) <= 1024 or "\0" in path:
            raise ToolError("invalid_tool_config")
        candidate = Path(path)
        if not candidate.is_absolute():
            raise ToolError("invalid_tool_config")
        try:
            return read_secret_file(candidate)
        except ValueError:
            raise ToolError("tool_credential_unavailable") from None
    name = match_string(entry.get(env_key), ENV_NAME, "invalid_tool_config")
    secret = environ.get(name)
    if not isinstance(secret, str) or not 1 <= len(secret) <= 4096:
        raise ToolError("tool_credential_unavailable")
    if not secret.isascii() or not all(32 < ord(char) < 127 for char in secret):
        raise ToolError("tool_credential_unavailable")
    return secret


def _unique_pairs(pairs: list[tuple]) -> dict:
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError
        value[key] = item
    return value


def _reject_constant(_value: str) -> None:
    raise ValueError


def parse_object(body: bytes | str) -> dict:
    try:
        body = body.decode("utf-8") if isinstance(body, bytes) else body
        value = json.loads(
            body, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant
        )
    except (ValueError, RecursionError):
        raise ToolError("invalid_tool_response") from None
    return object_value(value, "invalid_tool_response")


def _json_size(value: Any, reason: str) -> int:
    try:
        return len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (ValueError, TypeError, RecursionError):
        raise ToolError(reason) from None


def validate_schema(schema: Any, *, allow_headers: bool = False) -> dict:
    reason = "invalid_tool_schema"
    schema = object_value(schema, reason)
    if schema.get("type") != "object" or _json_size(schema, reason) > SCHEMA_BYTES:
        raise ToolError(reason)
    _check_schema_node(schema, 0, allow_headers)
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError:
        raise ToolError(reason) from None
    return deepcopy(schema)


def _check_schema_node(schema: Any, depth: int, allow_headers: bool) -> None:
    reason = "invalid_tool_schema"
    node = object_value(schema, reason)
    kind = node.get("type")
    if depth > 4 or not isinstance(kind, str) or kind not in _TYPE_SCHEMA_KEYS:
        raise ToolError(reason)
    if node.keys() - (_COMMON_SCHEMA_KEYS | _TYPE_SCHEMA_KEYS[kind]):
        raise ToolError(reason)
    if "x-mcp-header" in node and not allow_headers:
        raise ToolError(reason)
    if kind == "object":
        properties = object_value(node.get("properties", {}), reason)
        if len(properties) > 24 or node.get("additionalProperties") is not False:
            raise ToolError(reason)
        required = list_value(node.get("required", []), 24, reason)
        if any(not isinstance(key, str) or key not in properties for key in required):
            raise ToolError(reason)
        for key, child in properties.items():
            match_string(key, TOKEN, reason)
            _check_schema_node(child, depth + 1, allow_headers)
    elif kind == "array":
        if not isinstance(node.get("maxItems"), int) or not 0 <= node["maxItems"] <= 32:
            raise ToolError(reason)
        _check_schema_node(node.get("items"), depth + 1, False)


@dataclass(frozen=True)
class ToolPolicy:
    name: str
    description: str
    parameters: dict
    fields: tuple[str, ...]

    @classmethod
    def from_config(cls, config: dict, *, allow_headers: bool = False) -> "ToolPolicy":
        reason = "invalid_tool_config"
        name = match_string(config.get("name"), TOKEN, reason)
        description = config.get("description")
        if not isinstance(description, str) or not 1 <= len(description) <= 240:
            raise ToolError(reason)
        fields = tuple(
            match_string(field, TOKEN, reason)
            for field in list_value(config.get("result_fields"), 12, reason)
        )
        if not fields or len(set(fields)) != len(fields):
            raise ToolError(reason)
        parameters = validate_schema(config.get("parameters"), allow_headers=allow_headers)
        return cls(name, description, parameters, fields)

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, _model_schema(self.parameters))

    def validate(self, arguments: dict) -> None:
        reason = "invalid_tool_arguments"
        object_value(arguments, reason)
        if _json_size(arguments, reason) > ARGUMENT_BYTES:
            raise ToolError(reason)
        if not Draft202012Validator(self.parameters).is_valid(arguments):
            raise ToolError(reason)

    def project(self, payload: dict) -> dict:
        payload = object_value(payload, "invalid_tool_response")
        result = {field: payload[field] for field in self.fields if field in payload}
        for value in result.values():
            if type(value) not in (str, int, float, bool, type(None)):
                raise ToolError("invalid_tool_response")
            if isinstance(value, str) and (
                len(value) > 256 or any(not char.isprintable() for char in value)
            ):
                raise ToolError("invalid_tool_response")
        if not result or _json_size(result, "invalid_tool_response") > ARGUMENT_BYTES:
            raise ToolError("invalid_tool_response")
        return result


def _model_schema(node: dict) -> dict:
    result = {key: deepcopy(value) for key, value in node.items() if key != "x-mcp-header"}
    if "properties" in node:
        result["properties"] = {
            key: _model_schema(value) for key, value in node["properties"].items()
        }
    if "items" in node:
        result["items"] = _model_schema(node["items"])
    return result
