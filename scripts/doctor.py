import hashlib
import random
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import config as config_mod
import database
import paths
from models import parse_iso_strict
MIN_PYTHON = (3, 8)
VERSION_RE = re.compile('^\\d+\\.\\d+\\.\\d+(?:-[0-9A-Za-z.]+)?$')
SAMPLE_SEED = 0
SAMPLE_EXTRA = 5
TEMPLATE_FILES = ('page.html', 'style.css', 'ui.js', 'app.js', 'search.html', 'search.js')

def _check(name: str, ok: bool, detail: str, fix: str='') -> Dict[str, Any]:
    row = {'name': name, 'ok': bool(ok), 'detail': detail}
    if fix and (not ok):
        row['fix'] = fix
    return row

def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(65536), b''):
            digest.update(chunk)
    return digest.hexdigest()

def _check_python() -> Dict[str, Any]:
    return _check('python', sys.version_info >= MIN_PYTHON, 'Python %d.%d.%d' % sys.version_info[:3], '需要 Python 3.8 或更高版本')

def _check_version(version: str) -> Dict[str, Any]:
    return _check('version', bool(VERSION_RE.match(version)), 'VERSION = %s' % version, 'VERSION 文件缺失或格式不对（例如 7.0.0-beta.1）')

def _read_text(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding='utf-8')
    except OSError:
        return None

def _version_markers(version: str) -> Tuple[Tuple[str, Path, str], ...]:
    return (('SKILL.md', Path('SKILL.md'), 'version: "%s"' % version), ('safe_http.py', Path('scripts') / 'safe_http.py', 'dailybrief/%s' % version), ('cli.py', Path('scripts') / 'cli.py', version))

def _check_version_strings(version: str, root: Path) -> Dict[str, Any]:
    mismatched: List[str] = []
    for label, relative, marker in _version_markers(version):
        content = _read_text(root / relative)
        if content is None:
            mismatched.append('%s（缺失）' % label)
        elif marker not in content:
            mismatched.append(label)
    return _check('versions', not mismatched, '版本串一致：VERSION / SKILL.md / safe_http.py / cli.py 均为 %s' % version if not mismatched else '版本串不一致：%s' % '、'.join(mismatched), '把 version 同步为 VERSION 里的值，再重建 manifest')

def _check_config(base: Optional[Path]) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    try:
        config = config_mod.load_config(base)
        people = len(config.get('people') or [])
        zones = len(config.get('zones') or [])
        return (_check('config', True, 'config.json 可解析：%d 位关注、%d 个分区' % (people, zones)), config)
    except config_mod.ConfigError as exc:
        return (_check('config', False, str(exc), '按提示修正 config.json；或在对话里重新设置该字段'), None)

def _check_write(base: Optional[Path]) -> Dict[str, Any]:
    try:
        paths.ensure_dirs(base)
        probe = paths.database_dir(base) / '.write-probe'
        probe.write_text('ok', encoding='utf-8')
        probe.unlink()
    except OSError as exc:
        return _check('write', False, 'database/ 或 result/ 不可写：%s' % exc, '检查目录权限或磁盘空间')
    return _check('write', True, 'database/ 与 result/ 可写')

def _check_database_health(base: Optional[Path]) -> Dict[str, Any]:
    try:
        snapshots = database.scan_snapshots(base)
        dates = sorted({row['date'] for row in snapshots})
        return _check('database', True, '%d 份快照、%d 天（%s）' % (len(snapshots), len(dates), dates[-1] if dates else '空'))
    except Exception as exc:
        return _check('database', False, 'database/ 无法读取：%s' % exc, '检查 database/ 是否被破坏')

def _snapshot_rel(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.name

def _sample_snapshots(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    latest: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for row in rows:
        latest[row['source'], row['key']] = row
    newest = list(latest.values())
    newest_paths = {row['path'] for row in newest}
    rest = sorted((row for row in rows if row['path'] not in newest_paths), key=lambda row: str(row['path']))
    extra = random.Random(SAMPLE_SEED).sample(rest, min(SAMPLE_EXTRA, len(rest))) if rest else []
    return newest + extra

def _snapshot_problems(path: Path) -> List[str]:
    try:
        data = database.load_snapshot(path)
    except database.DatabaseError as exc:
        return [str(exc)]
    items = data.get('items')
    if not isinstance(items, list):
        return ['items 不是数组']
    problems: List[str] = []
    avatar = data.get('avatar_file')
    if avatar not in (None, '') and database.avatar_file_of({'avatar_file': avatar}) != avatar:
        problems.append('avatar_file 路径形状应为 covers/<文件名>')
    for index, entry in enumerate(items):
        if not isinstance(entry, dict):
            problems.append('第 %d 条不是对象' % (index + 1))
            continue
        if not str(entry.get('id') or '').strip() or not str(entry.get('title') or '').strip():
            problems.append('第 %d 条缺少 id 或 title' % (index + 1))
        raw_time = str(entry.get('published_at') or '').strip()
        if raw_time:
            try:
                parse_iso_strict(raw_time)
            except Exception:
                problems.append('第 %d 条 published_at 无法解析' % (index + 1))
    return problems

def _check_snapshots(base: Optional[Path]=None) -> Dict[str, Any]:
    rows = database.scan_snapshots(base)
    if not rows:
        return _check('snapshots', True, '暂无快照，跳过抽样')
    sample = _sample_snapshots(rows)
    root = paths.root(base)
    problems: List[str] = []
    first_bad = ''
    for row in sample:
        rel = _snapshot_rel(row['path'], root)
        for problem in _snapshot_problems(row['path']):
            problems.append('%s: %s' % (rel, problem))
            first_bad = first_bad or rel
    if not problems:
        return _check('snapshots', True, '抽查 %d 份快照，全部通过' % len(sample))
    detail = '抽查 %d 份快照发现 %d 处问题：%s（首个：%s）' % (len(sample), len(problems), '；'.join(problems[:3]), first_bad)
    return _check('snapshots', False, detail, '删除 database/<主体>/<日期>/ 下损坏快照后重新 fetch')

def _check_templates(base: Optional[Path]) -> Dict[str, Any]:
    template_dir = paths.template_dir(base)
    missing = [name for name in TEMPLATE_FILES if not (template_dir / name).is_file()]
    return _check('templates', not missing, '模板齐全' if not missing else '缺少：%s' % '、'.join(missing), '从发布包里恢复 assets/template/ 下的文件')

def _check_menu(base: Optional[Path]) -> Dict[str, Any]:
    menu = paths.references_dir(base) / 'menu.md'
    if not menu.is_file():
        return _check('menu', False, 'references/menu.md 缺失', '恢复 references/menu.md 的原文菜单（8 项 + 回数字说明）')
    text = _read_text(menu) or ''
    numbers = re.findall('^([1-8])｜', text, flags=re.MULTILINE)
    problems: List[str] = []
    missing = [str(index) for index in range(1, 9) if numbers.count(str(index)) != 1]
    if missing:
        problems.append('编号项缺失或重复：%s' % '、'.join(missing))
    if '回数字继续' not in text:
        problems.append('缺少「回数字继续」说明')
    if problems:
        return _check('menu', False, 'references/menu.md 结构异常：%s' % '；'.join(problems), '恢复 references/menu.md 的原文菜单（8 项 + 回数字说明）')
    return _check('menu', True, 'references/menu.md 存在（8 项编号 + 回数字说明）')

def _manifest_problems(root: Path, manifest: Dict[str, Any]) -> List[str]:
    bad: List[str] = []
    for row in manifest.get('files') or []:
        path = root / str(row.get('path') or '')
        if not path.is_file():
            bad.append('%s（缺失）' % row.get('path'))
            continue
        if _hash_file(path) != row.get('sha256'):
            bad.append('%s（哈希不符）' % row.get('path'))
    return bad

def _check_manifest(base: Optional[Path], version: str) -> Dict[str, Any]:
    root = paths.root(base)
    manifest_path = root / 'manifest.json'
    if not manifest_path.is_file():
        return _check('manifest', False, 'manifest.json 缺失', '运行 python tools/build_manifest.py 生成')
    try:
        manifest = paths.read_json(manifest_path, max_bytes=4 * 1024 * 1024)
    except (paths.PathError, OSError) as exc:
        return _check('manifest', False, 'manifest.json 无法读取：%s' % exc, '重新生成 manifest')
    rows = manifest.get('files') or []
    bad = _manifest_problems(root, manifest)
    manifest_version = str(manifest.get('version') or '')
    version_ok = manifest_version == version
    detail = 'manifest 校验通过（%d 个文件）' % len(rows) if not bad and version_ok else 'manifest 异常：版本 %s，问题 %d 处%s' % (manifest_version or '未知', len(bad), '：' + '、'.join(bad[:3]) if bad else '')
    return _check('manifest', not bad and version_ok, detail, '重新运行 python tools/build_manifest.py；改过模板后必须重建 manifest')

def _check_settings(config: Dict[str, Any]) -> Dict[str, Any]:
    settings = config.get('settings') or {}
    return _check('settings', True, '每人 %s 条 · 热榜 %s 条 · 保留 %s 天 · 定时 %s' % (settings.get(config_mod.SETTING_PER_PERSON), settings.get(config_mod.SETTING_HOT), settings.get(config_mod.SETTING_RETENTION), settings.get(config_mod.SETTING_TIME)))

def check(base: Optional[Path]=None) -> Dict[str, Any]:
    version = paths.version(base)
    root = paths.root(base)
    checks: List[Dict[str, Any]] = [_check_python(), _check_version(version), _check_version_strings(version, root)]
    config_row, config = _check_config(base)
    checks.append(config_row)
    checks.append(_check_write(base))
    checks.append(_check_database_health(base))
    try:
        checks.append(_check_snapshots(base))
    except Exception as exc:
        checks.append(_check('snapshots', False, '快照抽样失败：%s' % exc, '检查 database/ 是否被破坏'))
    checks.append(_check_templates(base))
    checks.append(_check_menu(base))
    checks.append(_check_manifest(base, version))
    if config is not None:
        checks.append(_check_settings(config))
    return {'ok': all((row['ok'] for row in checks)), 'checks': checks}

def render_text(result: Dict[str, Any]) -> str:
    lines = []
    for row in result.get('checks') or []:
        mark = 'OK  ' if row['ok'] else 'FAIL'
        lines.append('[%s] %s — %s' % (mark, row['name'], row['detail']))
        if row.get('fix'):
            lines.append('       修复：%s' % row['fix'])
    lines.append('')
    lines.append('结论：%s' % ('全部通过' if result.get('ok') else '存在问题，见上面 FAIL 项'))
    return '\n'.join(lines)
