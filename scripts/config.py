import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import limits
import paths
from models import clean_text, normalize_url, now_iso, parse_bilibili_mid, person_identity, rss_feed_key, safe_timestamp, safe_url

SETTING_HOT = "热榜条数"
SETTING_PER_PERSON = "每人条数"
SETTING_RETENTION = "保留天数"
SETTING_COVERS = "封面"
SETTING_HIDE_STALE = "未更新不显示封面"
SETTING_TIME = "定时.时间"
SETTING_KEYS = (SETTING_HOT, SETTING_PER_PERSON, SETTING_RETENTION, SETTING_COVERS, SETTING_HIDE_STALE, SETTING_TIME)
SETTING_RULES = {
    SETTING_HOT: ("int", limits.HOT_LIMIT_MIN, limits.HOT_LIMIT_MAX),
    SETTING_PER_PERSON: ("int", limits.PER_PERSON_MIN, limits.PER_PERSON_MAX),
    SETTING_RETENTION: ("int", limits.RETENTION_MIN, limits.RETENTION_MAX),
    SETTING_COVERS: ("bool",),
    SETTING_HIDE_STALE: ("bool",),
    SETTING_TIME: ("time",),
}
DEFAULT_SETTINGS = {
    SETTING_HOT: 10, SETTING_PER_PERSON: 2, SETTING_RETENTION: 30,
    SETTING_COVERS: True, SETTING_HIDE_STALE: False, SETTING_TIME: "08:00",
}
PLATFORMS = ("bilibili", "rss")
PLATFORM_LABELS = {"bilibili": "B站", "rss": "RSS"}
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
TRUE_WORDS = frozenset({"true", "1", "on", "yes", "y", "开", "是", "启用"})
FALSE_WORDS = frozenset({"false", "0", "off", "no", "n", "关", "否", "停用"})
MAX_NAME = 80
MAX_ZONE_NAME = 40
MAX_PEOPLE = 200
MAX_ZONES = 40

class ConfigError(ValueError):
    pass

def default_config() -> Dict[str, Any]:
    return {
        "version": 1,
        "onboarding": {
            "schema_version": 1, "menu_version": 1, "seen_at": "", "awaiting_choice": False,
            "awaiting_since": "", "choice": None, "chosen_at": "",
        },
        "settings": dict(DEFAULT_SETTINGS),
        "people": [],
        "zones": [],
    }

def _fail(where: str, message: str) -> None:
    raise ConfigError("%s：%s" % (where, message))

def _as_int(value: Any, where: str, low: int, high: int) -> int:
    if isinstance(value, bool):
        _fail(where, "必须是整数")
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        _fail(where, "必须是整数（当前 %r）" % (value,))
    if number < low or number > high:
        _fail(where, "必须在 %d–%d 之间（当前 %d）" % (low, high, number))
    return number

def _as_bool(value: Any, where: str) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in TRUE_WORDS:
        return True
    if text in FALSE_WORDS:
        return False
    _fail(where, "必须是 true 或 false（当前 %r）" % (value,))

def _as_time(value: Any, where: str) -> str:
    text = str(value or "").strip()
    if not TIME_RE.match(text):
        _fail(where, "必须是 HH:MM（00:00–23:59，当前 %r）" % (value,))
    return text

def _as_name(value: Any, where: str, limit: int = MAX_NAME) -> str:
    text = clean_text(value, limit)
    if not text:
        _fail(where, "不能为空")
    return text

def _as_str(value: Any, default: str = "") -> str:
    return str(value if value is not None else default)

def _field(where: str, name: str) -> str:
    return "%s.%s" % (where, name) if where else name

def _normalize_person(row: Dict[str, Any], where: str, require_name: bool = True) -> Tuple[Dict[str, Any], str]:
    platform = str(row.get("platform") or "").strip().lower()
    if platform not in PLATFORMS:
        _fail(_field(where, "platform"), "必须是 bilibili 或 rss（当前 %r）" % (row.get("platform"),))
    enabled = row.get("enabled", True)
    if not isinstance(enabled, bool):
        _fail(_field(where, "enabled"), "必须是 true 或 false")
    name = _as_name(row.get("name"), _field(where, "name")) if require_name else clean_text(row.get("name"), MAX_NAME)
    if platform == "bilibili":
        uid = parse_bilibili_mid(row.get("uid")) or parse_bilibili_mid(row.get("url"))
        if not uid:
            _fail(_field(where, "uid"), "B 站必须填数字 UID 或空间链接")
        return {"platform": "bilibili", "name": name or "UP %s" % uid, "uid": uid, "enabled": enabled}, "bilibili:%s" % uid
    url = str(row.get("url") or "").strip()
    if not url:
        _fail(_field(where, "url"), "RSS 必须填订阅地址")
    if not safe_url(url):
        _fail(_field(where, "url"), "不是合法的 http/https 地址")
    if not url.lower().startswith("https://"):
        _fail(_field(where, "url"), "只支持 https 订阅地址（当前 %r）" % (url[:60],))
    key = rss_feed_key(url)
    if not key:
        _fail(_field(where, "url"), "无法解析订阅地址")
    return {"platform": "rss", "name": name or key, "url": normalize_url(url), "enabled": enabled}, "rss:%s" % key

def _validate_onboarding(data: Dict[str, Any]) -> Dict[str, Any]:
    raw = data.get("onboarding") or {}
    if not isinstance(raw, dict):
        _fail("onboarding", "必须是对象")
    onboarding = {
        "schema_version": 1,
        "menu_version": _as_int(raw.get("menu_version", 1), "onboarding.menu_version", 1, 99),
        "seen_at": _as_str(raw.get("seen_at")),
        "awaiting_choice": bool(raw.get("awaiting_choice", False)),
        "awaiting_since": _as_str(raw.get("awaiting_since")),
        "choice": None,
        "chosen_at": _as_str(raw.get("chosen_at")),
    }
    choice = raw.get("choice")
    if choice is not None:
        try:
            number = int(choice)
        except (TypeError, ValueError):
            _fail("onboarding.choice", "必须是 1–8 或 null")
        if number < 1 or number > 8:
            _fail("onboarding.choice", "必须是 1–8 或 null")
        onboarding["choice"] = number
    return onboarding

def _setting_value(key: str, value: Any, where: str) -> Any:
    rule = SETTING_RULES[key]
    if rule[0] == "int":
        return _as_int(value, where, rule[1], rule[2])
    if rule[0] == "bool":
        return _as_bool(value, where)
    return _as_time(value, where)

def _validate_settings(data: Dict[str, Any]) -> Dict[str, Any]:
    raw = data.get("settings") or {}
    if not isinstance(raw, dict):
        _fail("settings", "必须是对象")
    settings = dict(DEFAULT_SETTINGS)
    for key in SETTING_KEYS:
        settings[key] = _setting_value(key, raw.get(key, settings[key]), "settings.%s" % key)
    return settings

def _validate_people(data: Dict[str, Any]) -> List[Dict[str, Any]]:
    raw = data.get("people") or []
    if not isinstance(raw, list):
        _fail("people", "必须是数组")
    if len(raw) > MAX_PEOPLE:
        _fail("people", "关注数不能超过 %d" % MAX_PEOPLE)
    people: List[Dict[str, Any]] = []
    seen = set()
    for index, row in enumerate(raw):
        where = "people[%d]" % index
        if not isinstance(row, dict):
            _fail(where, "必须是对象")
        entry, identity = _normalize_person(row, where)
        if identity in seen:
            _fail(where, "与前面的关注重复（%s）" % identity)
        seen.add(identity)
        people.append(entry)
    return people

def _validate_zones(data: Dict[str, Any], people: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    known = {person_identity_of(person) for person in people}
    raw = data.get("zones") or []
    if not isinstance(raw, list):
        _fail("zones", "必须是数组")
    if len(raw) > MAX_ZONES:
        _fail("zones", "分区数不能超过 %d" % MAX_ZONES)
    zones: List[Dict[str, Any]] = []
    zone_names = set()
    for index, row in enumerate(raw):
        where = "zones[%d]" % index
        if not isinstance(row, dict):
            _fail(where, "必须是对象")
        name = _as_name(row.get("name"), "%s.name" % where, MAX_ZONE_NAME)
        if name in zone_names:
            _fail("%s.name" % where, "分区名重复：%s" % name)
        zone_names.add(name)
        members_raw = row.get("members") or []
        if not isinstance(members_raw, list):
            _fail("%s.members" % where, "必须是数组")
        members: List[str] = []
        for member in members_raw:
            text = str(member or "").strip()
            if text not in known:
                _fail("%s.members" % where, "成员不在关注名单里：%s" % (text or "空值"))
            if text not in members:
                members.append(text)
        zones.append({"name": name, "members": members})
    return zones

def validate_config(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise ConfigError("config.json 顶层必须是对象")
    version = data.get("version", 1)
    if version != 1:
        _fail("version", "只支持 1（当前 %r）" % (version,))
    people = _validate_people(data)
    return {
        "version": 1,
        "onboarding": _validate_onboarding(data),
        "settings": _validate_settings(data),
        "people": people,
        "zones": _validate_zones(data, people),
    }

def load_config(base: Optional[Path] = None) -> Dict[str, Any]:
    path = paths.config_path(base)
    if not path.exists():
        return default_config()
    try:
        raw = paths.read_json(path)
    except paths.PathError as exc:
        raise ConfigError("config.json 无法读取：%s" % exc) from exc
    return validate_config(raw)

def save_config(config: Dict[str, Any], base: Optional[Path] = None) -> Path:
    return paths.write_json(paths.config_path(base), validate_config(config))

def person_identity_of(person: Dict[str, Any]) -> str:
    if person.get("platform") == "bilibili":
        return person_identity("bilibili", person.get("uid"))
    return person_identity("rss", url=person.get("url"))

def people_by_identity(config: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    index: Dict[str, Dict[str, Any]] = {}
    for person in config.get("people") or []:
        identity = person_identity_of(person)
        if identity and identity not in index:
            index[identity] = person
    return index

def find_person(config: Dict[str, Any], identity: str) -> Optional[Dict[str, Any]]:
    for person in config.get("people") or []:
        if person_identity_of(person) == identity:
            return person
    return None

def person_label(person: Dict[str, Any]) -> str:
    return str(person.get("name") or "").strip() or str(person.get("uid") or person.get("url") or "")

def _resolve_with_people(people: Dict[str, Dict[str, Any]], text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    if raw in people:
        return raw
    for candidate in (person_identity("bilibili", raw), person_identity("rss", url=raw), person_identity("bilibili", "", raw)):
        if candidate and candidate in people:
            return candidate
    matches = [identity for identity, person in people.items() if person_label(person) == raw]
    if len(matches) == 1:
        return matches[0]
    if raw.startswith("bilibili:"):
        mid = parse_bilibili_mid(raw.split(":", 1)[1])
        candidate = "bilibili:%s" % mid if mid else ""
        if candidate in people:
            return candidate
    return ""

def resolve_person_any(config: Dict[str, Any], text: str, people: Optional[Dict[str, Dict[str, Any]]] = None) -> str:
    return _resolve_with_people(people_by_identity(config) if people is None else people, text)

def resolve_person(config: Dict[str, Any], platform: str = "", uid: str = "", url: str = "", name: str = "") -> str:
    people = people_by_identity(config)
    if platform:
        identity = person_identity(platform, uid, url)
        if identity and identity in people:
            return identity
        _fail("关注名单", "找不到这个关注（%s）" % (uid or url or platform))
    if uid:
        identity = person_identity("bilibili", uid)
        if identity and identity in people:
            return identity
    if url:
        for candidate in (person_identity("rss", url=url), person_identity("bilibili", "", url)):
            if candidate and candidate in people:
                return candidate
    text = str(name or "").strip()
    matches = [identity for identity, person in people.items() if person_label(person) == text]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        _fail("关注名单", "有 %d 个同名关注，请改用 UID 或订阅地址" % len(matches))
    if ":" in text:
        if text in people:
            return text
        if text.startswith("bilibili:"):
            mid = parse_bilibili_mid(text.split(":", 1)[1])
            identity = "bilibili:%s" % mid if mid else ""
            if identity in people:
                return identity
    _fail("关注名单", "找不到这个关注：%s" % (text or "空值"))

def resolve_member(config: Dict[str, Any], member: str, people: Optional[Dict[str, Dict[str, Any]]] = None) -> str:
    text = str(member or "").strip()
    if not text:
        _fail("分区成员", "不能为空")
    identity = resolve_person_any(config, text, people=people)
    if identity:
        return identity
    return resolve_person(config, name=text)

def add_person(config: Dict[str, Any], platform: str, name: str = "", uid: str = "", url: str = "") -> Dict[str, Any]:
    row = {"platform": platform, "name": name, "uid": uid, "url": url or uid}
    entry, identity = _normalize_person(row, "", require_name=False)
    existing = find_person(config, identity)
    if existing is not None:
        if name:
            existing["name"] = entry["name"]
        existing["enabled"] = True
        return {"action": "updated", "identity": identity, "person": dict(existing)}
    config.setdefault("people", []).append(entry)
    validate_config(config)
    info = {"action": "added", "identity": identity, "person": dict(entry)}
    if len(config["people"]) > limits.MAX_SUBJECTS_PER_RUN:
        info["notice"] = "当前关注数 %d 超过单次抓取上限 %d，抓取会按名单轮转分批进行" % (len(config["people"]), limits.MAX_SUBJECTS_PER_RUN)
    return info

def remove_person(config: Dict[str, Any], identity: str) -> Dict[str, Any]:
    people = config.get("people") or []
    remaining = [person for person in people if person_identity_of(person) != identity]
    if len(remaining) == len(people):
        _fail("关注名单", "找不到这个关注：%s" % identity)
    config["people"] = remaining
    dropped = 0
    for zone in config.get("zones") or []:
        members = zone.get("members") or []
        kept = [member for member in members if member != identity]
        if len(kept) != len(members):
            dropped += 1
            zone["members"] = kept
    return {"action": "removed", "identity": identity, "zones_updated": dropped}

def set_person_enabled(config: Dict[str, Any], identity: str, enabled: bool) -> Dict[str, Any]:
    person = find_person(config, identity)
    if person is None:
        _fail("关注名单", "找不到这个关注：%s" % identity)
    person["enabled"] = bool(enabled)
    return {"action": "enabled" if enabled else "disabled", "identity": identity}

def add_zone(config: Dict[str, Any], name: str, members: Optional[List[str]] = None) -> Dict[str, Any]:
    label = clean_text(name, MAX_ZONE_NAME)
    if not label:
        _fail("分区名", "不能为空")
    for zone in config.get("zones") or []:
        if zone.get("name") == label:
            _fail("分区名", "已存在：%s" % label)
    config.setdefault("zones", []).append({"name": label, "members": []})
    people = people_by_identity(config)
    resolved = [resolve_member(config, member, people=people) for member in members or []]
    zone = find_zone(config, label)
    for identity in resolved:
        if identity not in zone["members"]:
            zone["members"].append(identity)
    validate_config(config)
    return {"action": "zone-added", "zone": label, "members": resolved}

def rename_zone(config: Dict[str, Any], old: str, new: str) -> Dict[str, Any]:
    label = clean_text(new, MAX_ZONE_NAME)
    if not label:
        _fail("分区名", "不能为空")
    target = find_zone(config, old)
    for zone in config.get("zones") or []:
        if zone is not target and zone.get("name") == label:
            _fail("分区名", "已存在：%s" % label)
    previous = target["name"]
    target["name"] = label
    validate_config(config)
    return {"action": "zone-renamed", "from": previous, "to": label}

def find_zone(config: Dict[str, Any], name: str) -> Dict[str, Any]:
    text = str(name or "").strip()
    for zone in config.get("zones") or []:
        if zone.get("name") == text:
            return zone
    _fail("分区", "找不到：%s" % (text or "空值"))

def remove_zone(config: Dict[str, Any], name: str) -> Dict[str, Any]:
    target = find_zone(config, name)
    config["zones"] = [zone for zone in config.get("zones") or [] if zone is not target]
    return {"action": "zone-removed", "zone": target["name"]}

def assign_zone(config: Dict[str, Any], zone_name: str, members: Any) -> Dict[str, Any]:
    zone = find_zone(config, zone_name)
    people = people_by_identity(config)
    added = []
    for member in members if isinstance(members, list) else [members]:
        identity = resolve_member(config, member, people=people)
        if identity not in zone["members"]:
            zone["members"].append(identity)
            added.append(identity)
    validate_config(config)
    return {"action": "zone-assigned", "zone": zone["name"], "added": added}

def unassign_zone(config: Dict[str, Any], zone_name: str, members: Any) -> Dict[str, Any]:
    zone = find_zone(config, zone_name)
    people = people_by_identity(config)
    removed = []
    for member in members if isinstance(members, list) else [members]:
        identity = resolve_member(config, member, people=people)
        if identity in zone["members"]:
            zone["members"] = [item for item in zone["members"] if item != identity]
            removed.append(identity)
    return {"action": "zone-unassigned", "zone": zone["name"], "removed": removed}

def set_setting(config: Dict[str, Any], key: str, value: Any) -> Dict[str, Any]:
    name = str(key or "").strip()
    if name not in SETTING_RULES:
        _fail("设置项", "未知键：%s（可用：%s）" % (name or "空值", "、".join(SETTING_KEYS)))
    settings = config.setdefault("settings", dict(DEFAULT_SETTINGS))
    settings[name] = _setting_value(name, value, "settings.%s" % name)
    validate_config(config)
    return {"action": "setting-set", "key": name, "value": settings[name]}

def mark_seen(config: Dict[str, Any], awaiting_choice: bool = False, menu_version: int = 1) -> Dict[str, Any]:
    onboarding = config.setdefault("onboarding", default_config()["onboarding"])
    onboarding["schema_version"] = 1
    onboarding["menu_version"] = int(menu_version)
    if not onboarding.get("seen_at"):
        onboarding["seen_at"] = now_iso()
    # 每次开场都重新武装：旧逻辑"已有 choice 就不再武装"会让老用户直接跳过菜单，
    # 菜单闸门形同虚设。过期时间由 needs_choice 负责，超时后放行以免卡死定时任务。
    onboarding["awaiting_choice"] = bool(awaiting_choice)
    onboarding["awaiting_since"] = now_iso() if awaiting_choice else ""
    return onboarding

def choose(config: Dict[str, Any], choice: Any, menu_version: int = 1) -> Dict[str, Any]:
    try:
        number = int(choice)
    except (TypeError, ValueError):
        _fail("菜单编号", "必须是 1–8（0 等同 8，展开全部）")
    if number == 0:
        number = 8
    if number < 1 or number > 8:
        _fail("菜单编号", "必须是 1–8（0 等同 8，展开全部）")
    onboarding = config.setdefault("onboarding", default_config()["onboarding"])
    onboarding["schema_version"] = 1
    onboarding["menu_version"] = int(menu_version)
    if not onboarding.get("seen_at"):
        onboarding["seen_at"] = now_iso()
    onboarding.update({"awaiting_choice": False, "awaiting_since": "", "choice": number, "chosen_at": now_iso()})
    return onboarding

def is_onboarded(config: Dict[str, Any]) -> bool:
    onboarding = config.get("onboarding") or {}
    return bool(onboarding.get("seen_at")) and int(onboarding.get("menu_version") or 0) >= 1

def needs_choice(config: Dict[str, Any]) -> bool:
    onboarding = config.get("onboarding") or {}
    if not onboarding.get("seen_at") or not onboarding.get("awaiting_choice"):
        return False
    started = safe_timestamp(onboarding.get("awaiting_since"))
    if not started:
        # 老配置没有时间戳：按已过期处理，避免定时任务被永久拦住。
        return False
    return (time.time() - started) < limits.GATE_TTL_MINUTES * 60

def enabled_people(config: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [person for person in config.get("people") or [] if person.get("enabled", True)]
