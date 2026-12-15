import argparse
import json
import shlex
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import cli_text
import config as config_mod
import database
import doctor
import entry
import fetch as fetch_mod
import limits
import paths
import render
import search as search_mod
from models import today_str
EXIT_OK = 0
EXIT_ERROR = 2

class CliError(RuntimeError):
    pass

def _base() -> Path:
    return paths.SKILL_ROOT

def emit_json(payload: Dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))

def _emit(payload: Dict[str, Any], text: str, as_json: bool, end: str='\n') -> None:
    if as_json:
        emit_json(payload)
    else:
        print(text, end=end)

@contextmanager
def _locked():
    lock = paths.FileLock(paths.lock_path(), timeout=limits.LOCK_TIMEOUT_SECONDS)
    try:
        lock.acquire()
    except paths.LockTimeout as exc:
        raise CliError(str(exc)) from exc
    try:
        yield
    finally:
        lock.release()

def _gate(as_json: bool, force: bool) -> Optional[int]:
    decision = entry.gate(_base(), force=force)
    if decision.get('must_stop'):
        entry.emit(decision, as_json)
        return EXIT_OK
    return None

def _date_arg(value: Optional[str]) -> str:
    date_str = str(value or today_str())
    try:
        return paths.validate_date_name(date_str)
    except paths.PathError as exc:
        raise CliError('--date 必须是 YYYY-MM-DD：%s' % date_str) from exc

def _settings(config: Dict[str, Any]) -> Dict[str, Any]:
    return config.get('settings') or config_mod.DEFAULT_SETTINGS

def _retention(config: Dict[str, Any]) -> int:
    return int(_settings(config).get(config_mod.SETTING_RETENTION, limits.RETENTION_DAYS))

def _build_payload(page_date: str, cache: Optional[Dict[Any, Any]]=None) -> Dict[str, Any]:
    config = config_mod.load_config()
    index = database.snapshot_index(_base())
    if cache is None:
        cache = {}
    page = render.build_page(config, page_date, _base(), index=index, cache=cache)
    # 只交付日报本身：搜索页只在用户明确要求（菜单 5 / search --refresh）时生成
    return {'ok': True, 'page': page}

def cmd_entry(args: argparse.Namespace, as_json: bool) -> int:
    if args.choose is not None:
        with _locked():
            payload = entry.choose(_base(), args.choose)
        _emit(payload, '已记录菜单选择：%d。接下来执行对应动作。' % payload['choice'], as_json)
        return EXIT_OK
    if args.mark_only:
        with _locked():
            payload = entry.mark_only(_base(), awaiting_choice=True)
        _emit(payload, '已记录菜单已展示，等待用户回复 1–8。', as_json)
        return EXIT_OK
    text = entry.menu_text(_base())
    payload = entry.menu_payload(_base(), text)
    decision = entry.gate(_base())
    if decision.get('status') == 'ready':
        payload['must_stop'] = False
        payload['status'] = 'ready'
        payload['next'] = '已选择过菜单；可直接执行 fetch / build / run。'
    _emit(payload, text, as_json, end='')
    return EXIT_OK

def _resolve_fetch_subjects(values: Optional[List[str]]) -> Optional[List[str]]:
    if not values:
        return None
    config = config_mod.load_config(_base())
    people = config_mod.people_by_identity(config)
    resolved: List[str] = []
    for raw in values:
        text = str(raw or '').strip()
        if not text:
            raise CliError('--subject 不能为空')
        identity = config_mod.resolve_person_any(config, text, people=people)
        if not identity:
            raise CliError('找不到这个关注：%s' % text)
        person = people.get(identity)
        if person is not None and (not person.get('enabled', True)):
            raise CliError('这个关注已停用，无法单独抓取：%s' % text)
        if identity not in resolved:
            resolved.append(identity)
    return resolved

def cmd_fetch(args: argparse.Namespace, as_json: bool) -> int:
    stopped = _gate(as_json, args.force)
    if stopped is not None:
        return stopped
    with _locked():
        subjects = _resolve_fetch_subjects(args.subject)
        result = fetch_mod.run_fetch(_base(), dry_run=args.dry_run, subjects=subjects)
    _emit(result, cli_text._fetch_text(result), as_json)
    return EXIT_OK

def cmd_build(args: argparse.Namespace, as_json: bool) -> int:
    stopped = _gate(as_json, args.force)
    if stopped is not None:
        return stopped
    page_date = _date_arg(args.date)
    with _locked():
        payload = _build_payload(page_date)
    _emit(payload, cli_text._build_text(payload), as_json)
    return EXIT_OK

def cmd_run(args: argparse.Namespace, as_json: bool) -> int:
    stopped = _gate(as_json, args.force)
    if stopped is not None:
        return stopped
    page_date = _date_arg(args.date)
    with _locked():
        cache: Dict[Any, Any] = {}
        fetched = fetch_mod.run_fetch(_base(), cache=cache)
        payload = _build_payload(page_date, cache=cache)
    combined = {'ok': True, 'fetch': fetched, 'build': payload}
    _emit(combined, cli_text._fetch_text(fetched) + '\n\n' + cli_text._build_text(payload), as_json)
    return EXIT_OK

def cmd_cleanup(args: argparse.Namespace, as_json: bool) -> int:
    config = config_mod.load_config()
    dry_run = not args.apply
    payload: Dict[str, Any] = {'ok': True, 'dry_run': dry_run}
    with _locked():
        payload['prune'] = database.prune(_retention(config), _base(), dry_run=dry_run)
        if args.result_days:
            payload['results'] = database.prune_results(int(args.result_days), _base(), dry_run=dry_run)
        if not dry_run:
            try:
                payload['search'] = search_mod.refresh(_base())
            except (search_mod.SearchError, paths.PathError, OSError) as exc:
                payload['search'] = {'ok': False, 'error': str(exc)}
    _emit(payload, cli_text._cleanup_text(payload, dry_run, args.result_days), as_json)
    return EXIT_OK

def cmd_list(args: argparse.Namespace, as_json: bool) -> int:
    config = config_mod.load_config()
    if args.month:
        rows = database.month_inventory(str(args.month), _base())
        label = str(args.month)
    elif args.days:
        rows = database.inventory(days=int(args.days), base=_base())
        label = '近 %d 天' % int(args.days)
    else:
        label = today_str()[:7]
        rows = database.month_inventory(label, _base())
    payload = {'ok': True, 'label': label, 'days': len(rows), 'items': sum((row['items'] for row in rows)), 'rows': [{'date': row['date'], 'items': row['items'], 'subjects': row['subjects'], 'sources': [config_mod.PLATFORM_LABELS.get(source, source) for source in row['sources']], 'names': row['names']} for row in rows], 'retention_days': _retention(config)}
    _emit(payload, cli_text._list_text(label, payload), as_json)
    return EXIT_OK

def cmd_search(args: argparse.Namespace, as_json: bool) -> int:
    stopped = _gate(as_json, args.force)
    if stopped is not None:
        return stopped
    if not args.refresh:
        raise CliError('search 目前只支持 --refresh（重建 result/search/）')
    with _locked():
        result = search_mod.refresh(_base())
    _emit(result, cli_text._search_text(result), as_json)
    return EXIT_OK

def _edit_payload(action: str, config: Dict[str, Any], info: Dict[str, Any], extra: Dict[str, Any]) -> Dict[str, Any]:
    payload = {'ok': True, 'action': action, 'info': info}
    payload.update(extra)
    return payload

def _resolve_person_target(config: Dict[str, Any], args: argparse.Namespace) -> str:
    return config_mod.resolve_person(config, args.platform or '', args.uid, args.url, args.name)

def _edit_person(config: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    if args.action == 'add':
        return config_mod.add_person(config, args.platform, args.name, args.uid, args.url)
    if args.action == 'rm':
        return config_mod.remove_person(config, _resolve_person_target(config, args))
    if args.action == 'enable':
        return config_mod.set_person_enabled(config, _resolve_person_target(config, args), True)
    if args.action == 'disable':
        return config_mod.set_person_enabled(config, _resolve_person_target(config, args), False)
    raise CliError('用法：edit person add|rm|enable|disable')

def _edit_zone(config: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    if args.action == 'add':
        return config_mod.add_zone(config, args.name, args.member)
    if args.action == 'rm':
        return config_mod.remove_zone(config, args.name)
    if args.action == 'rename':
        if not args.to:
            raise CliError('rename 需要 --to 新名字')
        return config_mod.rename_zone(config, args.name, args.to)
    if args.action == 'assign':
        if not args.member:
            raise CliError('assign 需要 --member')
        return config_mod.assign_zone(config, args.name, args.member)
    if args.action == 'unassign':
        if not args.member:
            raise CliError('unassign 需要 --member')
        return config_mod.unassign_zone(config, args.name, args.member)
    raise CliError('用法：edit zone add|rm|rename|assign|unassign')

def _edit_setting(config: Dict[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    if args.action != 'set':
        raise CliError('用法：edit setting set --key --value')
    return config_mod.set_setting(config, args.key, args.value)
_EDIT_HANDLERS = {'person': _edit_person, 'zone': _edit_zone, 'setting': _edit_setting}

def cmd_edit(args: argparse.Namespace, as_json: bool) -> int:
    action = args.edit_target
    handler = _EDIT_HANDLERS.get(action)
    if handler is None:
        raise CliError('edit 需要 person / zone / setting 之一')
    with _locked():
        config = config_mod.load_config()
        info = handler(config, args)
        config_mod.save_config(config)
    payload = _edit_payload('%s.%s' % (action, args.action), config, info, {'settings': _settings(config)})
    _emit(payload, cli_text._edit_text(action, args.action, info), as_json)
    return EXIT_OK

def _show_config(config: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    payload = {'ok': True, 'config': config}
    return (payload, cli_text._show_config_text(config))

def _show_people(config: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    rows = [{'identity': config_mod.person_identity_of(person), 'platform': person.get('platform'), 'name': person.get('name'), 'enabled': person.get('enabled', True), 'uid': person.get('uid', ''), 'url': person.get('url', '')} for person in config.get('people') or []]
    payload = {'ok': True, 'count': len(rows), 'people': rows}
    return (payload, cli_text._show_people_text(rows))

def _show_zones(config: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    people = config_mod.people_by_identity(config)
    rows = []
    for zone in config.get('zones') or []:
        members = []
        for member in zone.get('members') or []:
            person = people.get(member)
            members.append(config_mod.person_label(person) if person else member)
        rows.append({'name': zone.get('name'), 'members': members, 'identities': list(zone.get('members') or [])})
    payload = {'ok': True, 'count': len(rows), 'zones': rows}
    return (payload, cli_text._show_zones_text(rows))

def _schedule_commands(config: Dict[str, Any]) -> Tuple[str, str, str, List[str]]:
    when = _settings(config).get(config_mod.SETTING_TIME, '08:00')
    hour, minute = when.split(':')
    root = str(paths.SKILL_ROOT)
    cron = '%s %s * * * cd %s && python3 scripts/cli.py run' % (int(minute), int(hour), shlex.quote(root))
    schtasks = 'schtasks /Create /SC DAILY /ST %s /TN "DailyBrief" /TR "python "%s" run" /F' % (when, str(paths.SKILL_ROOT / 'scripts' / 'cli.py'))
    warnings: List[str] = []
    if any((ch.isspace() for ch in root)):
        warnings.append('安装路径含空格：cron 已自动加引号；Windows schtasks 示例在含空格路径下可能需要改用短路径或手工调整')
    return (when, cron, schtasks, warnings)

def _show_schedule(config: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    when, cron, schtasks, warnings = _schedule_commands(config)
    payload = {'ok': True, 'time': when, 'cron': cron, 'schtasks': schtasks, 'warnings': warnings, 'auto_install': False}
    return (payload, cli_text._show_schedule_text(payload))

def _show_status(config: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
    state = database.read_state()
    snapshots = database.scan_snapshots()
    dates = sorted({row['date'] for row in snapshots})
    pages = render.page_files()
    people = len(config.get('people') or [])
    zones = len(config.get('zones') or [])
    payload = {'ok': True, 'last_fetch_at': state.get('last_fetch_at', ''), 'snapshots': len(snapshots), 'dates': dates, 'pages': [row['name'] for row in pages][-5:], 'people': people, 'zones': zones, 'onboarding': config.get('onboarding')}
    return (payload, cli_text._show_status_text(payload))
_SHOW_HANDLERS = {'config': _show_config, 'people': _show_people, 'zones': _show_zones, 'schedule': _show_schedule, 'status': _show_status}

def cmd_show(args: argparse.Namespace, as_json: bool) -> int:
    handler = _SHOW_HANDLERS.get(args.show_target)
    if handler is None:
        raise CliError('show 需要 config / people / zones / schedule / status 之一')
    payload, text = handler(config_mod.load_config())
    _emit(payload, text, as_json)
    return EXIT_OK

def cmd_doctor(args: argparse.Namespace, as_json: bool) -> int:
    if args.action != 'check':
        raise CliError('用法：doctor check')
    result = doctor.check(_base())
    _emit(result, doctor.render_text(result), as_json)
    return EXIT_OK if result.get('ok') else EXIT_ERROR
