"""Kho sao lưu ontology: mọi phiên bản nằm trong một file SQLite, nén zlib.

Mỗi phiên bản là bản đầy đủ (không phải diff) nên khôi phục được độc lập; các bản giống hệt nhau
dùng chung một nội dung. Tên phiên bản: <thời điểm UTC>_<sha256 của nội dung>.
"""
from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import sqlite3
import zlib

DEFAULT_MAX_VERSIONS = 500

SCHEMA = """
CREATE TABLE IF NOT EXISTS contents (sha256 TEXT PRIMARY KEY, size INTEGER NOT NULL, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS versions (version_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL REFERENCES contents(sha256));
CREATE INDEX IF NOT EXISTS versions_sha256 ON versions(sha256);
"""


class OntologyVersionStore:
    def __init__(self, path: str | Path, max_versions: int = DEFAULT_MAX_VERSIONS):
        """max_versions: số bản gần nhất được giữ; 0 là giữ tất cả."""
        self.path = Path(path)
        self.max_versions = max(0, int(max_versions))

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=30)
        try:
            connection.executescript(SCHEMA)
            with connection:  # commit khi xong, rollback khi lỗi
                yield connection
        finally:
            connection.close()

    def put(self, version_id: str, data: bytes, prune: bool = True) -> None:
        digest = sha256(data).hexdigest()
        with self._connect() as db:
            if db.execute("SELECT 1 FROM contents WHERE sha256 = ?", (digest,)).fetchone() is None:
                db.execute("INSERT OR IGNORE INTO contents VALUES (?, ?, ?)", (digest, len(data), zlib.compress(data, 6)))
            db.execute("INSERT OR IGNORE INTO versions VALUES (?, ?)", (version_id, digest))
            if prune and self.max_versions:
                # Tên bắt đầu bằng thời điểm UTC nên thứ tự tên cũng là thứ tự thời gian.
                db.execute("DELETE FROM versions WHERE version_id NOT IN "
                           "(SELECT version_id FROM versions ORDER BY version_id DESC LIMIT ?)", (self.max_versions,))
                db.execute("DELETE FROM contents WHERE sha256 NOT IN (SELECT sha256 FROM versions)")

    def get(self, version_id: str) -> bytes | None:
        """Nội dung nguyên văn; None nếu không có. Nội dung không khớp sha256 thì báo VERSION_CORRUPTED."""
        if not self.path.exists():
            return None
        with self._connect() as db:
            row = db.execute("SELECT c.sha256, c.data FROM versions v JOIN contents c USING (sha256) "
                             "WHERE v.version_id = ?", (version_id,)).fetchone()
        if row is None:
            return None
        try:
            data = zlib.decompress(row[1])
        except zlib.error:
            raise ValueError("VERSION_CORRUPTED")
        if sha256(data).hexdigest() != row[0]:
            raise ValueError("VERSION_CORRUPTED")
        return data

    def sizes(self) -> dict[str, int]:
        """Mã phiên bản -> kích thước ontology (chưa nén)."""
        if not self.path.exists():
            return {}
        with self._connect() as db:
            return dict(db.execute("SELECT v.version_id, c.size FROM versions v JOIN contents c USING (sha256)"))
