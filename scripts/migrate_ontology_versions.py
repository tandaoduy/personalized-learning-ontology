"""Chép các bản sao lưu ontology dạng .rdf cũ vào file SQLite và kiểm tra từng bản khớp nguyên văn.

    python scripts/migrate_ontology_versions.py

Chạy lại an toàn. Không xóa file .rdf nào.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for stream in (sys.stdout, sys.stderr):
    try: stream.reconfigure(encoding="utf-8")
    except Exception: pass

from backend.app.config import Config
from backend.app.services.training_office_service import TrainingOfficeService


def main() -> int:
    service = TrainingOfficeService(Config.ONTOLOGY_PATH, os.path.join(Config.BASE_DIR, "data"), Config.AGENT_RUN_STORE)
    store, failed, total = service.versions, [], 0
    files = [p for p in sorted(Path(service.legacy_version_dir).glob("*.rdf")) if service.VERSION_PATTERN.fullmatch(p.stem)]
    for path in files:
        data = path.read_bytes(); total += len(data)
        store.put(path.stem, data, prune=False)
        try: same = store.get(path.stem) == data
        except ValueError: same = False
        if not same: failed.append(path.name)
    size = store.path.stat().st_size if store.path.exists() else 0
    print(f"Đã chép và kiểm tra {len(files)} bản: {len(files) - len(failed)} khớp, {len(failed)} lỗi. "
          f"{total / 1e6:.0f} MB -> {size / 1e6:.0f} MB ({store.path}). Các file .rdf cũ vẫn giữ nguyên.")
    for name in failed: print("LỖI:", name)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
