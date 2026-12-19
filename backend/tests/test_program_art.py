from pathlib import Path

import pytest

from backend.app.services.program_art import CODE_PREFIXES, KEYWORDS, program_art

ROOT = Path(__file__).resolve().parents[1] / "app"


@pytest.mark.parametrize("major, art", [
    ("Công Nghệ Thông Tin", "p-it"), ("Hệ thống thông tin quản lý", "p-mis"), ("Hệ thống thông tin", "p-it"), ("Khoa học máy tính", "p-ai"),
    ("Kỹ thuật ô tô", "p-auto"), ("Kỹ thuật tàu thủy", "p-ship"), ("Kỹ thuật cơ điện tử", "p-mech"),
    ("Kỹ thuật điện", "p-electric"), ("Kỹ thuật xây dựng", "p-civil"), ("Công nghệ chế biến thủy sản", "p-food"),
    ("Nuôi trồng thủy sản", "p-fish"), ("Công nghệ sinh học", "p-bio"), ("Quản trị khách sạn", "p-tourism"),
    ("Thương mại điện tử", "p-business"), ("Kinh tế thủy sản", "p-business"), ("Ngôn ngữ Anh", "p-language"),
    ("Luật kinh tế", "p-law"), ("Triết học", "p-general"),
])
def test_art_follows_the_major(major, art):
    assert program_art({"major_name": major}) == art


def test_art_falls_back_to_major_code_then_program_name():
    assert program_art({"major_name": "Ngành lạ", "major_code": "7810103", "name": "Công nghệ thông tin"}) == "p-tourism"
    assert program_art({"major_name": "", "major_code": "", "name": "Kỹ thuật phần mềm"}) == "p-it"
    assert program_art({}) == "p-general"


def test_every_art_has_a_drawing_and_a_style():
    scenes = (ROOT / "templates/_hero_scenes.html").read_text(encoding="utf-8")
    css = (ROOT / "static/css/page-head.css").read_text(encoding="utf-8")
    for art in {a for a, _ in KEYWORDS} | set(CODE_PREFIXES.values()) | {"p-general"}:
        assert f'"{art}": (' in scenes and f".page-hero--{art} " in css, art
