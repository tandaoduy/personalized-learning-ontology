"""Thêm danh mục đơn vị quản lý học phần (trường/khoa/bộ môn/trung tâm) vào ontology. Chạy lại an toàn (idempotent).

    python scripts/seed_units.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for stream in (sys.stdout, sys.stderr):
    try: stream.reconfigure(encoding="utf-8")
    except Exception: pass

from backend.app.config import Config
from backend.app.services.training_office_service import TrainingOfficeService, UNITS


def main() -> None:
    service = TrainingOfficeService(Config.ONTOLOGY_PATH, os.path.join(Config.BASE_DIR, "data"), Config.AGENT_RUN_STORE,
                                    Config.ONTOLOGY_MAX_VERSIONS)
    added = service.ensure_units("seed_units")
    options = service.unit_options()
    print(f"Đã thêm {added} mục mới. Ontology hiện có {len(options['top'])} đơn vị cấp trên, "
          f"{sum(len(v) for v in options['children'].values())} đơn vị trực thuộc (chuẩn: {len(UNITS)} đơn vị).")


if __name__ == "__main__":
    main()
