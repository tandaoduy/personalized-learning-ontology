"""Kiểm tra cấu hình Gemini cho chatbot (đọc từ .env). Không bao giờ in khóa API.

    python scripts/check_gemini.py            # kiểm tra cấu hình + hỏi thử 1 câu mẫu (không có dữ liệu sinh viên)
    python scripts/check_gemini.py --models   # liệt kê model Gemini mà khóa này dùng được
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.config import Config  # noqa: E402  (nạp .env)

SAMPLE = "Nếu em trượt môn cấu trúc dữ liệu thì kỳ sau bị ảnh hưởng những môn nào?"


def main() -> int:
    key, model, provider = Config.GEMINI_API_KEY, Config.GEMINI_MODEL, (Config.QA_LLM_PROVIDER or "").lower()
    print(f"QA_LLM_PROVIDER = {provider or '(trống)'}")
    print(f"GEMINI_API_KEY  = {'đã đặt (' + str(len(key)) + ' ký tự)' if key else 'CHƯA ĐẶT'}")
    print(f"GEMINI_MODEL    = {model or 'CHƯA ĐẶT'}")
    if not key:
        print("\n-> Mở file .env và điền GEMINI_API_KEY=...")
        return 1

    from google import genai
    client = genai.Client(api_key=key)
    if "--models" in sys.argv or not model:
        names = sorted(m.name.removeprefix("models/") for m in client.models.list()
                       if "gemini" in m.name and "generateContent" in (m.supported_actions or ()))
        print("\nModel dùng được với khóa này:")
        for name in names:
            print("  -", name)
        if not model:
            print("\n-> Chọn một model ở trên (nên dùng bản 'flash' cho nhanh, rẻ) rồi điền GEMINI_MODEL=... vào .env")
            return 1
        return 0

    if provider != "gemini":
        print("\n-> Đặt QA_LLM_PROVIDER=gemini trong .env để chatbot dùng Gemini.")
    from backend.app.qa.llm_gemini import build_llm_call
    from types import SimpleNamespace
    call = build_llm_call(SimpleNamespace(QA_LLM_PROVIDER="gemini", GEMINI_API_KEY=key, GEMINI_MODEL=model,
                                          QA_LLM_TIMEOUT_S=Config.QA_LLM_TIMEOUT_S))
    print(f"\nHỏi thử: {SAMPLE}")
    try:
        out = call(SAMPLE)
    except Exception as exc:  # lỗi khóa sai, model sai tên, hết quota, mạng ...
        print(f"LỖI: {type(exc).__name__}: {str(exc)[:300]}")
        return 1
    print("Gemini hiểu câu hỏi thành:", out)
    print("\nOK: chatbot sẽ dùng Gemini khi bộ luật không chắc chắn.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
