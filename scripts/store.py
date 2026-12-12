"""SQLite store, OS-level writer lock, snapshots, and retention."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Set

from contracts import validate_instance
from models import Item, cutoff_iso, normalize_url, now_iso
from paths import (
    backups_dir,
    db_path,
    list_snapshots,
    resolve_snapshot,
    state_dir,
    unique_backup_path,
)

SCHEMA_VERSION = 7
MAX_QUERY_ITEMS = 3000
MAX_QUERY_ROWS = 2000
MAX_QUERY_HARD = 10000
MAX_RUNS = 200
MAX_DETAIL = 8000
ITEM_FIELDS = (
    "id",
    "source",
    "title",
    "url",
    "native_id",
    "owner_id",
    "author",
    "published_at",
    "summary",
    "cover",
    "zone",
    "fetched_at",
)


def _row_to_item(row: sqlite3.Row) -> Item:
    """Explicit column mapping: never Item(**dict(row)) once the table grows."""
    return Item(**{key: row[key] for key in ITEM_FIELDS})


class StoreError(RuntimeError):
    pass


class FileLock:
    """OS-level exclusive lock. The lock file is intentionally persistent."""

    def __init__(self, workspace: Path, timeout: float = 8.0):
        self.path = state_dir(workspace) / "news.lock"
        self.timeout = timeout
        self.token = uuid.uuid4().hex
        self.handle: Optional[Any] = None

    def _try_lock(self) -> bool:
        if os.name == "nt":
            import msvcrt

            try:
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
                return True
            except OSError:
                return False
        import fcntl

        try:
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def __enter__(self) -> "FileLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("a+", encoding="utf-8")
        self.handle.seek(0)
        deadline = time.time() + self.timeout
        while time.time() < deadline:
            if self._try_lock():
                self.handle.seek(0)
                self.handle.truncate()
                self.handle.write(
                    json.dumps(
                        {
                            "token": self.token,
                            "pid": os.getpid(),
                            "acquired_at": now_iso(),
                        },
                        ensure_ascii=False,
                    )
                )
                self.handle.flush()
                return self
            time.sleep(0.08)
        self.handle.close()
        self.handle = None
        raise StoreError("另一个生成任务正在运行")

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.handle is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                try:
                    self.handle.seek(0)
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                import fcntl

                try:
                    fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
        finally:
            self.handle.close()
            self.handle = None


class Store:
    def __init__(self, workspace: Path):
        self.workspace = workspace
        self.path = db_path(workspace)
        self.last_merged = 0

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(self.path), timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self.connect()
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def _backup_for_migration(self, connection: Optional[sqlite3.Connection] = None) -> None:
        if not self.path.exists():
            return
        target = unique_backup_path(backups_dir(self.workspace), "news", ".db")
        try:
            if connection is not None:
                connection.execute("PRAGMA wal_checkpoint(FULL)")
            tmp = target.with_suffix(".db.tmp")
            shutil.copy2(str(self.path), str(tmp))
            check = sqlite3.connect(str(tmp))
            try:
                row = check.execute("PRAGMA integrity_check").fetchone()
                if not row or row[0] != "ok":
                    raise StoreError("迁移备份完整性检查失败")
            finally:
                check.close()
            tmp.replace(target)
        except Exception:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def init(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL DEFAULT '',
                    native_id TEXT NOT NULL DEFAULT '',
                    url_key TEXT NOT NULL DEFAULT '',
                    owner_id TEXT NOT NULL DEFAULT '',
                    author TEXT NOT NULL DEFAULT '',
                    published_at TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    cover TEXT NOT NULL DEFAULT '',
                    zone TEXT NOT NULL DEFAULT '关注',
                    fetched_at TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL DEFAULT '',
                    last_pushed_at TEXT NOT NULL DEFAULT ''
                );
                CREATE INDEX IF NOT EXISTS idx_items_published ON items(published_at);
                CREATE INDEX IF NOT EXISTS idx_items_source ON items(source);
                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT '',
                    ok INTEGER NOT NULL DEFAULT 0,
                    detail TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            row = connection.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
            current = 0
            if row is not None:
                try:
                    current = int(row["value"])
                except (TypeError, ValueError):
                    current = 0
            if current > SCHEMA_VERSION:
                raise StoreError(
                    "数据库 schema %d 比当前程序 %d 新：请升级技能，或恢复升级前的备份"
                    % (current, SCHEMA_VERSION)
                )
            if current and current < SCHEMA_VERSION:
                self._backup_for_migration(connection)
            # Columns first, version row last: a crash mid-migration must not
            # leave a database that claims to be newer than it is.
            self._migrate_item_columns(connection)
            connection.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_source_url ON items(source, url)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_source_native ON items(source, native_id)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_source_url_key ON items(source, url_key)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_source_owner ON items(source, owner_id)"
            )

    def _migrate_item_columns(self, connection: sqlite3.Connection) -> None:
        """Add v5 columns in place. Backfill only when a column is first added."""
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(items)").fetchall()}
        if "first_seen_at" not in columns:
            connection.execute("ALTER TABLE items ADD COLUMN first_seen_at TEXT NOT NULL DEFAULT ''")
            connection.execute("UPDATE items SET first_seen_at = fetched_at WHERE first_seen_at = ''")
        if "last_pushed_at" not in columns:
            connection.execute("ALTER TABLE items ADD COLUMN last_pushed_at TEXT NOT NULL DEFAULT ''")
            connection.execute("UPDATE items SET last_pushed_at = fetched_at WHERE last_pushed_at = ''")
        if "native_id" not in columns:
            connection.execute("ALTER TABLE items ADD COLUMN native_id TEXT NOT NULL DEFAULT ''")
        if "url_key" not in columns:
            connection.execute("ALTER TABLE items ADD COLUMN url_key TEXT NOT NULL DEFAULT ''")
            self._backfill_url_keys(connection)
        if "owner_id" not in columns:
            # No backfill: older rows cannot be attributed to a follow, and a
            # guessed owner would delete or move someone else's items.
            connection.execute("ALTER TABLE items ADD COLUMN owner_id TEXT NOT NULL DEFAULT ''")

    def _backfill_url_keys(self, connection: sqlite3.Connection) -> None:
        """Compute url_key in Python: SQLite cannot normalize URLs."""
        rows = connection.execute(
            "SELECT id, url FROM items WHERE url != '' AND url_key = ''"
        ).fetchall()
        for row in rows:
            key = normalize_url(row["url"])
            if key:
                connection.execute(
                    "UPDATE items SET url_key = ? WHERE id = ?", (key, row["id"])
                )

    def upsert_items(self, items: Iterable[Item]) -> int:
        batch = list(items)[:MAX_QUERY_ITEMS]
        if not batch:
            self.last_merged = 0
            return 0
        for item in batch:
            errors = item.validate()
            if errors:
                raise StoreError("；".join(errors))
            schema_errors = validate_instance(item.to_dict(), "contracts.schema.json", "Item")
            if schema_errors:
                raise StoreError("；".join(schema_errors[:3]))
        with self._connection() as connection:
            merged = self._adopt_items(connection, batch)
            rows = []
            for item in batch:
                rows.append(
                    (
                        item.id,
                        item.source,
                        item.title,
                        item.url,
                        item.native_id,
                        normalize_url(item.url),
                        item.owner_id,
                        item.author,
                        item.published_at,
                        item.summary,
                        item.cover,
                        item.zone,
                        item.fetched_at,
                        item.fetched_at,
                    )
                )
            before = connection.total_changes
            connection.executemany(
                """
                INSERT INTO items
                (id, source, title, url, native_id, url_key, owner_id, author, published_at, summary, cover, zone, fetched_at, first_seen_at, last_pushed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '')
                ON CONFLICT(id) DO UPDATE SET
                    title = excluded.title,
                    url = CASE WHEN excluded.url != '' THEN excluded.url ELSE items.url END,
                    url_key = CASE WHEN excluded.url_key != '' THEN excluded.url_key ELSE items.url_key END,
                    native_id = CASE WHEN excluded.native_id != '' THEN excluded.native_id ELSE items.native_id END,
                    owner_id = CASE WHEN excluded.owner_id != '' THEN excluded.owner_id ELSE items.owner_id END,
                    author = excluded.author,
                    published_at = excluded.published_at,
                    summary = excluded.summary,
                    cover = excluded.cover,
                    zone = excluded.zone,
                    fetched_at = excluded.fetched_at
                """,
                rows,
            )
            changed = connection.total_changes - before
        self.last_merged = merged
        return changed

    def _adopt_items(self, connection: sqlite3.Connection, items: List[Item]) -> int:
        """Reuse existing ids across every identity key, then merge the rest.

        Rows are nodes of a union-find forest: each (source, key) group unions
        its rows, and one incoming item unions every row its native_id/url_key/url
        reaches, so a batch that changes one key keeps both legacy rows in a
        single entry.  The earliest row of a touched component survives; the
        others are deleted and their last_pushed_at is kept on the survivor.
        """
        if not items:
            return 0
        sources = sorted({item.source for item in items if item.source})
        groups: Dict[str, Dict[tuple, Set[str]]] = {"native_id": {}, "url_key": {}, "url": {}}
        rows: Dict[str, Dict[str, Any]] = {}
        for column, values, where in self._identity_queries(items):
            for row in self._candidate_rows(connection, column, values, sources, where):
                rows.setdefault(
                    row["id"],
                    {"first_seen_at": row["first_seen_at"], "last_pushed_at": row["last_pushed_at"]},
                )
                groups[column].setdefault((row["source"], row["ikey"]), set()).add(row["id"])
        if not rows:
            return 0

        parent: Dict[str, str] = {}

        def find(node: str) -> str:
            root = node
            while parent.get(root, root) != root:
                root = parent[root]
            while parent.get(node, node) != root:
                parent[node], node = root, parent[node]
            return root

        def union(left: str, right: str) -> None:
            root_left, root_right = find(left), find(right)
            if root_left != root_right:
                parent[root_right] = root_left

        for mapping in groups.values():
            for ids in mapping.values():
                ordered = sorted(ids)
                for other in ordered[1:]:
                    union(ordered[0], other)
        # One batch item may reach a different legacy row per key (the native id
        # changed while the URL stayed): same content, so join those rows.
        reached_by_item: List[Set[str]] = []
        for item in items:
            reached: Set[str] = set()
            for column in ("native_id", "url_key", "url"):
                key = self._identity_key(column, item)
                if key:
                    reached |= groups[column].get((item.source, key), set())
            ordered = sorted(reached)
            for other in ordered[1:]:
                union(ordered[0], other)
            reached_by_item.append(reached)

        components: Dict[str, Dict[str, Any]] = {}
        for row_id, meta in rows.items():
            component = components.setdefault(
                find(row_id), {"ids": [], "last_pushed_at": "", "survivor": row_id}
            )
            component["ids"].append(row_id)
            pushed = meta["last_pushed_at"]
            if pushed and (not component["last_pushed_at"] or pushed > component["last_pushed_at"]):
                component["last_pushed_at"] = pushed
        for component in components.values():
            component["ids"].sort(key=lambda row_id: (rows[row_id]["first_seen_at"], row_id))
            component["survivor"] = component["ids"][0]

        touched: Dict[str, Dict[str, Any]] = {}
        for item, reached in zip(items, reached_by_item):
            if not reached:
                continue
            root = find(sorted(reached)[0])
            item.id = components[root]["survivor"]
            touched[root] = components[root]

        merged = 0
        survivor_for: Dict[str, str] = {}
        for component in touched.values():
            survivor = component["survivor"]
            for row_id in component["ids"]:
                if row_id == survivor:
                    continue
                connection.execute("DELETE FROM items WHERE id = ?", (row_id,))
                survivor_for[row_id] = survivor
                merged += 1
            connection.execute(
                "UPDATE items SET last_pushed_at = ? WHERE id = ? AND last_pushed_at != ?",
                (component["last_pushed_at"], survivor, component["last_pushed_at"]),
            )
        if merged:
            # A row deleted here must never come back through this same batch.
            for item in items:
                if item.id in survivor_for:
                    item.id = survivor_for[item.id]
        return merged

    @staticmethod
    def _identity_key(column: str, item: Item) -> str:
        if column == "native_id":
            return item.native_id or ""
        if column == "url_key":
            return normalize_url(item.url) if item.url else ""
        return item.url or ""

    def _identity_queries(self, items: List[Item]) -> List[tuple]:
        """(column, values, where) triples for every identity key in this batch."""
        native_ids = sorted({item.native_id for item in items if item.native_id})
        url_keys = sorted({normalize_url(item.url) for item in items if item.url})
        raw_urls = sorted({item.url for item in items if item.url})
        return [
            ("native_id", native_ids, "native_id != ''"),
            ("url_key", url_keys, "url_key != ''"),
            ("url", raw_urls, "url != '' AND url_key = ''"),
        ]

    def _candidate_rows(
        self,
        connection: sqlite3.Connection,
        column: str,
        values: List[str],
        sources: List[str],
        where: str,
    ) -> List[sqlite3.Row]:
        """Rows matching one identity column; the caller unions them."""
        if not values or not sources:
            return []
        found: List[sqlite3.Row] = []
        source_placeholders = ",".join("?" for _ in sources)
        for start in range(0, len(values), 400):
            chunk = values[start : start + 400]
            placeholders = ",".join("?" for _ in chunk)
            found.extend(
                connection.execute(
                    "SELECT id, source, %s AS ikey, first_seen_at, last_pushed_at FROM items "
                    "WHERE %s AND source IN (%s) AND %s IN (%s)"
                    % (column, where, source_placeholders, column, placeholders),
                    tuple(sources) + tuple(chunk),
                ).fetchall()
            )
        return found


    def query_items(
        self,
        since_days: int = 7,
        limit: int = 0,
        source: str = "",
        author: str = "",
        zone: str = "",
        query: str = "",
    ) -> List[Item]:
        days = max(1, min(30, int(since_days or 7)))
        clauses = ["published_at >= ?"]
        params: List[Any] = [cutoff_iso(days)]
        if source:
            clauses.append("source = ?")
            params.append(source)
        if author:
            clauses.append("author = ?")
            params.append(author)
        if zone:
            clauses.append("zone = ?")
            params.append(zone)
        if query:
            clauses.append("(title LIKE ? OR summary LIKE ? OR author LIKE ?)")
            like = "%" + query[:100] + "%"
            params.extend([like, like, like])
        sql = "SELECT %s FROM items WHERE %s ORDER BY published_at DESC" % (", ".join(ITEM_FIELDS), " AND ".join(clauses))
        # A report must never load an unbounded database into memory.  Callers
        # may narrow this, but cannot remove the cap.
        max_rows = MAX_QUERY_ROWS
        if limit and limit > 0:
            max_rows = min(int(limit), MAX_QUERY_HARD)
        sql += " LIMIT ?"
        params.append(max_rows)
        with self._connection() as connection:
            rows = connection.execute(sql, params).fetchall()
        return [_row_to_item(row) for row in rows]

    def known_ids(self) -> Set[str]:
        """Every id already in the store; captured before this run's upserts."""
        with self._connection() as connection:
            rows = connection.execute("SELECT id FROM items").fetchall()
        return {str(row["id"]) for row in rows}

    def unpushed_ids(self, days: int = 7) -> Set[str]:
        """Items grabbed but never delivered (failed run, or hidden by caps)."""
        cutoff = cutoff_iso(min(30, max(1, int(days or 7))))
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT id FROM items WHERE published_at >= ? AND last_pushed_at = ''",
                (cutoff,),
            ).fetchall()
        return {str(row["id"]) for row in rows}

    def mark_pushed(self, ids: Iterable[str], at: str) -> int:
        values = [str(value) for value in ids if value]
        if not values:
            return 0
        with self._connection() as connection:
            before = connection.total_changes
            for start in range(0, len(values), 500):
                chunk = values[start : start + 500]
                placeholders = ",".join("?" for _ in chunk)
                connection.execute(
                    "UPDATE items SET last_pushed_at = ? WHERE id IN (%s)" % placeholders,
                    tuple([at] + chunk),
                )
            return connection.total_changes - before

    def count(self) -> int:
        with self._connection() as connection:
            row = connection.execute("SELECT COUNT(*) AS n FROM items").fetchone()
        return int(row["n"] if row else 0)

    def _detail_text(self, detail: Dict[str, Any]) -> str:
        text = json.dumps(detail, ensure_ascii=False)
        if len(text) <= MAX_DETAIL:
            return text
        sources = []
        for item in (detail.get("sources") or [])[:20]:
            if isinstance(item, dict):
                sources.append(
                    {
                        "source": str(item.get("source") or "")[:40],
                        "ok": bool(item.get("ok")),
                        "mode": str(item.get("mode") or "")[:20],
                        "error": str(item.get("error") or "")[:200],
                        "items": len(item.get("items") or []),
                    }
                )
        summary = {
            "truncated": True,
            "items": detail.get("items", 0),
            "errors": [str(x)[:300] for x in (detail.get("errors") or [])[:20]],
            "sources": sources,
            "images": detail.get("images") if isinstance(detail.get("images"), dict) else {},
            "delivery": detail.get("delivery") if isinstance(detail.get("delivery"), dict) else {},
        }
        text = json.dumps(summary, ensure_ascii=False)
        if len(text) > MAX_DETAIL:
            text = json.dumps({"truncated": True, "items": summary["items"]}, ensure_ascii=False)
        return text

    def record_run(self, started_at: str, kind: str, ok: bool, detail: Dict[str, Any]) -> None:
        text = self._detail_text(detail)
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO runs(started_at, finished_at, kind, ok, detail) VALUES (?, ?, ?, ?, ?)",
                (started_at, now_iso(), kind[:40], 1 if ok else 0, text),
            )
            connection.execute(
                "DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY id DESC LIMIT ?)",
                (MAX_RUNS,),
            )

    def prune_runs(self, keep: int = MAX_RUNS) -> int:
        with self._connection() as connection:
            before = connection.total_changes
            connection.execute(
                "DELETE FROM runs WHERE id NOT IN (SELECT id FROM runs ORDER BY id DESC LIMIT ?)",
                (max(1, int(keep)),),
            )
            return connection.total_changes - before

    def last_run(self) -> Optional[Dict[str, Any]]:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return None
        data = dict(row)
        try:
            data["detail"] = json.loads(data.get("detail") or "{}")
        except ValueError:
            data["detail"] = {}
        return data

    def prune_items(self, retention_days: int) -> int:
        if not retention_days or retention_days <= 0:
            return 0
        cutoff = cutoff_iso(min(3650, int(retention_days)))
        with self._connection() as connection:
            before = connection.total_changes
            connection.execute("DELETE FROM items WHERE published_at < ?", (cutoff,))
            return connection.total_changes - before

    def delete_owner(self, source: str, owner_id: str) -> int:
        """Delete exactly one follow's items, even when another follow shares its name."""
        if not source or not owner_id:
            return 0
        with self._connection() as connection:
            before = connection.total_changes
            connection.execute(
                "DELETE FROM items WHERE source = ? AND owner_id = ?",
                (source[:40], owner_id[:256]),
            )
            return connection.total_changes - before

    def update_owner_zone(self, source: str, owner_id: str, zone: str) -> int:
        if not source or not owner_id or not zone:
            return 0
        with self._connection() as connection:
            before = connection.total_changes
            connection.execute(
                "UPDATE items SET zone = ? WHERE source = ? AND owner_id = ?",
                (zone[:40], source[:40], owner_id[:256]),
            )
            return connection.total_changes - before

    def _legacy_clause(self, source: str, params: List[Any]) -> str:
        """Owner-less rows only: a named row with an owner is never touched."""
        clause = "owner_id = ''"
        if source:
            clause += " AND source = ?"
            params.append(source[:40])
        return clause

    def delete_author(self, author: str, source: str = "") -> int:
        """Legacy cleanup by display name for rows written before owner_id."""
        if not author:
            return 0
        params: List[Any] = [author[:80]]
        clause = self._legacy_clause(source, params)
        with self._connection() as connection:
            before = connection.total_changes
            connection.execute("DELETE FROM items WHERE author = ? AND " + clause, tuple(params))
            return connection.total_changes - before

    def update_author_zone(self, author: str, zone: str, source: str = "") -> int:
        """Legacy zone move by display name; owned rows keep their zone."""
        if not author or not zone:
            return 0
        params: List[Any] = [zone[:40], author[:80]]
        clause = self._legacy_clause(source, params)
        with self._connection() as connection:
            before = connection.total_changes
            connection.execute("UPDATE items SET zone = ? WHERE author = ? AND " + clause, tuple(params))
            return connection.total_changes - before

    def update_zone(self, old: str, new: str) -> int:
        if not old or not new:
            return 0
        with self._connection() as connection:
            before = connection.total_changes
            connection.execute("UPDATE items SET zone = ? WHERE zone = ?", (new[:40], old[:40]))
            return connection.total_changes - before

    def schema_version(self) -> Optional[int]:
        """Current DB schema version, or None when the database does not exist."""
        if not self.path.exists():
            return None
        try:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT value FROM meta WHERE key='schema_version'"
                ).fetchone()
        except sqlite3.Error:
            return None
        if not row:
            return None
        try:
            return int(row["value"])
        except (TypeError, ValueError):
            return None

    def integrity_check(self) -> str:
        with self._connection() as connection:
            row = connection.execute("PRAGMA integrity_check").fetchone()
        return str(row[0] if row else "unknown")

    def snapshot(self) -> Path:
        target = unique_backup_path(backups_dir(self.workspace), "news", ".db")
        with self._connection() as connection:
            connection.execute("PRAGMA wal_checkpoint(FULL)")
        tmp = target.with_suffix(".db.tmp")
        shutil.copy2(str(self.path), str(tmp))
        tmp.replace(target)
        return target

    def restore(self, snapshot: str = "latest") -> Path:
        source = resolve_snapshot(backups_dir(self.workspace), snapshot, "db")
        check = sqlite3.connect(str(source))
        try:
            row = check.execute("PRAGMA integrity_check").fetchone()
            if not row or row[0] != "ok":
                raise StoreError("快照完整性检查失败")
        finally:
            check.close()
        if self.path.exists():
            self.snapshot()
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(self.path) + suffix)
            try:
                if sidecar.exists():
                    sidecar.unlink()
            except OSError:
                pass
        tmp = Path(str(self.path) + ".restore.tmp")
        shutil.copy2(str(source), str(tmp))
        tmp.replace(self.path)
        return source

    def list_snapshots(self) -> List[Path]:
        return list_snapshots(backups_dir(self.workspace), "db")
