"""Lý do "vì sao học phần chưa được đề xuất" bằng lời dễ hiểu cho sinh viên.

Chỉ diễn đạt lại quyết định mà bộ xét điều kiện (eligibility) đã đưa ra: luật (`rule`) và dữ kiện của luật đó
(`detail`: các môn tiên quyết còn thiếu, học kỳ mở lớp, nhóm tự chọn, ...). Hàm ở đây không tự xét điều kiện.

Dùng chung cho trang Kế hoạch học tập (`ExcludedCourse.reasons`, `EligibilityDecision.reason_text`) và chatbot
(`qa.answer`), để hai nơi nói cùng một lý do bằng cùng một câu.

`who`: cách gọi sinh viên trong câu ("bạn", "em", "sinh viên"); None = câu không chủ ngữ, dùng cho bảng, nơi cả sinh
viên lẫn cố vấn cùng đọc. `course`/`credits`: cách viết một học phần / một số tín chỉ (chatbot truyền hàm gắn bằng
chứng vào từng mã học phần và số tín chỉ).
"""
from __future__ import annotations

from typing import Any, Callable, Iterable, Mapping

CourseFmt = Callable[[str], str]
CreditFmt = Callable[[float], str]

# Nhãn ngắn của từng luật, dùng cho các nút lọc trên trang Kế hoạch học tập.
RULE_LABELS = {
    "prerequisite": "Chưa đạt môn tiên quyết",
    "corequisite": "Phải học cùng môn khác",
    "open_semester": "Học kỳ tới không mở lớp",
    "recommended_semester": "Chưa đến học kỳ của môn",
    "specialization": "Học phần chuyên ngành khác",
    "elective_quota": "Nhóm tự chọn đã đủ",
    "already_passed": "Đã học đạt",
    "english_level_waived": "Được miễn bậc tiếng Anh",
    "national_defense": "Giáo dục quốc phòng (đăng ký riêng)",
    "not_in_program": "Không thuộc chương trình đào tạo",
    "not_in_curriculum": "Không thuộc chương trình đào tạo",
    "major": "Không thuộc ngành học",
    "archived_course": "Ngừng mở đăng ký",
    "forced_semester": "Chỉ học ở học kỳ quy định",
    "graduation_debt": "Còn nợ môn, chưa xét học phần tốt nghiệp",
    "course_credit_limit": "Số tín chỉ quá lớn",
    "max_credits": "Vượt số tín chỉ của kế hoạch",
    "noise_course": "Ngoài phạm vi gợi ý",
}

ODD_SEMESTERS, EVEN_SEMESTERS = "học kỳ lẻ (1, 3, 5, 7)", "học kỳ chẵn (2, 4, 6, 8)"


def _num(value: float) -> str:
    return f"{float(value):g}"


def default_course_fmt(names: Mapping[str, Any]) -> CourseFmt:
    """"Tên học phần (MÃ)" theo bảng tên `names` (mã -> tên, hoặc mã -> dict có khóa "name")."""
    def fmt(code: str) -> str:
        info = names.get(code)
        name = info.get("name") if isinstance(info, Mapping) else info
        return f"{name} ({code})" if name and name != code else code
    return fmt


def _list(codes: Iterable[str], course: CourseFmt) -> str:
    items = [course(c) for c in codes]
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " và " + items[-1]


def blocking_courses(rule: str, detail: Mapping[str, Any] | None) -> tuple[str, ...]:
    """Các học phần mà lý do nhắc tới (môn tiên quyết còn thiếu, môn song hành, môn còn nợ)."""
    d = detail or {}
    keys = {"prerequisite": ("failed", "missing"), "corequisite": ("corequisites",), "graduation_debt": ("debts",),
            "elective_quota": ("prerequisites",)}.get(rule, ())
    return tuple(dict.fromkeys(c for k in keys for c in d.get(k) or ()))


def exclusion_clause(rule: str, detail: Mapping[str, Any] | None = None, *, who: str | None = None,
                     course: CourseFmt = str, credits: CreditFmt = lambda v: f"{_num(v)} tín chỉ") -> str:
    """Mệnh đề lý do, viết thường, không dấu chấm: đặt được sau "vì" hoặc đứng riêng (xem `exclusion_sentence`)."""
    d = detail or {}
    s = f"{who} " if who else ""
    of_who = f" của {who}" if who else ""
    if rule == "prerequisite":
        parts = []
        failed, missing = list(d.get("failed") or ()), list(d.get("missing") or ())
        if failed:
            many = "các học phần tiên quyết" if len(failed) > 1 else "học phần tiên quyết"
            parts.append(f"{s}chưa đạt {many} {_list(failed, course)}, cần học lại cho đạt trước")
        if missing:
            many = "các học phần tiên quyết" if len(missing) > 1 else "học phần tiên quyết"
            parts.append(f"{'' if failed else s}chưa học {many} {_list(missing, course)}, cần học và đạt trước")
        return "; ".join(parts) or f"{s}chưa đạt đủ học phần tiên quyết"
    if rule == "corequisite":
        coreqs = list(d.get("corequisites") or ())
        if coreqs:
            return f"học phần này phải học cùng {_list(coreqs, course)} nhưng môn đó chưa đủ điều kiện ở học kỳ tới"
        return "học phần này phải học cùng một môn khác nhưng môn đó chưa đủ điều kiện ở học kỳ tới"
    if rule == "open_semester":
        kind = {1: ODD_SEMESTERS, 2: EVEN_SEMESTERS}.get(d.get("open_semester_type"))
        nxt = d.get("next_semester")
        when = f"học kỳ {nxt} sắp tới" if nxt else "học kỳ tới"
        if kind:
            return f"học phần chỉ mở lớp ở {kind}, {when} không mở lớp"
        return f"{when} không mở lớp học phần này"
    if rule == "recommended_semester":
        rec, nxt = d.get("recommended_semester"), d.get("next_semester")
        if rec and nxt:
            return (f"chương trình xếp học phần này ở học kỳ {rec}, chưa đến lúc học (học kỳ tới là học kỳ {nxt}); "
                    f"nếu muốn học sớm, {s}có thể chọn mục tiêu học vượt")
        return f"chưa đến học kỳ của học phần này; nếu muốn học sớm, {s}có thể chọn mục tiêu học vượt"
    if rule == "specialization":
        spec = d.get("specialization")
        if spec:
            return f"học phần thuộc chuyên ngành khác, không thuộc chuyên ngành {spec} {s}đã chọn"
        return f"đây là học phần chuyên ngành, {s}cần chọn chuyên ngành trước"
    if rule == "elective_quota":
        group, required, unit = d.get("group"), d.get("required"), d.get("unit")
        if group and required is not None:
            amount = credits(required) if unit == "tín chỉ" else f"{_num(required)} {unit or 'học phần'}"
            return f"{s}đã học đủ nhóm tự chọn \u201c{group}\u201d ({amount}), không cần học thêm môn trong nhóm này"
        if d.get("prerequisites"):
            return (f"môn tiên quyết {_list(d['prerequisites'], course)} thuộc nhóm tự chọn mà {who or 'sinh viên'} "
                    "đã học đủ, nên không cần học tiếp môn này")
        return f"{s}đã học đủ nhóm tự chọn của học phần này"
    if rule == "already_passed":
        return f"{s}đã học đạt học phần này"
    if rule == "english_level_waived":
        return f"{s}đã học bậc tiếng Anh cao hơn nên được miễn bậc này"
    if rule == "national_defense":
        return ("đây là học phần Giáo dục quốc phòng và an ninh, đăng ký riêng tại Trung tâm Giáo dục quốc phòng và an ninh")
    if rule in ("not_in_program", "not_in_curriculum", "major"):
        return f"học phần không thuộc chương trình đào tạo{of_who}"
    if rule == "archived_course":
        return "học phần đã ngừng mở đăng ký"
    if rule == "forced_semester":
        only = d.get("only_semester")
        if d.get("internship"):
            return f"thực tập ngành chỉ đăng ký ở học kỳ {only or 7}"
        return f"học phần này chỉ đăng ký ở học kỳ {only}" if only else "học phần này chỉ đăng ký ở học kỳ quy định"
    if rule == "graduation_debt":
        debts = list(d.get("debts") or ())
        owed = f"còn nợ {_list(debts, course)}" if debts else "còn nợ học phần"
        return f"{s}{owed}, cần học lại cho đạt trước khi đăng ký học phần tốt nghiệp"
    if rule == "course_credit_limit":
        return (f"học phần có {credits(d.get('credits') or 0)}, nhiều hơn mức tối đa "
                f"{credits(d.get('max_credits') or 0)} được đăng ký trong một học kỳ")
    if rule == "max_credits":
        limit = d.get("max_credits")
        return (f"thêm học phần này sẽ vượt {credits(limit)} của kế hoạch học kỳ tới" if limit
                else "thêm học phần này sẽ vượt số tín chỉ của kế hoạch học kỳ tới")
    if rule == "noise_course":
        return "học phần nằm ngoài phạm vi gợi ý của chương trình"
    return "học phần chưa đủ điều kiện đăng ký ở học kỳ tới"


def exclusion_sentence(rule: str, detail: Mapping[str, Any] | None = None, **kw) -> str:
    """Câu lý do hoàn chỉnh (viết hoa đầu câu, có dấu chấm), vd. "Chưa đạt học phần tiên quyết Toán rời rạc (MAT201), …"."""
    text = exclusion_clause(rule, detail, **kw)
    return text[:1].upper() + text[1:] + "."
