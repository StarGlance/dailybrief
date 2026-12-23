"""JSON Schema 校验适配器（jsonschema Draft 2020-12）。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from jsonschema import Draft202012Validator, FormatChecker

from domain.errors import SchemaError
from shared import paths

_CACHE: Dict[str, Draft202012Validator] = {}
_FORMAT_CHECKER = FormatChecker()


def require_datetime_checker() -> FormatChecker:
    """缺 rfc3339-validator 时 jsonschema 会静默放行；这里把缺依赖变成明确错误。"""
    if "date-time" not in _FORMAT_CHECKER.checkers:
        raise SchemaError("缺少 date-time 格式校验依赖：请安装 requirements.lock 中的 rfc3339-validator")
    return _FORMAT_CHECKER


def schema_dir(base: Optional[Path] = None) -> Path:
    return paths.schemas_dir(base)


def schema_path(name: str, base: Optional[Path] = None) -> Path:
    if not name.endswith(".schema.json"):
        name = "%s.schema.json" % name
    return schema_dir(base) / name


def load_schema(name: str, base: Optional[Path] = None) -> Dict[str, Any]:
    import json

    path = schema_path(name, base)
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError) as exc:
        raise SchemaError("Schema 无法读取：%s（%s）" % (path.name, exc)) from exc


def validator_for(name: str, base: Optional[Path] = None) -> Draft202012Validator:
    path = schema_path(name, base)
    cache_key = str(path.resolve()) if path.exists() else str(path)
    cached = _CACHE.get(cache_key)
    if cached is not None:
        return cached
    schema = load_schema(name, base)
    try:
        Draft202012Validator.check_schema(schema)
    except Exception as exc:  # jsonschema.SchemaError 或 ValueError
        raise SchemaError("Schema 本身不合法：%s（%s）" % (path.name, exc)) from exc
    validator = Draft202012Validator(schema, format_checker=require_datetime_checker())
    _CACHE[cache_key] = validator
    return validator


def validate(name: str, data: Any, base: Optional[Path] = None) -> Any:
    validator = validator_for(name, base)
    errors = sorted(validator.iter_errors(data), key=lambda err: list(err.absolute_path))
    if errors:
        first = errors[0]
        where = "/".join(str(part) for part in first.absolute_path) or "(root)"
        raise SchemaError("%s 校验失败：%s：%s" % (name, where, first.message))
    return data
