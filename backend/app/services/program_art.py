"""Chọn hình minh họa banner CTĐT theo nhóm ngành. Chỉ phục vụ giao diện, không phải luật học vụ.

Tên trả về là khóa trong templates/_hero_scenes.html và lớp `page-hero--<tên>` trong css/page-head.css.
"""
import re
import unicodedata

# Xét từ trên xuống, nhóm đặc thù đứng trước: "Luật kinh tế" là luật, "Thương mại điện tử" là kinh doanh,
# "Quản trị khách sạn" là du lịch, "Công nghệ chế biến thủy sản" là thực phẩm.
KEYWORDS = (
    ("p-law", ("luat",)),
    ("p-tourism", ("du lich", "khach san", "nha hang", "lu hanh")),
    ("p-mis", ("he thong thong tin quan ly",)),
    ("p-ai", ("khoa hoc may tinh", "tri tue nhan tao", "khoa hoc du lieu")),
    ("p-it", ("cong nghe thong tin", "he thong thong tin", "phan mem", "may tinh", "an toan thong tin")),
    ("p-business", ("kinh te", "kinh doanh", "ke toan", "kiem toan", "tai chinh", "ngan hang", "marketing", "thuong mai", "logistics")),
    ("p-language", ("ngon ngu", "tieng anh", "tieng trung", "tieng phap", "tieng nhat", "tieng han")),
    ("p-auto", ("o to",)),
    ("p-ship", ("tau thuy", "hang hai", "dong tau")),
    ("p-food", ("thuc pham", "che bien", "dinh duong")),
    ("p-fish", ("thuy san", "nuoi trong")),
    ("p-civil", ("xay dung", "kien truc", "cau duong")),
    ("p-mech", ("co khi", "co dien tu", "che tao", "nhiet", "co dien")),
    ("p-electric", ("ky thuat dien", "dien tu", "tu dong hoa", "vien thong")),
    ("p-bio", ("sinh hoc", "hoa hoc", "moi truong")),
)
# Đầu mã ngành đại học (danh mục cấp IV của Bộ GD&ĐT); mã dài được ưu tiên.
CODE_PREFIXES = {
    "7340405": "p-mis", "7480101": "p-ai", "748": "p-it", "738": "p-law", "781": "p-tourism", "731": "p-business", "734": "p-business",
    "722": "p-language", "7510205": "p-auto", "7520130": "p-auto", "7520122": "p-ship", "784": "p-ship",
    "754": "p-food", "76203": "p-fish", "758": "p-civil", "75102": "p-mech", "75201": "p-mech",
    "75103": "p-electric", "75202": "p-electric", "75104": "p-bio", "75203": "p-bio", "742": "p-bio", "744": "p-bio",
}


def _fold(text) -> str:
    plain = unicodedata.normalize("NFD", str(text or "").lower().replace("đ", "d"))
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in plain if not unicodedata.combining(c))))


def program_art(program: dict) -> str:
    """Ưu tiên tên ngành, rồi mã ngành, rồi tên CTĐT (CTĐT cũ chưa khai báo ngành)."""
    def by_name(text):
        folded = f" {_fold(text)} "
        return next((art for art, words in KEYWORDS if any(f" {w} " in folded for w in words)), None)

    code = str(program.get("major_code") or "")
    prefix = next((p for p in sorted(CODE_PREFIXES, key=len, reverse=True) if code.startswith(p)), None)
    return by_name(program.get("major_name")) or CODE_PREFIXES.get(prefix) or by_name(program.get("name")) or "p-general"
