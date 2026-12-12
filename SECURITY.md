# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 6.3.x | Yes |
| 6.1.x | No |

## Reporting a vulnerability

Use GitHub Private Vulnerability Reporting (Security → Report a vulnerability). If that is unavailable, open an issue that only asks for a private channel — do not post details publicly. Expect an initial response within 7 days.

## Design

- **Single network egress**: every request goes through `scripts/safe_http.py`. Source modules must not import `urllib`, `requests` or `socket` directly.
- **SSRF defense**: HTTPS only by default; credentials in URLs, non-80/443 ports, private / loopback / link-local / cloud-metadata addresses are rejected. All resolved IPs must be public; the connection is pinned to a validated IP while TLS SNI keeps the original host.
- **Redirects**: at most 3 hops, re-validated per hop.
- **Limits**: response byte caps and deadlines; no partial data is written on timeout.
- **No secrets**: the skill never reads `~/.ssh`, cookies, tokens or memory files, and never stores credentials.
- **Output**: no JS, no external CSS/JS/fonts, CSP `default-src 'none'; style-src 'unsafe-inline'; img-src data:`, 5 MB hard cap.
- **Filesystem**: writes only to `<skill>/result/` (or `--out`) and `<workspace>/.news-summary/`; user paths pass `safe_join` / `resolve_snapshot`; snapshots reject traversal, absolute paths and symlinks.
- **Host bridge inbox**: validated for source, subject, timestamps, expiry and item caps before use.

## Network allowlist

`api.bilibili.com`, `www.iesdouyin.com`, plus RSS/Atom URLs configured by the user. `安全.允许HTTP=true` is an explicit downgrade and is off by default.

## Out of scope

- Upstream rate limiting or API changes (412/429) — reported as source failures, not vulnerabilities.
- Content accuracy of third-party feeds.
