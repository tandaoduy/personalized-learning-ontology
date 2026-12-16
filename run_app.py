"""
Tập lệnh khởi động ứng dụng Flask.
"""

import logging
import os
import sys
from pathlib import Path


import io

# Fix UTF-8 output trên Windows terminal
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
else:
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace", line_buffering=True)

if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
else:
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace", line_buffering=True)


def setup_environment():
    """Chuẩn bị môi trường chạy trên Windows và UTF-8."""
    project_root = Path(__file__).parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))


def main():
    """Khởi động ứng dụng Flask."""
    setup_environment()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    print("\n" + "=" * 70)
    print("Hệ thống gợi ý kế hoạch học tập")
    print("=" * 70)
    print("\nDựa trên Ontology và thuật toán Beam Search")
    print("Mục tiêu: hỗ trợ sinh viên lập kế hoạch học tập cá nhân hóa\n")

    # Cổng chọn qua biến môi trường PORT (mặc định 5000). Trên macOS, AirPlay Receiver chiếm cổng 5000
    # và trả về 403, nên có thể chạy: PORT=5001 python run_app.py
    port = int(os.environ.get("PORT", "5000"))
    base_url = f"http://localhost:{port}"

    print("Đang kiểm tra cấu hình...")
    try:
        from backend.app.config import Config
        print("  Đã nạp cấu hình")
        print(f"    - Ontology: {Config.ONTOLOGY_PATH}")
        print(f"    - Dữ liệu sinh viên: {Config.STUDENT_DATA_JSON}")

        from backend.app.services.student_data_service import StudentDataService
        service = StudentDataService(Config.STUDENT_DATA_JSON, Config.STUDENT_DATA_CSV)
        students = service.get_all_students()
        print(f"  Đã nạp dữ liệu sinh viên: {len(students)} sinh viên")
        print(f"  Kiểm tra trạng thái: {base_url}/api/health")
        print(f"  Gỡ lỗi luồng: {base_url}/api/debug/pipeline/SV0001\n")
    except Exception as exc:
        print(f"  Kiểm tra cấu hình thất bại: {exc}\n")
        print("Vui lòng chạy chẩn đoán trước khi khởi động máy chủ.")
        sys.exit(1)

    print("Đang khởi động ứng dụng Flask...")
    print("=" * 70)
    print(f"Địa chỉ ứng dụng: {base_url}")
    print(f"Đầu mối API: {base_url}/api")
    print("\nCác API chính:")
    print("  - GET /api/students")
    print("  - GET /api/students/<id>")
    print("  - POST /api/students")
    print("  - GET /api/students/courses")
    print("  - GET /api/students/specializations")
    print("  - GET /api/students/next-id")
    print("  - POST /api/recommendations")
    print("  - POST /api/recommend")
    print("  - GET /api/health")
    print("  - GET /api/debug/pipeline/<student_id>")
    print("\nNhấn Ctrl+C để dừng máy chủ")
    print("=" * 70 + "\n")

    try:
        from backend.app.app import app
        # The auto-reloader imports the whole app twice (parent + child), i.e. parses the 35 MB
        # ontology twice before the server answers. Enable it only on demand: FLASK_RELOAD=1.
        app.run(debug=Config.DEBUG, port=port, use_reloader=Config.DEBUG and os.environ.get("FLASK_RELOAD") == "1")
    except KeyboardInterrupt:
        print("\nMáy chủ đã dừng")
    except Exception as exc:
        print(f"\nLỗi khi khởi động máy chủ: {exc}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
