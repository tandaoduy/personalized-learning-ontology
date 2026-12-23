"""
Configuration for Flask Application
"""

import os
import sys
from datetime import timedelta
from pathlib import Path

# Đọc .env ở thư mục gốc dự án (khóa Gemini, SECRET_KEY, ...). Biến môi trường đã đặt sẵn luôn được ưu tiên.
# Khi chạy pytest thì không đọc, để bộ test luôn chạy offline và cho kết quả như nhau trên mọi máy.
if "pytest" not in sys.modules:
    try:
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)
    except ImportError:
        pass


APP_ENV = os.environ.get("APP_ENV", "development").strip().lower()

class Config:
    """Base Configuration"""
    
    # Cấu hình Flask
    DEBUG = APP_ENV == "development"
    TESTING = False
    SECRET_KEY = os.environ.get("SECRET_KEY") or (
        "dev-secret-key-change-in-production" if DEBUG else None
    )
    PERMANENT_SESSION_LIFETIME = timedelta(minutes=60)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = not DEBUG
    MAX_CONTENT_LENGTH = 1 * 1024 * 1024
    
    # Đường dẫn - Tạo động theo vị trí file hiện tại
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    
    ONTOLOGY_PATH = os.path.join(BASE_DIR, 'knowledge', 'ontology', 'ontology_v23.rdf')
    STUDENT_DATA_JSON = os.path.join(BASE_DIR, 'data', 'DanhSachSinhVien.json')
    STUDENT_DATA_CSV = os.path.join(BASE_DIR, 'data', 'DanhSachSinhVien.csv')
    AGENT_RUN_STORE = os.path.join(BASE_DIR, 'artifacts', 'agent_runs')
    # Số bản sao lưu ontology gần nhất được giữ lại (0 = giữ tất cả)
    ONTOLOGY_MAX_VERSIONS = int(os.environ.get('ONTOLOGY_MAX_VERSIONS', '500'))
    
    # LLM cho chatbot hỏi đáp: chỉ dùng để hiểu câu hỏi (backend/app/qa/llm_gemini.py).
    # QA_LLM_PROVIDER rỗng/"none" = chỉ dùng bộ luật. Khóa API chỉ đặt trong biến môi trường, không commit.
    QA_LLM_PROVIDER = os.environ.get("QA_LLM_PROVIDER", "none")
    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
    GEMINI_MODEL = os.environ.get("GEMINI_MODEL")
    QA_LLM_TIMEOUT_S = float(os.environ.get("QA_LLM_TIMEOUT_S", "15"))

    # Tham số bộ máy gợi ý
    BEAM_WIDTH = 8
    REGISTER_MAX_CREDITS = 27
    REGISTER_MIN_CREDITS = 10
    
    # Trọng số tính điểm
    WEIGHT_DEBT = 1000
    WEIGHT_LINK = 20
    WEIGHT_DELAY = 50
    
    # Hạn ngạch học phần tự chọn (mặc định - có thể tùy chỉnh theo mục tiêu học)
    ELECTIVE_QUOTAS = {
        'general': 1,           # Học phần đại cương tự chọn
        'physical': 2,          # Học phần thể chất tự chọn
        'foundation': 1,        # Học phần cơ sở ngành tự chọn
        'specialization': 3,    # Học phần chuyên ngành tự chọn
    }
    
    # Mục tiêu học tập
    STUDY_GOALS = ['đúng hạn', 'học vượt']
    
    # Ngành học. Chuyên ngành được quản lý riêng, không đặt cùng cấp với ngành.
    MAJORS = ['Công Nghệ Thông Tin', 'Khoa học máy tính']
    SPECIALIZATIONS_BY_MAJOR = {
        'Công Nghệ Thông Tin': [
            'Công nghệ phần mềm',
            'Hệ Thống Thông Tin',
            'Truyền thông và Mạng máy tính',
        ],
        'Khoa học máy tính': [
            'Trí tuệ nhân tạo',
            'Khoa học dữ liệu',
        ],
    }


class DevelopmentConfig(Config):
    """Development Configuration"""
    DEBUG = True
    TESTING = False


class TestingConfig(Config):
    """Testing Configuration"""
    TESTING = True
    DEBUG = True


class ProductionConfig(Config):
    """Production Configuration"""
    DEBUG = False
    TESTING = False
