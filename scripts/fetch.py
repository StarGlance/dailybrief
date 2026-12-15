import hashlib
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
import config as config_mod
import database
import limits
import paths
from models import Item, https_url, now_iso
from safe_http import HttpError, HttpStatusError, PolicyError, TransientHttpError, get
from sources import bilibili, douyin_hot, rss
RETRY_STATUS = (408, 425, 429, 500, 502, 503, 504)
IMAGE_EXT = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'}

class FetchError(RuntimeError):
    pass

class Budget:

    def __init__(self, seconds: float):
        self.deadline = time.monotonic() + max(1.0, float(seconds))

    def expired(self) -> bool:
        return time.monotonic() >= self.deadline

    def remaining(self) -> float:
        return max(0.0, self.deadline - time.monotonic())

def _backoff(attempt: int, base: float) -> float:
    return min(limits.RETRY_CAP_SECONDS, base * 2 ** attempt)

def with_retry(fn: Callable[[], Any], budget: Budget, attempts: int=limits.RETRY_ATTEMPTS, base: float=limits.RETRY_BASE_SECONDS) -> Any:
    last: Optional[Exception] = None
    for attempt in range(max(1, int(attempts))):
        try:
            return fn()
        except PolicyError:
            raise
        except FetchError:
            raise
        except HttpStatusError as exc:
            if exc.status not in RETRY_STATUS:
                raise
            last = exc
            delay = _backoff(attempt, base) * (0.8 + random.random() * 0.4)
            retry_after = str((exc.headers or {}).get('retry-after') or '').strip()
            if retry_after.isdigit():
                delay = max(delay, min(30.0, float(retry_after)))
            if budget.expired():
                raise
            time.sleep(delay)
        except (TransientHttpError, TimeoutError) as exc:
            last = exc
            if budget.expired():
                raise
            time.sleep(_backoff(attempt, base))
        except HttpError:
            raise
        except Exception as exc:
            last = exc
            if budget.expired():
                raise
            time.sleep(_backoff(attempt, base))
    raise last or FetchError('重试次数用尽')

def _request(url: str, headers: Optional[Dict[str, str]], budget: Budget, max_bytes: int):
    if budget.expired():
        raise FetchError('本次抓取总预算用尽')
    return get(url, headers=headers, timeout=min(limits.REQUEST_TIMEOUT, max(1.0, budget.remaining())), max_bytes=max_bytes, deadline=budget.deadline)

def get_json(url: str, headers: Optional[Dict[str, str]], validator: Callable[[Any], bool], budget: Budget) -> Any:

    def once() -> Any:
        response = _request(url, headers, budget, limits.MAX_RESPONSE_BYTES)
        try:
            payload = json.loads(response.text)
        except ValueError as exc:
            raise FetchError('响应不是合法 JSON') from exc
        if not validator(payload):
            raise FetchError('响应不是预期结构')
        return payload
    return with_retry(once, budget)

def get_text(url: str, headers: Optional[Dict[str, str]], validator: Callable[[str], bool], budget: Budget) -> str:

    def once() -> str:
        response = _request(url, headers, budget, limits.MAX_FEED_BYTES)
        text = response.text
        if not validator(text):
            raise FetchError('响应不是预期结构')
        return text
    return with_retry(once, budget)

def _error_text(exc: Exception) -> str:
    text = ' '.join(str(exc).splitlines()).strip()
    if len(text) > 500:
        return text[:499] + '…'
    return text

def _outcome(source: str, key: str, name: str) -> Dict[str, Any]:
    return {'source': source, 'key': key, 'name': name, 'items': [], 'error': '', 'avatar': ''}

def fetch_hot(budget: Budget) -> Dict[str, Any]:
    result = _outcome('douyin_hot', 'hot', '抖音热榜')
    try:
        data = get_json(douyin_hot.HOT_URL, None, douyin_hot.valid, budget)
        result['items'] = douyin_hot.parse(data)
    except Exception as exc:
        result['error'] = _error_text(exc)
    return result

def fetch_person(person: Dict[str, Any], budget: Budget) -> Dict[str, Any]:
    platform = str(person.get('platform') or '')
    name = str(person.get('name') or '')
    identity = config_mod.person_identity_of(person)
    result = _outcome(platform, identity, name)
    if budget.expired():
        result['error'] = '本次抓取总预算用尽'
        return result
    try:
        if platform == 'bilibili':
            mid = str(person.get('uid') or '')
            data = get_json(bilibili.build_url(mid), bilibili.headers(mid), bilibili.valid, budget)
            result['items'] = bilibili.parse(data, mid, name)
            result['avatar'] = bilibili.avatar_url(data)
            if not result['avatar'] and (not budget.expired()):
                try:
                    info = get_json(bilibili.build_avatar_url(mid), bilibili.headers(mid), bilibili.valid, budget)
                    result['avatar'] = bilibili.avatar_url(info)
                except Exception:
                    result['avatar'] = ''
        elif platform == 'rss':
            feed = str(person.get('url') or '')
            text = get_text(feed, None, rss.validate_feed, budget)
            result['items'] = rss.parse(text, base_url=feed, owner_id=identity, name=name)
            result['avatar'] = rss.feed_avatar(text, feed)
        else:
            result['error'] = '未知平台：%s' % platform
    except Exception as exc:
        result['error'] = _error_text(exc)
    return result

def _sniff_mime(data: bytes) -> str:
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    return ''

URL_INDEX_NAME = '_urls.json'

def _url_index_path(base: Optional[Path]) -> Path:
    return paths.covers_dir(base) / URL_INDEX_NAME

def _read_url_index(base: Optional[Path]) -> Dict[str, str]:
    try:
        data = paths.read_json(_url_index_path(base))
    except paths.PathError:
        return {}
    return {str(key): str(value) for key, value in data.items() if isinstance(value, str)}

def _write_url_index(base: Optional[Path], mapping: Dict[str, str]) -> None:
    folder = paths.covers_dir(base)
    live = {url: name for url, name in mapping.items() if name and (folder / name).is_file()}
    try:
        paths.write_json(_url_index_path(base), live)
    except (paths.PathError, OSError):
        pass

def _download_image(url: str, folder: Path, budget: Budget, max_bytes: int, kind: str) -> Tuple[str, str]:
    original = https_url(url)
    if not original:
        return ('', '非法的图片地址')
    candidates = []
    variant = bilibili.thumbnail_url(original, kind)
    if variant and variant != original:
        candidates.append(variant)
    candidates.append(original)
    last_error = ''
    for candidate in candidates:
        try:
            response = get(candidate, headers=bilibili.cover_headers(candidate), timeout=min(limits.COVER_TIMEOUT, max(0.5, budget.remaining())), max_bytes=max_bytes, deadline=budget.deadline)
            data = response.body
            mime = _sniff_mime(data)
            if mime not in IMAGE_EXT:
                last_error = '非图片类型（魔数校验未通过）'
                continue
            digest = hashlib.sha1(data).hexdigest()
            name = '%s.%s' % (digest, IMAGE_EXT[mime])
            target = folder / name
            if not target.exists():
                paths.atomic_write_bytes(target, data)
            return ('covers/%s' % name, '')
        except Exception as exc:
            last_error = _error_text(exc)
    return ('', last_error)

def _max_bytes_of(kind: str) -> int:
    return limits.AVATAR_MAX_BYTES if kind == 'avatar' else limits.COVER_MAX_BYTES

def _download_batch(tasks: List[Tuple[str, str]], folder: Path, base: Optional[Path]) -> Tuple[Dict[str, str], Dict[str, Dict[str, int]]]:
    """一次线程池下载所有图片；同一 URL 命中本地缓存就不再发请求。"""
    counts: Dict[str, Dict[str, int]] = {'avatar': {'cached': 0, 'loaded': 0, 'failed': 0}, 'cover': {'cached': 0, 'loaded': 0, 'failed': 0}}
    mapping: Dict[str, str] = {}
    if not tasks:
        return (mapping, counts)
    folder.mkdir(parents=True, exist_ok=True)
    index = _read_url_index(base)
    pending: List[Tuple[str, str]] = []
    for url, kind in tasks:
        name = index.get(url, '')
        if name and (folder / name).is_file():
            mapping[url] = 'covers/%s' % name
            counts[kind]['cached'] += 1
        else:
            pending.append((url, kind))
    targets = pending[:limits.COVER_MAX_PER_RUN]
    if targets:
        budget = Budget(limits.COVER_BUDGET_SECONDS)
        with ThreadPoolExecutor(max_workers=limits.COVER_WORKERS) as pool:
            results = list(pool.map(lambda task: _download_image(task[0], folder, budget, _max_bytes_of(task[1]), task[1]), targets))
        changed = False
        for (url, kind), (file_name, _error) in zip(targets, results):
            mapping[url] = file_name
            if file_name:
                counts[kind]['loaded'] += 1
                index[url] = Path(file_name).name
                changed = True
            else:
                counts[kind]['failed'] += 1
        if changed:
            _write_url_index(base, index)
    return (mapping, counts)

def download_media(fetched: List[Dict[str, Any]], items: List[Item], base: Optional[Path]=None) -> Dict[str, Any]:
    """头像与封面合成一批并发下载：一次线程池、一份 URL 缓存，不再两轮串行等待。"""
    tasks: List[Tuple[str, str]] = []
    seen = set()
    for result in fetched:
        if result.get('error') or not result.get('items'):
            continue
        url = str(result.get('avatar') or '').strip()
        if url and url not in seen:
            seen.add(url)
            tasks.append((url, 'avatar'))
    for item in items:
        url = (item.cover or '').strip()
        if url and url not in seen:
            seen.add(url)
            tasks.append((url, 'cover'))
    mapping, counts = _download_batch(tasks, paths.covers_dir(base), base)
    for result in fetched:
        url = str(result.get('avatar') or '').strip()
        result['avatar_file'] = mapping.get(url, '') if url else ''
    for item in items:
        item.cover_file = mapping.get((item.cover or '').strip(), '')
    return {
        'avatars': {'requested': counts['avatar']['cached'] + counts['avatar']['loaded'] + counts['avatar']['failed'], 'cached': counts['avatar']['cached'], 'loaded': counts['avatar']['loaded'], 'failed': counts['avatar']['failed'], 'mapped': sum((1 for result in fetched if result.get('avatar_file')))},
        'covers': {'requested': counts['cover']['cached'] + counts['cover']['loaded'] + counts['cover']['failed'], 'cached': counts['cover']['cached'], 'loaded': counts['cover']['loaded'], 'failed': counts['cover']['failed'], 'mapped': sum((1 for item in items if item.cover_file))},
    }

def _select_people(people: List[Dict[str, Any]], cursor: Any, limit: int=limits.MAX_SUBJECTS_PER_RUN) -> Tuple[List[Dict[str, Any]], int, bool, int]:
    total = len(people)
    if total <= limit:
        return (list(people), 0, False, 0)
    start = int(cursor or 0) % total
    selected = [people[(start + index) % total] for index in range(limit)]
    next_cursor = (start + limit) % total
    return (selected, next_cursor, True, start)

def _target_row(person: Dict[str, Any]) -> Dict[str, Any]:
    return {'source': person.get('platform'), 'key': config_mod.person_identity_of(person), 'name': person.get('name')}

def _selection(config: Dict[str, Any], base: Optional[Path], subjects: Optional[List[str]]) -> Tuple[List[Dict[str, Any]], bool, Any, bool, int]:
    people_all = config_mod.enabled_people(config)
    state = database.read_state(base)
    if subjects is not None:
        wanted = set(subjects)
        people = [person for person in people_all if config_mod.person_identity_of(person) in wanted]
        return (people, False, state.get('people_cursor', 0), False, 0)
    people, next_cursor, wrapped, start = _select_people(people_all, state.get('people_cursor'), limits.MAX_SUBJECTS_PER_RUN)
    return (people, True, next_cursor, wrapped, start)

def _plan(config: Dict[str, Any], base: Optional[Path]=None, subjects: Optional[List[str]]=None) -> Dict[str, Any]:
    people, include_hot, next_cursor, wrapped, start = _selection(config, base, subjects)
    if subjects is not None:
        targets = [_target_row(person) for person in people]
        cursor_info: Dict[str, Any] = {}
    else:
        targets = [{'source': 'douyin_hot', 'key': 'hot', 'name': '抖音热榜'}]
        targets.extend((_target_row(person) for person in people))
        cursor_info = {'cursor': {'start': start, 'next': next_cursor, 'wrapped': wrapped}}
    result = {'ok': True, 'dry_run': True, 'targets': targets, 'people': len(people), 'hot': include_hot, 'retention_days': int((config.get('settings') or {}).get(config_mod.SETTING_RETENTION, limits.RETENTION_DAYS))}
    result.update(cursor_info)
    return result

def _fetch_all(people: List[Dict[str, Any]], budget: Budget, include_hot: bool=True) -> List[Dict[str, Any]]:
    with ThreadPoolExecutor(max_workers=limits.MAX_WORKERS) as pool:
        hot_future = pool.submit(fetch_hot, budget) if include_hot else None
        person_futures = [pool.submit(fetch_person, person, budget) for person in people]
        fetched = [hot_future.result()] if hot_future is not None else []
        for future in person_futures:
            fetched.append(future.result())
    return fetched

def _store_results(fetched: List[Dict[str, Any]], stamp: str, base: Optional[Path], summary: Dict[str, Any]) -> None:
    for result in fetched:
        entry = {'source': result['source'], 'key': result['key'], 'name': result.get('name') or result['key'], 'items': len(result['items']), 'error': result.get('error') or ''}
        if entry['error']:
            summary['errors'].append('%s：%s' % (entry['name'], entry['error']))
            summary['subjects'].append(entry)
            continue
        if not result['items']:
            entry['note'] = '本次没有取到条目，未写入快照'
            summary['subjects'].append(entry)
            continue
        try:
            written = database.write_snapshot(result['source'], result['key'], entry['name'], result['items'], stamp, base, avatar_file=result.get('avatar_file') or '')
        except (paths.PathError, ValueError, OSError) as exc:
            entry['error'] = '写入失败：%s' % exc
            summary['errors'].append('%s：%s' % (entry['name'], entry['error']))
            summary['subjects'].append(entry)
            continue
        entry['path'] = str(written['path'].relative_to(paths.root(base))).replace('\\', '/')
        entry['sequence'] = written['sequence']
        entry['overwritten'] = written['overwritten']
        summary['written'] += 1
        if written['overwritten']:
            summary['overwritten'] += 1
        summary['subjects'].append(entry)

def run_fetch(base: Optional[Path]=None, dry_run: bool=False, now: Optional[str]=None, subjects: Optional[List[str]]=None, cache: Optional[Dict[Any, Any]]=None) -> Dict[str, Any]:
    config = config_mod.load_config(base)
    if dry_run:
        return _plan(config, base, subjects)
    if cache is None:
        cache = {}
    stamp = str(now or now_iso())
    summary: Dict[str, Any] = {'ok': True, 'fetched_at': stamp, 'subjects': [], 'errors': [], 'written': 0, 'overwritten': 0, 'covers': {}, 'avatars': {}, 'pruned': {}}
    paths.ensure_dirs(base)
    budget = Budget(limits.FETCH_BUDGET_SECONDS)
    people, include_hot, next_cursor, wrapped, start = _selection(config, base, subjects)
    if wrapped:
        summary['errors'].append('关注数 %d 超过单次上限 %d：本次抓取第 %d–%d 位（按名单轮转），下次从第 %d 位继续' % (len(config_mod.enabled_people(config)), limits.MAX_SUBJECTS_PER_RUN, start + 1, start + len(people), next_cursor + 1))
        summary['people_cursor'] = {'start': start, 'next': next_cursor}
    fetched = _fetch_all(people, budget, include_hot=include_hot)
    all_items: List[Item] = []
    for result in fetched:
        all_items.extend(result['items'])
    media_stats = download_media(fetched, all_items, base)
    summary['avatars'] = media_stats['avatars']
    summary['covers'] = media_stats['covers']
    _store_results(fetched, stamp, base, summary)
    retention = int((config.get('settings') or {}).get(config_mod.SETTING_RETENTION, limits.RETENTION_DAYS))
    summary['retention_days'] = retention
    summary['pruned'] = database.prune(retention, base, dry_run=False, cache=cache)
    database.write_state({'schema_version': 1, 'last_fetch_at': stamp, 'retention_days': retention, 'people_cursor': next_cursor, 'subjects': [{'source': entry['source'], 'key': entry['key'], 'name': entry['name'], 'items': entry['items'], 'error': entry.get('error', '')} for entry in summary['subjects']]}, base)
    summary['ok'] = bool(summary['written'])
    return summary
