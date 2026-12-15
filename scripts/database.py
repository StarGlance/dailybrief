import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import paths
from models import Item, content_fingerprint, date_minus_days, local_date_of, normalize_url, parse_iso_strict, safe_url, subject_dir_name, today_str
SCHEMA_VERSION = 1
SOURCE_ORDER = ('douyin_hot', 'bilibili', 'rss')

class DatabaseError(RuntimeError):
    pass

def subject_root(source: str, key: str, base: Optional[Path]=None) -> Path:
    if source == 'douyin_hot':
        return paths.hot_dir(base)
    if source == 'bilibili':
        return paths.up_dir(base) / subject_dir_name(source, key)
    if source == 'rss':
        return paths.rss_dir(base) / subject_dir_name(source, key)
    raise DatabaseError('未知来源：%s' % source)

def snapshot_date_dir(source: str, key: str, date_str: str, base: Optional[Path]=None) -> Path:
    return subject_root(source, key, base) / paths.validate_date_name(date_str)

def list_snapshot_files(folder: Path) -> List[Path]:
    if not folder.exists() or not folder.is_dir():
        return []
    found = []
    for path in folder.iterdir():
        if not path.is_file() or path.is_symlink():
            continue
        try:
            paths.validate_snapshot_name(path.name)
        except paths.PathError:
            continue
        found.append(path)
    return sorted(found, key=lambda item: item.name)

def _read_snapshot(path: Path) -> Dict[str, Any]:
    try:
        data = paths.read_json(path)
    except paths.PathError as exc:
        raise DatabaseError('快照无法读取：%s（%s）' % (path.name, exc)) from exc
    if data.get('schema_version') != SCHEMA_VERSION:
        raise DatabaseError('快照 schema 版本不支持：%s' % path.name)
    if not isinstance(data.get('items'), list):
        raise DatabaseError('快照缺少条目数组：%s' % path.name)
    return data

def load_snapshot(path: Path, cache: Optional[Dict[Any, Any]]=None) -> Dict[str, Any]:
    if cache is None:
        return _read_snapshot(path)
    try:
        stat = path.stat()
    except OSError:
        return _read_snapshot(path)
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if key not in cache:
        cache[key] = _read_snapshot(path)
    return cache[key]

def snapshot_items(data: Dict[str, Any]) -> List[Item]:
    return [Item.from_dict(row) for row in data.get('items') or [] if isinstance(row, dict)]

def _choose_target(folder: Path, fingerprint: str) -> Tuple[Path, bool, Dict[str, Any]]:
    existing = list_snapshot_files(folder)
    if existing:
        last = existing[-1]
        try:
            previous = paths.read_json(last)
        except paths.PathError:
            previous = {}
        if previous.get('fingerprint') == fingerprint:
            return (last, True, previous)
    sequence = 1
    if existing:
        try:
            sequence = int(existing[-1].stem) + 1
        except ValueError:
            sequence = len(existing) + 1
    return (folder / ('%03d.json' % sequence), False, {})

def normalize_avatar_file(value: Any) -> str:
    text = str(value or '').strip().replace('\\', '/')
    if not text:
        return ''
    name = Path(text).name
    if not name or name in ('.', '..') or any((ord(ch) < 32 for ch in name)):
        return ''
    return 'covers/%s' % name

def avatar_file_of(data: Any) -> str:
    if not isinstance(data, dict):
        return ''
    return normalize_avatar_file(data.get('avatar_file'))

def _snapshot_payload(source: str, key: str, subject_name: str, items: List[Item], fetched_at: str, fingerprint: str, avatar_file: str='') -> Dict[str, Any]:
    payload = {'schema_version': SCHEMA_VERSION, 'source': source, 'subject': key, 'subject_name': str(subject_name or ''), 'fetched_at': str(fetched_at or ''), 'fingerprint': fingerprint, 'items': [item.to_dict() for item in items]}
    if avatar_file:
        payload['avatar_file'] = avatar_file
    return payload

def write_snapshot(source: str, key: str, subject_name: str, items: List[Item], fetched_at: str, base: Optional[Path]=None, avatar_file: str='') -> Dict[str, Any]:
    date_str = local_date_of(fetched_at) or today_str()
    folder = snapshot_date_dir(source, key, date_str, base)
    folder.mkdir(parents=True, exist_ok=True)
    fingerprint = content_fingerprint(items)
    target, overwritten, previous = _choose_target(folder, fingerprint)
    avatar = normalize_avatar_file(avatar_file)
    if overwritten and (not avatar):
        avatar = avatar_file_of(previous)
    payload = _snapshot_payload(source, key, subject_name, items, fetched_at, fingerprint, avatar)
    paths.write_json(target, payload)
    return {'path': target, 'date': date_str, 'sequence': target.stem, 'overwritten': overwritten, 'items': len(items)}

def _subject_dirs(base: Optional[Path]=None):
    yield ('douyin_hot', 'hot', '', paths.hot_dir(base))
    for source, top in (('bilibili', paths.up_dir(base)), ('rss', paths.rss_dir(base))):
        if not top.exists():
            continue
        for subject in sorted(top.iterdir(), key=lambda item: item.name):
            if not subject.is_dir() or subject.is_symlink():
                continue
            yield (source, _key_for(source, subject.name), subject.name, subject)

def scan_snapshots(base: Optional[Path]=None) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    for source, key, subject_name, subject in _subject_dirs(base):
        if not key:
            continue
        for date_dir in _date_dirs(subject):
            for path in list_snapshot_files(date_dir):
                found.append(_meta(source, key, date_dir.name, path, subject_name))
    found.sort(key=lambda row: (row['date'], row['sequence']))
    return found

def _meta(source: str, key: str, date_str: str, path: Path, subject_name: str) -> Dict[str, Any]:
    return {'source': source, 'key': key, 'date': date_str, 'sequence': path.stem, 'path': path, 'subject_name': subject_name}

def _key_for(source: str, dir_name: str) -> str:
    if source == 'bilibili':
        return 'bilibili:%s' % dir_name if dir_name.isdigit() else ''
    if source == 'rss':
        return 'rss:%s' % dir_name
    return ''

def _date_dirs(root: Path) -> List[Path]:
    if not root.exists() or not root.is_dir():
        return []
    rows = []
    for child in root.iterdir():
        if not child.is_dir() or child.is_symlink():
            continue
        try:
            paths.validate_date_name(child.name)
        except paths.PathError:
            continue
        rows.append(child)
    return sorted(rows, key=lambda item: item.name)

def snapshot_index(base: Optional[Path]=None) -> Dict[Tuple[str, str], List[Dict[str, Any]]]:
    index: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for row in scan_snapshots(base):
        index.setdefault((row['source'], row['key']), []).append(row)
    return index

def subject_snapshots(source: str, key: str, base: Optional[Path]=None, index: Optional[Dict[Tuple[str, str], List[Dict[str, Any]]]]=None) -> List[Dict[str, Any]]:
    if index is not None:
        return list(index.get((source, key), []))
    rows = [row for row in scan_snapshots(base) if row['source'] == source and row['key'] == key]
    return sorted(rows, key=lambda row: (row['date'], row['sequence']))

def latest_snapshot(source: str, key: str, on_or_before: Optional[str]=None, base: Optional[Path]=None, index: Optional[Dict[Tuple[str, str], List[Dict[str, Any]]]]=None, cache: Optional[Dict[Any, Any]]=None) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    rows = subject_snapshots(source, key, base, index)
    if on_or_before:
        rows = [row for row in rows if row['date'] <= str(on_or_before)]
    if not rows:
        return None
    meta = rows[-1]
    return (meta, load_snapshot(meta['path'], cache))

def history_keys(source: str, key: str, before_ts: str, base: Optional[Path]=None, exclude: Optional[Path]=None, index: Optional[Dict[Tuple[str, str], List[Dict[str, Any]]]]=None, cache: Optional[Dict[Any, Any]]=None) -> Tuple[set, set]:
    try:
        cutoff = parse_iso_strict(before_ts).timestamp()
    except Exception:
        return (set(), set())
    ids = set()
    urls = set()
    for row in subject_snapshots(source, key, base, index):
        if exclude is not None and row['path'] == exclude:
            continue
        try:
            data = load_snapshot(row['path'], cache)
        except DatabaseError:
            continue
        try:
            stamp = parse_iso_strict(str(data.get('fetched_at') or '')).timestamp()
        except Exception:
            stamp = 0.0
        if stamp >= cutoff:
            continue
        for raw in data.get('items') or []:
            if not isinstance(raw, dict):
                continue
            ids.add(str(raw.get('id') or ''))
            url = safe_url(raw.get('url') or '')
            if url:
                urls.add(normalize_url(url))
    return (ids, urls)

def _keep_from(days: int) -> str:
    return date_minus_days(max(1, int(days)) - 1)

def _date_summary(date_str: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    latest: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for row in rows:
        latest[row['source'], row['key']] = row
    total = 0
    sources = set()
    subjects = 0
    names: List[str] = []
    for (source, key), row in sorted(latest.items()):
        try:
            data = load_snapshot(row['path'])
        except DatabaseError:
            continue
        total += len(data.get('items') or [])
        subjects += 1
        sources.add(source)
        label = str(data.get('subject_name') or '').strip() or key
        names.append(label)
    return {'date': date_str, 'items': total, 'sources': [name for name in SOURCE_ORDER if name in sources], 'subjects': subjects, 'names': names[:12]}

def inventory(days: Optional[int]=None, base: Optional[Path]=None, month: Optional[str]=None) -> List[Dict[str, Any]]:
    cutoff = _keep_from(days) if days else ''
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for row in scan_snapshots(base):
        if cutoff and row['date'] < cutoff:
            continue
        if month and (not row['date'].startswith(month)):
            continue
        grouped.setdefault(row['date'], []).append(row)
    return [_date_summary(date_str, grouped[date_str]) for date_str in sorted(grouped.keys(), reverse=True)]

def month_inventory(month: str, base: Optional[Path]=None) -> List[Dict[str, Any]]:
    return inventory(base=base, month=month)

def referenced_covers(base: Optional[Path]=None, cache: Optional[Dict[Any, Any]]=None) -> set:
    used = set()
    for row in scan_snapshots(base):
        try:
            data = load_snapshot(row['path'], cache)
        except DatabaseError:
            continue
        for item in data.get('items') or []:
            cover = str((item or {}).get('cover_file') or '').strip()
            if cover:
                used.add(Path(cover).name)
        avatar = avatar_file_of(data)
        if avatar:
            used.add(Path(avatar).name)
    return used

def gc_covers(base: Optional[Path]=None, dry_run: bool=True, failures: Optional[List[str]]=None, cache: Optional[Dict[Any, Any]]=None) -> List[str]:
    folder = paths.covers_dir(base)
    if not folder.exists():
        return []
    active = referenced_covers(base, cache)
    stale = []
    for path in sorted(folder.iterdir(), key=lambda item: item.name):
        if not path.is_file() or path.is_symlink():
            continue
        if path.name.startswith('_'):
            continue  # 抓取侧的 URL→文件缓存，不参与回收
        if path.name in active:
            continue
        stale.append(path.name)
        if not dry_run:
            try:
                path.unlink()
            except OSError as exc:
                if failures is not None:
                    failures.append('%s：%s' % (path.name, exc))
    return stale

def prune(days: int, base: Optional[Path]=None, dry_run: bool=True, cache: Optional[Dict[Any, Any]]=None) -> Dict[str, Any]:
    keep_from = _keep_from(days)
    database_root = paths.database_dir(base)
    removed: List[str] = []
    failed: List[Dict[str, str]] = []
    for _source, _key, _name, subject in _subject_dirs(base):
        for date_dir in _date_dirs(subject):
            if date_dir.name >= keep_from:
                continue
            if not paths.is_within(database_root, date_dir):
                continue
            rel = str(date_dir.relative_to(database_root)).replace('\\', '/')
            if dry_run:
                removed.append(rel)
                continue
            try:
                shutil.rmtree(str(date_dir))
            except OSError as exc:
                failed.append({'path': rel, 'error': str(exc)})
                continue
            removed.append(rel)
    gc_failed: List[str] = []
    covers = gc_covers(base, dry_run=dry_run, failures=gc_failed, cache=cache)
    return {'keep_from': keep_from, 'removed': removed, 'failed': failed, 'covers': covers, 'covers_failed': gc_failed, 'dry_run': dry_run}

def prune_results(days: int, base: Optional[Path]=None, dry_run: bool=True) -> Dict[str, Any]:
    keep_from = _keep_from(days)
    folder = paths.result_dir(base)
    removed: List[str] = []
    failed: List[Dict[str, str]] = []
    if folder.exists():
        for child in sorted(folder.iterdir(), key=lambda item: item.name):
            if not child.is_file() or child.is_symlink():
                continue
            name = child.name
            match = paths.ISSUE_FILE_RE.match(name)
            if not match or match.group(1) >= keep_from:
                continue
            if not paths.is_within(folder, child):
                continue
            if dry_run:
                removed.append(name)
                continue
            try:
                child.unlink()
            except OSError as exc:
                failed.append({'path': name, 'error': str(exc)})
                continue
            removed.append(name)
    return {'keep_from': keep_from, 'removed': removed, 'failed': failed, 'dry_run': dry_run}

def read_state(base: Optional[Path]=None) -> Dict[str, Any]:
    try:
        return paths.read_json(paths.state_path(base))
    except paths.PathError:
        return {}

def write_state(state: Dict[str, Any], base: Optional[Path]=None) -> Path:
    return paths.write_json(paths.state_path(base), state)
