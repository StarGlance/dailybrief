from __future__ import annotations
import ast
import io
import re
import tokenize
import unittest
from pathlib import Path
from typing import Iterator, List
SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL_ROOT / 'scripts'
ALLOWLIST = {'main', 'safe_component'}
_CONSTANT_RE = re.compile('^[A-Z][A-Z0-9_]{2,}$')
def _top_level_names(text: str) -> Iterator[str]:
    tree = ast.parse(text)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node.name
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and _CONSTANT_RE.match(target.id):
                    yield target.id
        elif isinstance(node, ast.AnnAssign):
            if isinstance(node.target, ast.Name) and _CONSTANT_RE.match(node.target.id):
                yield node.target.id
def _strip_comments(text: str) -> str:
    pieces: List[str] = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                continue
            pieces.append(token.string)
    except (tokenize.TokenError, IndentationError):
        return text
    return '\n'.join(pieces)
class HygieneTest(unittest.TestCase):
    def test_no_unreferenced_top_level_symbols(self):
        script_texts = {path: path.read_text(encoding='utf-8') for path in sorted(SCRIPTS.rglob('*.py'))}
        combined_scripts = '\n'.join((_strip_comments(text) for text in script_texts.values()))
        dead: List[str] = []
        for path, text in script_texts.items():
            for name in sorted(set(_top_level_names(text))):
                if name in ALLOWLIST:
                    continue
                pattern = re.compile('\\b' + re.escape(name) + '\\b')
                if len(pattern.findall(combined_scripts)) <= 1:
                    dead.append('%s: %s' % (path.relative_to(SKILL_ROOT).as_posix(), name))
        self.assertEqual(dead, [], '发现仅测试引用或未被引用的顶层符号：\n' + '\n'.join(dead))
if __name__ == '__main__':
    unittest.main()
