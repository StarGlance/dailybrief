# Contributing

Thanks for taking a look. This project is intentionally small and dependency-free.

## Ground rules

- Python 3.8+ standard library only. No third-party runtime dependencies.
- No JavaScript in the generated HTML. No external CSS/JS/fonts.
- All network access must go through `scripts/safe_http.py`.
- New schema fields must be optional, so old data still validates.

## Setup

```bash
git clone <repo-url> news-summary
cd news-summary
python3 scripts/cli.py --version
python3 -m compileall -q scripts tests
python3 -m unittest discover -s tests -v
```

## Where to change what

| You want to | Read |
|---|---|
| add a data source | `references/maintain.md` → 加一个源 |
| change a setting | `references/maintain.md` → 改 schema |
| change the layout | `assets/template.html` + `scripts/render.py` |
| change fetching / caching | `scripts/fetch.py` |
| change delivery | `scripts/deliver.py` |

## Pull request checklist

- [ ] `python -m compileall -q scripts tests` passes
- [ ] `python -m unittest discover -s tests -v` is green
- [ ] `python scripts/cli.py --version` prints the expected version
- [ ] `manifest.json` regenerated if production files changed
- [ ] Docs updated (`manual.md` for behavior, `maintain.md` for internals)
- [ ] No new runtime dependency, no JS in output

## Tests

- Fixtures must use relative dates via `tests/support.py`; never hard-code absolute dates.
- Add a regression test for every bug fix.
