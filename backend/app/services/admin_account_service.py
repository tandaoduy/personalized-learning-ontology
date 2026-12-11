"""Quản trị tài khoản (sinh viên, cố vấn, phòng đào tạo) cho vai trò admin."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
from threading import Lock

from werkzeug.security import generate_password_hash

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
CODE_PATTERN = re.compile(r"^[A-Za-z0-9]{3,64}$")  # mã tạo mới: chỉ chữ và số


def clean_person_name(value) -> str | None:
    """Họ tên chỉ gồm chữ (có dấu), số và khoảng trắng; trả về None nếu không hợp lệ."""
    import unicodedata
    name = re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(value or "")).strip())
    if not name or len(name) > 120: return None
    return name if all(ch.isalnum() or ch == " " for ch in name) else None
MIN_PASSWORD_LENGTH, MAX_PASSWORD_LENGTH = 8, 256
MAX_BATCH = 500
DEFAULT_PASSWORD = "123456789"  # mật khẩu mặc định của tài khoản sinh viên mới do admin tạo
STAFF_ROLES = ("advisor", "training_office")
MANAGED_ROLES = ("student",) + STAFF_ROLES
# Bỏ các ký tự dễ nhầm (0/O, 1/l/I) để sinh viên đọc mật khẩu không bị sai.
PASSWORD_ALPHABET = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_lock = Lock()


def random_password(length: int = 10) -> str:
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(length))


class AdminAccountService:
    def __init__(self, accounts_path: str | Path, audit_path: str | Path):
        self.accounts_path = Path(accounts_path)
        self.audit_path = Path(audit_path)

    def _read(self, path: Path, default):
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default

    def _write(self, path: Path, value) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, path)

    def _audit(self, actor: str, action: str, payload: dict) -> None:
        audit = self._read(self.audit_path, [])
        audit.append({"at": datetime.now(timezone.utc).isoformat(), "actor": actor, "action": action, "payload": payload})
        self._write(self.audit_path, audit)

    @staticmethod
    def _key(username) -> str:
        return str(username or "").strip().lower()

    @staticmethod
    def _password(mode: str, fixed: str | None) -> str:
        if mode == "fixed":
            fixed = str(fixed or "")
            if not MIN_PASSWORD_LENGTH <= len(fixed) <= MAX_PASSWORD_LENGTH:
                raise ValueError("INVALID_PASSWORD")
            return fixed
        if mode == "random":
            return random_password()
        raise ValueError("INVALID_PASSWORD_MODE")

    def overview(self, students: list[dict]) -> dict:
        accounts = {self._key(a.get("username")): a for a in self._read(self.accounts_path, {"accounts": []}).get("accounts", [])}
        rows = []
        for student in students:
            account = accounts.get(self._key(student["student_id"]))
            rows.append({**student, "has_account": bool(account and account.get("role") == "student"),
                         "status": account.get("status") if account else None,
                         "created_at": account.get("created_at") if account else None})
        return {"students": rows, "summary": {
            "total": len(rows),
            "with_account": sum(r["has_account"] for r in rows),
            "without_account": sum(not r["has_account"] for r in rows),
            "disabled": sum(r["status"] == "disabled" for r in rows)}}

    def create_student_accounts(self, actor: str, students: list[dict], mode: str, fixed_password: str | None = None) -> dict:
        """Tạo tài khoản (mã đăng nhập = mã sinh viên). Mật khẩu chỉ trả về một lần ở đây."""
        if not students: raise ValueError("STUDENT_IDS_REQUIRED")
        if len(students) > MAX_BATCH: raise ValueError("TOO_MANY_STUDENTS")
        self._password(mode, fixed_password if mode == "fixed" else None)  # fail fast on bad input
        shared_hash = generate_password_hash(fixed_password) if mode == "fixed" else None
        created, skipped = [], []
        with _lock:
            data = self._read(self.accounts_path, {"accounts": []})
            accounts = data.setdefault("accounts", [])
            existing = {self._key(a.get("username")) for a in accounts}
            for student in students:
                username = str(student["student_id"]).strip()
                if not USERNAME_PATTERN.fullmatch(username):
                    skipped.append({"student_id": username, "reason": "INVALID_USERNAME"}); continue
                if self._key(username) in existing:
                    skipped.append({"student_id": username, "reason": "ACCOUNT_EXISTS"}); continue
                password = fixed_password if mode == "fixed" else random_password()
                name = str(student.get("name") or username).strip()
                accounts.append({
                    "username": username, "password_hash": shared_hash or generate_password_hash(password),
                    "role": "student", "display_name": name, "full_name": name, "status": "approved",
                    "created_at": datetime.now().isoformat(timespec="seconds"), "created_by": actor})
                existing.add(self._key(username))
                created.append({"username": username, "name": name, "password": password})
            if created: self._write(self.accounts_path, data)
        if created or skipped:
            self._audit(actor, "student_accounts_created", {"created": [c["username"] for c in created], "skipped": skipped, "mode": mode})
        return {"created": created, "skipped": skipped}

    def _student_account(self, data: dict, username: str) -> dict:
        """Tìm tài khoản được phép quản lý (không bao giờ trả về tài khoản admin)."""
        for account in data.get("accounts", []):
            if self._key(account.get("username")) == self._key(username) and account.get("role") in MANAGED_ROLES:
                return account
        raise ValueError("ACCOUNT_NOT_FOUND")

    def account_info(self, username: str) -> dict:
        """Thông tin chỉ đọc của một tài khoản; không bao giờ trả về mật khẩu/băm."""
        data = self._read(self.accounts_path, {"accounts": []})
        account = self._student_account(data, username)
        return {"username": account.get("username"), "role": account.get("role"),
                "name": account.get("display_name") or account.get("full_name") or account.get("username"),
                "status": account.get("status") or "approved",
                "created_at": account.get("created_at"), "created_by": account.get("created_by"), "unit_id": account.get("unit_id")}

    def list_staff(self, role: str) -> dict:
        if role not in STAFF_ROLES: raise ValueError("INVALID_ROLE")
        accounts = [a for a in self._read(self.accounts_path, {"accounts": []}).get("accounts", []) if a.get("role") == role]
        rows = [{"username": a.get("username"), "name": a.get("display_name") or a.get("full_name") or a.get("username"),
                 "status": a.get("status") or "approved", "created_at": a.get("created_at"), "unit_id": a.get("unit_id")} for a in accounts]
        rows.sort(key=lambda r: str(r["username"]).lower())
        return {"accounts": rows, "summary": {"total": len(rows), "disabled": sum(r["status"] == "disabled" for r in rows)}}

    def create_staff_account(self, actor: str, role: str, username: str, name: str, mode: str, fixed_password: str | None = None,
                             unit_id: str | None = None) -> dict:
        if role not in STAFF_ROLES: raise ValueError("INVALID_ROLE")
        username = str(username or "").strip()
        if not CODE_PATTERN.fullmatch(username): raise ValueError("INVALID_USERNAME")
        name = clean_person_name(name)
        if not name: raise ValueError("INVALID_NAME")
        password = self._password(mode, fixed_password)
        with _lock:
            data = self._read(self.accounts_path, {"accounts": []})
            accounts = data.setdefault("accounts", [])
            if any(self._key(a.get("username")) == self._key(username) for a in accounts):
                raise ValueError("ACCOUNT_EXISTS")
            accounts.append({
                "username": username, "password_hash": generate_password_hash(password), "role": role,
                "display_name": name, "full_name": name, "status": "approved",
                "created_at": datetime.now().isoformat(timespec="seconds"), "created_by": actor,
                **({"unit_id": unit_id} if unit_id else {})})
            self._write(self.accounts_path, data)
        self._audit(actor, "staff_account_created", {"username": username, "role": role, "mode": mode, "unit_id": unit_id})
        return {"username": username, "name": name, "role": role, "password": password}

    def set_status(self, actor: str, student_id: str, status: str) -> dict:
        if status not in {"approved", "disabled"}: raise ValueError("INVALID_STATUS")
        with _lock:
            data = self._read(self.accounts_path, {"accounts": []})
            account = self._student_account(data, student_id)
            account["status"] = status
            self._write(self.accounts_path, data)
        self._audit(actor, "account_" + ("enabled" if status == "approved" else "disabled"), {"username": account["username"], "role": account["role"]})
        return {"username": account["username"], "status": status}
