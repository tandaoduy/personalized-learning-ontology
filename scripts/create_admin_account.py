"""Tạo hoặc đặt lại tài khoản quản trị viên (admin).

Cách dùng (chạy từ thư mục gốc của repo):
    python scripts/create_admin_account.py --username admin            # mật khẩu ngẫu nhiên, in ra một lần
    python scripts/create_admin_account.py --username admin --password "MatKhauManh123"
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from werkzeug.security import generate_password_hash  # noqa: E402

from backend.app.services.admin_account_service import (  # noqa: E402
    MAX_PASSWORD_LENGTH, MIN_PASSWORD_LENGTH, USERNAME_PATTERN, random_password)

ACCOUNTS_PATH = ROOT / "data" / "accounts.json"

for _stream in (sys.stdout, sys.stderr):
    _stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", help="bỏ trống để sinh mật khẩu ngẫu nhiên")
    parser.add_argument("--display-name", default="Quản trị viên")
    args = parser.parse_args()

    if not USERNAME_PATTERN.fullmatch(args.username):
        print("Mã đăng nhập chỉ gồm chữ, số, gạch dưới/ngang (3-64 ký tự).", file=sys.stderr)
        return 1
    password = args.password or random_password(14)
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        print(f"Mật khẩu phải có từ {MIN_PASSWORD_LENGTH} đến {MAX_PASSWORD_LENGTH} ký tự.", file=sys.stderr)
        return 1

    data = json.loads(ACCOUNTS_PATH.read_text(encoding="utf-8"))
    accounts = data.setdefault("accounts", [])
    existing = next((a for a in accounts if str(a.get("username", "")).lower() == args.username.lower()), None)
    if existing and existing.get("role") != "admin":
        print(f"'{args.username}' đang là tài khoản vai trò '{existing.get('role')}', không ghi đè.", file=sys.stderr)
        return 1
    record = existing or {"username": args.username, "created_at": datetime.now().isoformat(timespec="seconds")}
    record.update({"password_hash": generate_password_hash(password), "role": "admin",
                   "display_name": args.display_name, "full_name": args.display_name, "status": "approved"})
    if not existing:
        accounts.append(record)
    ACCOUNTS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{'Đã đặt lại' if existing else 'Đã tạo'} tài khoản admin '{args.username}'.")
    if not args.password:
        print(f"Mật khẩu (chỉ hiện một lần): {password}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
