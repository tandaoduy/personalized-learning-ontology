"""Tạo tài khoản đăng nhập demo cho mọi hồ sơ sinh viên chưa có tài khoản.

Cách dùng (chạy từ thư mục gốc của repo):
    python scripts/create_demo_accounts.py                     # mật khẩu mặc định
    python scripts/create_demo_accounts.py --password MatKhau1
    python scripts/create_demo_accounts.py --dry-run           # chỉ xem trước

- Tài khoản đã có (so khớp mã không phân biệt hoa thường) được giữ nguyên.
- Trước khi ghi, file accounts.json cũ được sao lưu thành accounts.json.bak-<thời gian>.
- Chỉ dùng cho môi trường demo/phát triển.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

from werkzeug.security import generate_password_hash

ROOT = Path(__file__).resolve().parents[1]
STUDENTS_PATH = ROOT / "data" / "DanhSachSinhVien.json"
ACCOUNTS_PATH = ROOT / "data" / "accounts.json"
DEFAULT_PASSWORD = "Demo@12345"
MIN_PASSWORD_LENGTH = 8  # khớp với auth_routes.MIN_PASSWORD_LENGTH


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--password", default=DEFAULT_PASSWORD, help=f"mật khẩu chung (mặc định {DEFAULT_PASSWORD})")
    parser.add_argument("--dry-run", action="store_true", help="chỉ in số tài khoản sẽ tạo, không ghi file")
    args = parser.parse_args()

    if len(args.password) < MIN_PASSWORD_LENGTH:
        print(f"Mật khẩu phải có ít nhất {MIN_PASSWORD_LENGTH} ký tự.", file=sys.stderr)
        return 1

    students = json.loads(STUDENTS_PATH.read_text(encoding="utf-8"))
    data = json.loads(ACCOUNTS_PATH.read_text(encoding="utf-8")) if ACCOUNTS_PATH.exists() else {"accounts": []}
    accounts = data.setdefault("accounts", [])
    existing = {str(a.get("username") or "").strip().lower() for a in accounts}

    # Băm một lần rồi dùng chung: scrypt chậm, băm 364 lần mất vài chục giây.
    password_hash = generate_password_hash(args.password)
    now = datetime.now().isoformat(timespec="seconds")

    created = []
    for student in students:
        student_id = str(student.get("student_id") or "").strip()
        if not student_id or student_id.lower() in existing:
            continue
        name = str(student.get("name") or student_id).strip()
        accounts.append({
            "username": student_id,
            "password_hash": password_hash,
            "role": "student",
            "display_name": name,
            "full_name": name,
            "status": "approved",
            "created_at": now,
            "demo": True,
        })
        existing.add(student_id.lower())
        created.append(student_id)

    skipped = len(students) - len(created)
    print(f"Hồ sơ sinh viên: {len(students)} | tạo mới: {len(created)} | đã có tài khoản: {skipped}")
    if args.dry_run or not created:
        print("Không ghi file." if args.dry_run else "Không có tài khoản mới cần tạo.")
        return 0

    if ACCOUNTS_PATH.exists():
        backup = ACCOUNTS_PATH.with_name(f"accounts.json.bak-{datetime.now():%Y%m%d-%H%M%S}")
        shutil.copy2(ACCOUNTS_PATH, backup)
        print(f"Đã sao lưu: {backup.relative_to(ROOT)}")

    tmp = ACCOUNTS_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(ACCOUNTS_PATH)
    print(f"Đã ghi {ACCOUNTS_PATH.relative_to(ROOT)}. Đăng nhập bằng mã sinh viên (vd {created[0]}) + mật khẩu chung.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
