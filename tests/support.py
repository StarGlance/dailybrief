import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.dont_write_bytecode = True
SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_ROOT / 'scripts'
FIXTURES = Path(__file__).resolve().parent / 'fixtures'
COPY_NAMES = ('scripts', 'assets', 'references', 'agents', 'tools', 'tests', 'docs', 'VERSION', 'SKILL.md', 'README.md', 'CHANGELOG.md', 'SECURITY.md', 'LICENSE', 'manifest.json')
_ORIGINAL_KEYS = ('get', 'get_json', 'get_text', '_download_image')
_ORIGINALS = {}
def temp_skill():
    root = Path(tempfile.mkdtemp(prefix='dailybrief-test-'))
    for name in COPY_NAMES:
        src, dst = SKILL_ROOT / name, root / name
        if src.is_dir():
            shutil.copytree(str(src), str(dst), ignore=shutil.ignore_patterns('__pycache__'))
        elif src.is_file():
            shutil.copyfile(str(src), str(dst))
    (root / 'database').mkdir(exist_ok=True)
    (root / 'result').mkdir(exist_ok=True)
    return root
def drop_skill(root):
    shutil.rmtree(str(root), ignore_errors=True)
def fixture(name):
    return (FIXTURES / name).read_text(encoding='utf-8')
def fixture_json(name):
    return json.loads(fixture(name))
def _run(cmd, root, label, args, expect, timeout):
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')
    env.pop('DAILYBRIEF_ALLOW_FORCE', None)
    p = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout, env=env)
    if expect is not None and p.returncode != expect:
        raise AssertionError('%s 退出码 %d（期望 %d）\nSTDOUT:\n%s\nSTDERR:\n%s' % (label, p.returncode, expect, p.stdout, p.stderr))
    return p.returncode, p.stdout, p.stderr
def run_cli(root, *args, expect=0, timeout=180):
    return _run([sys.executable, str(root / 'scripts' / 'cli.py')] + [str(a) for a in args], root, '命令 ' + ' '.join(str(a) for a in args), args, expect, timeout)
def run_script(root, relative, *args, expect=0):
    return _run([sys.executable, str(root / relative)] + [str(a) for a in args], root, '脚本 ' + relative, args, expect, 120)
def run_json(root, *args, expect=0):
    _, out, _ = run_cli(root, *(tuple(args) + ('--json',)), expect=expect)
    try:
        return json.loads(out)
    except ValueError as exc:
        raise AssertionError('输出不是合法 JSON：\n%s' % out) from exc
def import_scripts(root):
    if str(SCRIPTS_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPTS_DIR))
    import cli_text, commands, compose, config, database, entry, fetch, limits, media, models, paths, render, safe_http, search
    paths.SKILL_ROOT = Path(root)
    if not _ORIGINALS:
        for key in _ORIGINAL_KEYS:
            _ORIGINALS[key] = getattr(fetch, key)
    return {'paths': paths, 'models': models, 'config': config, 'database': database, 'fetch': fetch, 'compose': compose, 'render': render, 'search': search, 'entry': entry, 'limits': limits, 'media': media, 'safe_http': safe_http, 'commands': commands, 'cli_text': cli_text}
def original(name):
    return _ORIGINALS[name]
def restore_fetch(fetch_module):
    for key, value in _ORIGINALS.items():
        setattr(fetch_module, key, value)
class SkillTest(unittest.TestCase):
    def setUp(self):
        self.root = temp_skill()
        self.mods = import_scripts(self.root)
        for name in ('paths', 'models', 'config', 'database', 'fetch', 'compose', 'render', 'search', 'entry', 'limits', 'media', 'safe_http', 'commands', 'cli_text'):
            setattr(self, name, self.mods[name])
        self.cfg = self.config_mod = self.config
        self.db = self.database
        self.http = self.safe_http
    def tearDown(self):
        restore_fetch(self.fetch)
        drop_skill(self.root)
def write_config(root, people=None, zones=None, **settings):
    import_scripts(root)
    import config as config_mod
    import paths as paths_mod
    data = config_mod.default_config()
    if people:
        data['people'] = people
    if zones:
        data['zones'] = zones
    for k, v in settings.items():
        data['settings'][k] = v
    return paths_mod.write_json(root / 'config.json', data)
def mark_ready(root):
    run_cli(root, 'entry', '--mark-only')
    run_cli(root, 'entry', '--choose', '1')
def today_at(hour=8, minute=0):
    from datetime import datetime
    return datetime.now().astimezone().replace(hour=hour, minute=minute, second=0, microsecond=0).isoformat()
def at_local(date_str, hour=12, minute=0):
    from datetime import datetime
    return datetime.strptime(date_str, '%Y-%m-%d').replace(hour=hour, minute=minute, second=0, microsecond=0).astimezone().isoformat()
def make_item(models, id_, source, date_str, hour=12, owner='1000001', title=None, summary=None, cover='', author='', url=None):
    return models.Item(id=id_, source=source, title=title if title is not None else '标题 %s' % id_, summary=summary if summary is not None else '摘要 %s' % id_, url=url if url is not None else 'https://example.com/%s' % id_, owner_id=owner, author=author, published_at=at_local(date_str, hour) if date_str else '', cover_file=cover)
def seed_person_snapshot(db, root, source, key, name, items, date_str, hour=8, avatar_file=''):
    return db.write_snapshot(source, key, name, items, at_local(date_str, hour), root, avatar_file=avatar_file)
def seed_hot_snapshot(db, root, items, date_str, hour=9):
    return db.write_snapshot('douyin_hot', 'hot', '抖音热榜', items, at_local(date_str, hour), root)
