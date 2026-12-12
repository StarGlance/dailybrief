"""Settings loading, validation, migration, and user-facing Chinese mapping."""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from contracts import validate_instance
from models import normalize_url, parse_bilibili_mid, person_identity, safe_url
from paths import (
    ASSETS_DIR,
    atomic_write_text,
    last_good_settings_path,
    read_json,
    settings_path,
    write_json,
)

SETTINGS_VERSION = 4
MAX_PEOPLE = 100
MAX_ZONES = 30
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_TRUE_VALUES = {"1", "true", "yes", "on", "是", "开", "打开", "启用"}
_FALSE_VALUES = {"0", "false", "no", "off", "否", "关", "关闭", "禁用"}

SIZE_TIERS = {"省流量": "economy", "标准": "standard", "清晰": "hd"}
LAYOUTS = {"封面流": "standard", "杂志流": "magazine", "清单": "list"}
IMAGE_SIZES = {"小": "small", "中": "medium", "大": "large"}
THEME_FWD = {"深色": "dark", "浅色": "light"}
FONT_FWD = {"系统": "system", "宋体": "song", "黑体": "hei"}
LAYOUTS_REV = {v: k for k, v in LAYOUTS.items()}
SIZE_TIERS_REV = {value: key for key, value in SIZE_TIERS.items()}
IMAGE_SIZES_REV = {value: key for key, value in IMAGE_SIZES.items()}

# cn_full -> (forward map, forward fallback [None=passthrough], reverse map, reverse fallback)
_ENUM = {
    "外观.主题": (THEME_FWD, None, {"dark": "深色", "light": "浅色", "深色": "深色", "浅色": "浅色"}, "浅色"),
    "外观.字体": (FONT_FWD, None, {"system": "系统", "song": "宋体", "hei": "黑体"}, "系统"),
    "外观.图片尺寸": (IMAGE_SIZES, None, IMAGE_SIZES_REV, "大"),
    "内容.体积": (SIZE_TIERS, "standard", SIZE_TIERS_REV, "标准"),
    "内容.版式": (LAYOUTS, "standard", LAYOUTS_REV, "封面流"),
}

# Single source of truth: (cn_full, en_path, default_cast, user_cast, user_default).
_ROWS = [
    ("外观.主题", ("appearance", "theme"), None, None, None),
    ("外观.主色", ("appearance", "accent"), None, None, "#5aa9ff"),
    ("外观.字体", ("appearance", "font"), None, None, "system"),
    ("外观.列数", ("appearance", "columns"), int, None, 2),
    ("外观.图片", ("appearance", "images"), bool, None, True),
    ("外观.图片尺寸", ("appearance", "image_size"), None, None, "large"),
    ("内容.热榜条数", ("content", "hot_limit"), int, None, 10),
    ("内容.每人条数", ("content", "per_person"), int, None, 2),
    ("内容.入口天数", ("content", "entry_days"), int, None, 7),
    ("内容.保留天数", ("content", "retention_days"), int, None, 180),
    ("内容.归档天数", ("content", "archive_days"), int, None, 90),
    ("内容.体积", ("content", "size_tier"), None, None, "standard"),
    ("内容.标题", ("content", "title"), None, None, "信息总结"),
    ("内容.页脚", ("content", "footer"), None, None, ""),
    ("内容.版式", ("content", "layout"), None, None, "standard"),
    ("定时.时间", ("schedule", "time"), None, None, "08:00"),
    ("定时.启用", ("schedule", "enabled"), bool, bool, True),
    ("安全.允许HTTP", ("security", "allow_insecure_http"), bool, bool, False),
]
_SOURCE_KEYS = ("douyin_hot", "bilibili", "rss")
SETTING_MAP = {row[0]: row[1] for row in _ROWS}
SETTING_MAP.update({"源.%s" % key: ("sources", key) for key in _SOURCE_KEYS})


class ConfigError(ValueError):
    pass


def load_defaults() -> Dict[str, Any]:
    path = ASSETS_DIR / "defaults.json"
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ConfigError("defaults.json 顶层必须是对象")
    return data


# Backwards-compatible alias for callers still importing the private name.
_load_defaults = load_defaults


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def get_nested(data: Dict[str, Any], path: Tuple[str, ...], default: Any = None) -> Any:
    current: Any = data
    for key in path:
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
    return current


def set_nested(data: Dict[str, Any], path: Tuple[str, ...], value: Any) -> None:
    current = data
    for key in path[:-1]:
        if not isinstance(current.get(key), dict):
            current[key] = {}
        current = current[key]
    current[path[-1]] = value


def _default_user() -> Dict[str, Any]:
    return default_to_user(_load_defaults())


def migrate_user(user: Dict[str, Any]) -> Dict[str, Any]:
    """Fill old V3 shapes and bump the schema version without losing user values."""
    data = copy.deepcopy(user or {})
    version = data.get("version")
    if not isinstance(version, int):
        version = 3
    if version < 4:
        content = data.setdefault("内容", {})
        if isinstance(content, dict) and "归档天数" not in content:
            content["归档天数"] = 90
        data.setdefault("安全", {"允许HTTP": False})
        data["version"] = 4
    return data


def user_to_default(user: Dict[str, Any]) -> Dict[str, Any]:
    """Convert the Chinese 设置.json shape to the internal English shape."""
    if not user:
        return {}
    if "appearance" in user or "content" in user:
        return copy.deepcopy(user)
    result: Dict[str, Any] = {}
    for cn_full, en_path, _dcast, ucast, _default in _ROWS:
        cn_group, cn_key = cn_full.split(".", 1)
        source = user.get(cn_group) or {}
        if cn_key not in source:
            continue
        value = source[cn_key]
        if cn_full in _ENUM:
            fwd, fallback = _ENUM[cn_full][0], _ENUM[cn_full][1]
            value = fwd.get(value, value if fallback is None else fallback)
        if ucast is not None:
            value = ucast(value)
        set_nested(result, en_path, value)
    sources = user.get("源") or {}
    if sources:
        result["sources"] = dict(sources)
    if "分区" in user:
        result["zones"] = list(user.get("分区") or [])
    if "关注" in user:
        result["people"] = list(user.get("关注") or [])
    return result


def _user_value(config: Dict[str, Any], row: tuple) -> Any:
    cn_full, en_path, dcast, _ucast, default = row
    value = get_nested(config, en_path, default)
    if cn_full in _ENUM:
        rev, rev_default = _ENUM[cn_full][2], _ENUM[cn_full][3]
        value = rev.get(value, rev_default)
    if dcast is not None:
        value = dcast(value)
    return value


def default_to_user(config: Dict[str, Any]) -> Dict[str, Any]:
    """Convert internal English config to the Chinese 设置.json shape."""
    user: Dict[str, Any] = {
        "version": SETTINGS_VERSION,
        "_说明": "设置可在对话里改；也可以手改本文件，改坏会自动回退到上次可用配置。",
    }
    for group in ("外观", "内容", "定时", "安全"):
        user[group] = {
            row[0].split(".", 1)[1]: _user_value(config, row)
            for row in _ROWS if row[0].split(".", 1)[0] == group
        }
    sources = config.get("sources") or {}
    user["源"] = {key: bool(sources.get(key, True)) for key in _SOURCE_KEYS}
    user["分区"] = list(config.get("zones") or ["关注"])
    user["关注"] = list(config.get("people") or [])
    return user


def _semantic_errors(user: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    people = user.get("关注") or []
    if len(people) > MAX_PEOPLE:
        errors.append("关注对象不能超过 %d 个" % MAX_PEOPLE)
    zones = user.get("分区") or []
    if len(zones) > MAX_ZONES:
        errors.append("分区不能超过 %d 个" % MAX_ZONES)
    for index, person in enumerate(people):
        if not isinstance(person, dict):
            continue
        name = str(person.get("输入") or "").strip()
        if len(name) > 120:
            errors.append("关注[%d].输入 过长" % index)
    schedule = user.get("定时") or {}
    if schedule.get("时间") and not TIME_RE.match(str(schedule["时间"])):
        errors.append("定时.时间 必须是 HH:MM")
    accent = (user.get("外观") or {}).get("主色")
    if accent and not COLOR_RE.match(str(accent)):
        errors.append("外观.主色 必须是 #RRGGBB")
    return errors


def identity_warnings(user: Dict[str, Any]) -> List[str]:
    """Follows whose identity cannot be resolved without guessing a name.

    Non-fatal on load (a hand-edited file must never be reset to defaults),
    fatal on save so a follow without UID/feed URL cannot be written back.
    """
    warnings: List[str] = []
    for index, person in enumerate(user.get("关注") or []):
        if not isinstance(person, dict):
            continue
        label = str(person.get("输入") or "").strip() or "关注[%d]" % index
        platform = str(person.get("平台") or "")
        if platform == "bilibili":
            candidates = (person.get("id"), person.get("url"), label)
            if not any(parse_bilibili_mid(value) for value in candidates):
                warnings.append("%s：B 站关注缺少可解析的 UID 或空间链接" % label)
        elif platform == "rss":
            if not safe_url(person.get("url") or label):
                warnings.append("%s：RSS 关注缺少 http/https 订阅地址" % label)
        else:
            warnings.append("%s：未知平台 %s" % (label, platform or "（空）"))
    return warnings


def validate_user(user: Dict[str, Any], strict_identity: bool = False) -> List[str]:
    if not isinstance(user, dict):
        return ["设置.json 顶层必须是对象"]
    errors = validate_instance(user, "settings.schema.json")
    errors = errors + _semantic_errors(user)
    if strict_identity:
        errors = errors + identity_warnings(user)
    return errors[:12]


def _normalize_full_user(user: Dict[str, Any]) -> Dict[str, Any]:
    data = migrate_user(user)
    return deep_merge(_default_user(), data)


def load_config(workspace: Path) -> Tuple[Dict[str, Any], str, str]:
    """Return (config, source, warning). Never overwrites a broken settings file."""
    defaults = _load_defaults()
    user_path = settings_path(workspace)
    if not user_path.exists():
        return defaults, "defaults", ""
    try:
        user = read_json(user_path)
        user = _normalize_full_user(user)
        errors = validate_user(user)
        if errors:
            raise ConfigError("；".join(errors[:3]))
        config = deep_merge(defaults, user_to_default(user))
        write_json(last_good_settings_path(workspace), default_to_user(config))
        # Identity gaps are reported, never repaired by resetting the file.
        issues = identity_warnings(user)
        warning = ("关注身份不完整：%s" % "；".join(issues[:3])) if issues else ""
        return config, "settings" if user.get("version") == SETTINGS_VERSION else "migrated", warning
    except Exception as exc:
        last_good = last_good_settings_path(workspace)
        if last_good.exists():
            try:
                user = _normalize_full_user(read_json(last_good))
                errors = validate_user(user)
                if not errors:
                    return deep_merge(defaults, user_to_default(user)), "last-good", str(exc)
            except Exception:
                pass
        return defaults, "defaults", "设置.json 无法读取，已使用默认值：%s" % exc


def save_config(workspace: Path, config: Dict[str, Any]) -> Path:
    user = default_to_user(config)
    errors = validate_user(user, strict_identity=True)
    if errors:
        raise ConfigError("；".join(errors[:3]))
    target = settings_path(workspace)
    atomic_write_text(target, json.dumps(user, ensure_ascii=False, indent=2) + "\n")
    write_json(last_good_settings_path(workspace), user)
    return target


def settings_version(workspace: Path) -> Optional[int]:
    """Raw version read from 设置.json; None when absent or unreadable."""
    path = settings_path(workspace)
    if not path.exists():
        return None
    try:
        data = read_json(path)
    except Exception:
        return None
    version = data.get("version")
    return version if isinstance(version, int) else None


def _parse_value(value: str, default: Any) -> Any:
    if isinstance(default, bool):
        text = str(value).strip().lower()
        if text in _TRUE_VALUES:
            return True
        if text in _FALSE_VALUES:
            return False
        raise ConfigError("布尔值只能是 true/false（或 是/否）：%s" % value)
    if isinstance(default, int):
        return int(str(value).strip())
    return str(value).strip()


def _normalize_enum(key: str, value: Any) -> Any:
    spec = _ENUM.get(key)
    if spec is None:
        return value
    return spec[0].get(str(value), value)


def set_setting(config: Dict[str, Any], key: str, value: str) -> Any:
    if key not in SETTING_MAP:
        raise ConfigError("未知设置项：%s" % key)
    path = SETTING_MAP[key]
    default = get_nested(config, path, "")
    parsed = _normalize_enum(key, _parse_value(value, default))
    set_nested(config, path, parsed)
    return parsed


def unset_setting(config: Dict[str, Any], key: str) -> Any:
    if key not in SETTING_MAP:
        raise ConfigError("未知设置项：%s" % key)
    defaults = _load_defaults()
    path = SETTING_MAP[key]
    default = get_nested(defaults, path, "")
    set_nested(config, path, copy.deepcopy(default))
    return default


def _describe_people(people: List[Dict[str, Any]]) -> str:
    parts: List[str] = []
    for person in people[:5]:
        label = str(person.get("输入") or "")
        ident = str(person.get("id") or person.get("url") or "")
        if ident and ident != label:
            parts.append("%s（%s）" % (label or "未命名", ident))
        else:
            parts.append(label or ident or "未命名")
    return "、".join(parts)


def find_people(
    config: Dict[str, Any],
    name: str = "",
    uid: str = "",
    url: str = "",
) -> List[Dict[str, Any]]:
    """Exact identity match: uid, then URL, then display name.

    The name is display-only, so it is consulted only when neither uid nor URL
    was given; otherwise two people sharing a name would match each other.
    """
    name = (name or "").strip()
    uid = (uid or "").strip()
    url_key = normalize_url(url) if (url or "").strip() else ""
    matches: List[Dict[str, Any]] = []
    for person in config.get("people") or []:
        if uid:
            if str(person.get("id") or "") == uid:
                matches.append(person)
            continue
        if url_key:
            # A space URL may arrive bare, with tracking parameters, or as a
            # UID-only follow without a url field: compare the parsed UID first.
            mid = parse_bilibili_mid(url)
            if mid and str(person.get("id") or "") == mid:
                matches.append(person)
                continue
            candidate = normalize_url(person.get("url") or person.get("输入") or "")
            if candidate and candidate == url_key:
                matches.append(person)
            continue
        if name and str(person.get("输入") or "") == name:
            matches.append(person)
    return matches


def _person_identity(person: Dict[str, Any], platform: str) -> str:
    """One implementation, shared with sources and compose."""
    return person_identity(
        platform,
        str(person.get("id") or ""),
        str(person.get("url") or person.get("输入") or ""),
    )


def add_person(
    config: Dict[str, Any],
    name: str = "",
    uid: str = "",
    url: str = "",
    zone: str = "关注",
    platform: str = "bilibili",
) -> Dict[str, Any]:
    """Add or update one follow, keyed by UID (Bilibili) or URL (RSS).

    Names are display values only: the same name under two UIDs/URLs is two
    follows, and re-adding an existing identity renames it instead of adding.
    """
    name = (name or "").strip()
    uid = (uid or "").strip()
    url = (url or "").strip()
    if platform not in ("bilibili", "rss"):
        raise ConfigError("平台只能是 bilibili 或 rss")
    if platform == "bilibili":
        if not (name or uid or url):
            raise ConfigError("至少给一个名字、UID 或主页链接")
        mid = parse_bilibili_mid(uid or url or name)
        if not mid:
            raise ConfigError("B 站关注需要 UID 或空间链接（space.bilibili.com/<mid>）")
        uid = mid
        identity = uid
    else:
        feed = safe_url(url or name)
        if not feed:
            raise ConfigError("RSS 关注需要 http/https 订阅地址（--url）")
        url = feed
        identity = normalize_url(feed)
        if not identity:
            raise ConfigError("RSS 地址不合法")
    if len(name) > 120 or len(url) > 2048 or len(zone) > 40:
        raise ConfigError("名字、链接或分区过长")
    zones = config.setdefault("zones", ["关注"])
    if zone not in zones:
        if len(zones) >= MAX_ZONES:
            raise ConfigError("分区不能超过 %d 个" % MAX_ZONES)
        zones.append(zone)
    people = config.setdefault("people", [])
    matches = [
        person
        for person in people
        if person.get("平台") == platform and _person_identity(person, platform) == identity
    ]
    if matches:
        person = matches[0]
        if name:
            person["输入"] = name
        person["分区"] = zone
        person["启用"] = True
        if url:
            person["url"] = url
        return person
    if len(people) >= MAX_PEOPLE:
        raise ConfigError("关注对象不能超过 %d 个" % MAX_PEOPLE)
    person = {"平台": platform, "输入": name or url or uid, "分区": zone, "启用": True}
    if uid:
        person["id"] = uid
    if url:
        person["url"] = url
    people.append(person)
    return person


def remove_person(config: Dict[str, Any], name: str = "", uid: str = "", url: str = "") -> int:
    """Remove one follow by UID/URL; a name matching several is an error."""
    if not (name or uid or url):
        raise ConfigError("请用名称、UID 或订阅地址指定要删除的关注")
    matches = find_people(config, name=name, uid=uid, url=url)
    if len(matches) > 1:
        raise ConfigError(
            "匹配到 %d 个同名关注，请用 --uid 或 --url 指定：%s"
            % (len(matches), _describe_people(matches))
        )
    if not matches:
        return 0
    target = matches[0]
    people = config.setdefault("people", [])
    config["people"] = [person for person in people if person is not target]
    return 1


def move_person(
    config: Dict[str, Any],
    name: str = "",
    zone: str = "",
    uid: str = "",
    url: str = "",
) -> bool:
    """Move one follow to another zone; ambiguous names are an error."""
    if not zone:
        raise ConfigError("请给出目标分区")
    if not (name or uid or url):
        raise ConfigError("请用名称、UID 或订阅地址指定要移动的关注")
    matches = find_people(config, name=name, uid=uid, url=url)
    if len(matches) > 1:
        raise ConfigError(
            "匹配到 %d 个同名关注，请用 --uid 或 --url 指定：%s"
            % (len(matches), _describe_people(matches))
        )
    if not matches:
        return False
    person = matches[0]
    person["分区"] = zone
    zones = config.setdefault("zones", ["关注"])
    if zone not in zones:
        if len(zones) >= MAX_ZONES:
            raise ConfigError("分区不能超过 %d 个" % MAX_ZONES)
        zones.append(zone)
    return True


def add_zone(config: Dict[str, Any], zone: str) -> bool:
    zones = config.setdefault("zones", ["关注"])
    if zone in zones:
        return False
    if len(zones) >= MAX_ZONES:
        raise ConfigError("分区不能超过 %d 个" % MAX_ZONES)
    zones.append(zone)
    return True


def remove_zone(config: Dict[str, Any], zone: str) -> bool:
    zones = config.setdefault("zones", ["关注"])
    if zone == "关注" or zone not in zones:
        return False
    zones.remove(zone)
    for person in config.setdefault("people", []):
        if person.get("分区") == zone:
            person["分区"] = "关注"
    return True


def rename_zone(config: Dict[str, Any], old: str, new: str) -> bool:
    zones = config.setdefault("zones", ["关注"])
    if old not in zones or not new:
        return False
    zones[zones.index(old)] = new
    for person in config.setdefault("people", []):
        if person.get("分区") == old:
            person["分区"] = new
    return True


def import_v2(config: Dict[str, Any], v2_path: Path) -> Tuple[int, int]:
    """Best-effort import of v2 names. Returns (imported, skipped)."""
    state_file = v2_path / "state.json"
    if not state_file.exists():
        raise ConfigError("找不到 v2 的 state.json：%s" % state_file)
    state = read_json(state_file)
    ups = state.get("ups") or {}
    count = 0
    skipped = 0
    for name, info in ups.items():
        uid = str((info or {}).get("uid") or "")
        try:
            add_person(config, name=name, uid=uid, zone="关注")
            count += 1
        except ConfigError:
            skipped += 1
            continue
    return count, skipped
