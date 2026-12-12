# Example output

`信息总结.example.html` is generated from `tests/fixtures` (fake data), not from live sources.

Regenerate:

```bash
python3 scripts/cli.py --workspace /tmp/demo entry --mark-only
python3 scripts/cli.py --workspace /tmp/demo entry --choose 1
python3 scripts/cli.py --workspace /tmp/demo run --fixtures tests/fixtures --out /tmp/demo/out
cp /tmp/demo/out/信息总结.html examples/信息总结.example.html
```

Open the file directly in a browser — it has no external dependencies and works offline.
