"""Nhận diện từ ngữ khiếm nhã trong câu hỏi để nhắc nhở nhẹ nhàng. Không chặn, không phạt, không gắn cờ sinh viên.

So trên chữ CÓ DẤU người dùng gõ (không bỏ dấu): bỏ dấu thì "lớn", "các", "đi", "buổi", "ngoại ngữ" sẽ bị nhận nhầm.
Vì vậy danh sách cố ý không có những cách viết dễ trùng nghĩa khác ("vl" = vật lý, "cc" = chứng chỉ, "ngu" viết không dấu).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .understanding import normalize

# Cụm từ (chữ thường, đúng dấu). Khoảng trắng giữa các từ và chữ kéo dài ("đụuu  mẹ", "đụmẹ") đều được nhận.
RUDE_PHRASES = (
    "đụ con mẹ", "đụ mẹ", "đụ má", "đù mẹ", "đù má", "đậu má", "đụ", "địt con mẹ", "địt mẹ", "địt", "đờ mờ", "đéo", "đếch",
    "vãi lồn", "vãi cặc", "lồn", "cặc", "buồi", "đĩ", "mẹ kiếp", "con mẹ mày", "mẹ mày", "bố mày", "chết mẹ",
    "đồ chó", "óc chó", "chó má", "chó chết", "đồ ngu", "thằng ngu", "con ngu", "mày ngu", "bot ngu", "ngu vãi", "ngu như chó", "ngu như bò",
    "mất dạy", "khốn nạn", "cút đi", "cút mẹ",
    "đm", "đmm", "đkm", "đcm", "đcmm", "dkm", "dcm", "dcmm", "vcl", "vkl", "clgt", "cmnr", "loz",      # viết tắt
    "du me", "dit me", "dit con me", "deo me", "vai lon", "oc cho",                                    # gõ không dấu
    "fuck you", "fuck", "fucking", "shit", "bitch", "wtf",
)


def _pattern(phrase: str) -> str:
    return r"\s*".join("".join(re.escape(ch) + "+" for ch in word) for word in phrase.split())


_RUDE = re.compile(r"(?<!\w)(?:" + "|".join(_pattern(p) for p in sorted(RUDE_PHRASES, key=len, reverse=True)) + r")(?!\w)",
                   re.IGNORECASE)
# Còn lại toàn những từ này thì câu không có câu hỏi nào để trả lời.
_FILLER = frozenset("a ah ak ay ban bot may tao tui toi em minh oi qua vay the nay kia do con cai thang do roi luon that di ha "
                    "hả u uh nua nhi sao mai m t ma lam vai cha me ma day ne ba noi gi vua thoi chan".split())

# Các mẫu được dùng luân phiên (xem `pick`) để không lặp lại một câu.
REMINDERS_ONLY = (          # câu chỉ có từ khiếm nhã, hoặc không có gì để trả lời
    "Mình xin lỗi vì chưa đưa ra được câu trả lời đúng ý bạn. Bạn giúp mình dùng từ ngữ lịch sự hơn nhé.",
    "Có vẻ mình làm bạn chưa hài lòng, mình xin lỗi nhé. Mình cùng trò chuyện nhẹ nhàng hơn để mình hỗ trợ bạn tốt hơn nha.",
    "Mình hiểu có thể bạn đang bực, xin lỗi bạn nếu mình trả lời chưa tốt. Bạn nói nhẹ nhàng với mình một chút nhé.",
    "Xin lỗi bạn vì mình chưa giúp được như bạn mong muốn. Mong bạn dùng lời lẽ lịch sự hơn, mình vẫn sẵn sàng hỗ trợ bạn.",
    "Mình rất tiếc nếu câu trả lời chưa làm bạn hài lòng. Mình giữ lời lẽ lịch sự với nhau nhé, mình sẽ cố gắng hỗ trợ bạn.",
    "Ôi, mình xin lỗi vì làm bạn khó chịu. Bạn bình tĩnh một chút rồi mình cùng xem lại nhé.",
    "Mình xin lỗi, chắc mình chưa hiểu đúng ý bạn rồi. Bạn nhắn lại bằng lời lẽ nhẹ nhàng hơn giúp mình nha.",
    "Xin lỗi bạn, mình vẫn đang học hỏi nên có lúc trả lời chưa tốt. Bạn góp ý lịch sự giúp mình nhé.",
    "Mình xin lỗi vì trải nghiệm chưa như ý. Một lời nói nhẹ nhàng sẽ giúp cuộc trò chuyện của mình dễ chịu hơn đó.",
    "Mình rất tiếc vì để bạn phải bực mình. Bạn dùng từ ngữ lịch sự hơn nhé, mình luôn sẵn lòng hỗ trợ.",
    "Chuyện học hành đôi khi căng thẳng thật, mình xin lỗi nếu làm bạn mệt thêm. Mình nói chuyện nhẹ nhàng với nhau nha.",
    "Mình nhận lỗi nếu câu trả lời chưa ổn, xin lỗi bạn nhiều. Bạn giúp mình giữ cuộc trò chuyện lịch sự nhé.",
    "Xin lỗi bạn, Sao Mai chưa làm tốt rồi. Bạn cho mình thêm cơ hội và dùng lời lẽ dễ nghe hơn nha.",
    "Mình xin lỗi nếu câu trả lời làm bạn thất vọng. Bạn hít thở sâu một chút, rồi mình cùng thử lại nhé.",
    "Mình rất tiếc khi chưa đáp ứng được mong đợi của bạn. Mong bạn trao đổi với mình bằng lời lẽ tôn trọng hơn.",
    "Xin lỗi vì mình chưa giúp bạn gỡ được vướng mắc. Bạn nói lịch sự hơn một chút, mình sẽ cố gắng hết sức.",
    "Mình nghe thấy bạn đang không vui, mình xin lỗi nhé. Mình cùng bắt đầu lại thật nhẹ nhàng nha.",
    "Mình xin lỗi nếu có điều gì làm bạn phật ý. Môi trường học tập sẽ vui hơn khi mình dùng lời hay với nhau đó.",
    "Xin lỗi bạn, mình sẽ cố gắng trả lời tốt hơn. Đổi lại, bạn dùng từ ngữ lịch sự hơn với mình nhé.",
    "Mình rất tiếc vì chưa làm bạn hài lòng. Những từ vừa rồi hơi nặng lời, bạn nhẹ nhàng hơn giúp mình nha.",
)
REMINDERS = (               # đặt trước câu trả lời khi trong câu vẫn có câu hỏi
    "Bạn giúp mình dùng từ ngữ lịch sự hơn nhé.",
    "Mình trò chuyện nhẹ nhàng hơn một chút nha. Câu trả lời của bạn đây:",
    "Xin lỗi nếu mình làm bạn chưa hài lòng, bạn dùng lời lẽ lịch sự hơn giúp mình nhé.",
)


def pick(templates: tuple[str, ...], turn: int) -> str:
    """Mẫu câu của lần nhắc thứ `turn` trong phiên: lần lượt từng mẫu nên hai lần liền nhau không bao giờ trùng."""
    return templates[turn % len(templates)]


@dataclass(frozen=True)
class PolitenessCheck:
    rude: bool
    clean: str               # câu hỏi đã bỏ từ khiếm nhã (dùng để hiểu câu hỏi, ghi nhật ký, gửi LLM)
    has_question: bool       # bỏ từ khiếm nhã đi vẫn còn nội dung để trả lời


def check(question: str) -> PolitenessCheck:
    text = unicodedata.normalize("NFC", question)
    clean, count = _RUDE.subn(" ", text)
    if not count:
        return PolitenessCheck(False, question, True)
    clean = re.sub(r"\s+", " ", clean).strip(" ,.;:!-")
    return PolitenessCheck(True, clean, not set(re.findall(r"\w+", normalize(clean))) <= _FILLER)
