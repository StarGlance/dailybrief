"""A tiny zero-dependency JSON Schema subset used at runtime boundaries.

Supported: local $ref, type, required, properties, additionalProperties,
enum, minimum, maximum, minLength, maxLength, minItems, maxItems, pattern,
items, anyOf. This is intentionally not a general JSON Schema implementation.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "assets" / "schema"


class ContractError(ValueError):
    pass


@lru_cache(maxsize=8)
def _load(name: str) -> Dict[str, Any]:
    path = SCHEMA_DIR / name
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ContractError("schema 顶层不是对象：%s" % name)
    return data


def _resolve(ref: str, root: Dict[str, Any]) -> Dict[str, Any]:
    if not ref.startswith("#/"):
        raise ContractError("只支持本地 $ref：%s" % ref)
    node: Any = root
    for part in ref[2:].split("/"):
        if not isinstance(node, dict) or part not in node:
            raise ContractError("无法解析 $ref：%s" % ref)
        node = node[part]
    if not isinstance(node, dict):
        raise ContractError("$ref 目标不是对象：%s" % ref)
    return node


def _type_ok(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def _validate(value: Any, schema: Dict[str, Any], root: Dict[str, Any], path: str, errors: List[str]) -> None:
    if not isinstance(schema, dict):
        return
    if "$ref" in schema:
        _validate(value, _resolve(str(schema["$ref"]), root), root, path, errors)
        return
    if "anyOf" in schema:
        matched = False
        for option in schema.get("anyOf") or []:
            trial: List[str] = []
            _validate(value, option, root, path, trial)
            if not trial:
                matched = True
                break
        if not matched:
            errors.append("%s 不匹配 anyOf" % path)
        return
    expected = schema.get("type")
    if expected and not _type_ok(value, str(expected)):
        errors.append("%s 应为 %s" % (path, expected))
        return
    if "enum" in schema and value not in (schema.get("enum") or []):
        errors.append("%s 不在允许值内" % path)
    if isinstance(value, str):
        if "minLength" in schema and len(value) < int(schema["minLength"]):
            errors.append("%s 过短" % path)
        if "maxLength" in schema and len(value) > int(schema["maxLength"]):
            errors.append("%s 过长" % path)
        if schema.get("pattern") and not re.search(str(schema["pattern"]), value):
            errors.append("%s 格式不合法" % path)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append("%s 小于下限" % path)
        if "maximum" in schema and value > schema["maximum"]:
            errors.append("%s 大于上限" % path)
    if isinstance(value, list):
        if "minItems" in schema and len(value) < int(schema["minItems"]):
            errors.append("%s 条目过少" % path)
        if "maxItems" in schema and len(value) > int(schema["maxItems"]):
            errors.append("%s 条目过多" % path)
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for index, item in enumerate(value):
                _validate(item, item_schema, root, "%s[%d]" % (path, index), errors)
    if isinstance(value, dict):
        required = schema.get("required") or []
        for key in required:
            if key not in value:
                errors.append("%s 缺少字段 %s" % (path, key))
        properties = schema.get("properties") or {}
        for key, child in value.items():
            if key in properties:
                _validate(child, properties[key], root, "%s.%s" % (path, key), errors)
            elif schema.get("additionalProperties") is False:
                errors.append("%s 含未知字段 %s" % (path, key))


def validate_instance(instance: Any, schema_name: str, definition: Optional[str] = None) -> List[str]:
    root = _load(schema_name)
    schema: Dict[str, Any] = root
    if definition:
        if definition not in (root.get("$defs") or {}):
            raise ContractError("schema 中没有定义：%s" % definition)
        schema = {"$ref": "#/$defs/%s" % definition}
    errors: List[str] = []
    _validate(instance, schema, root, "$", errors)
    return errors[:12]
