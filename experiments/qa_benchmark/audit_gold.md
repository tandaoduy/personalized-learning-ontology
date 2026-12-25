# Rà soát đáp án vàng so với ontology

Ontology sha256 `6d8c89017e1e53a5…`; 491 câu; 201 học phần chưa lưu trữ. Sinh bởi `audit_gold.py`; không sửa gold hay ontology.

## 1. Học phần mà tín chỉ trong ontology khác tín chỉ gold dùng

| Mã | Tên | `credit` | `programCredit` | Không tính tích lũy/GPA | Gold dùng | Quy tắc | Nguồn chính thức | Câu hỏi tín chỉ | Có trong đáp án khác |
|---|---|---|---|---|---|---|---|---|---|
| QPAD011 | Giáo dục Quốc phòng - An ninh 1 (Đường lối quốc phòng của Đảng Cộng sản Việt Nam) | 0 | 3 | có | 3 | tín chỉ của học phần trong khung CTĐT (khớp programCredit trong ontology) | Quyết định của chủ đề tài (Tấn), 2026-12-25: tín chỉ CTĐT = programCredit, không tính tích lũy/GPA (excludedFromAccumulation=true); chưa kèm văn bản CTĐT để cố vấn đối chiếu | Q-COURSE_INFO-001 | Q-PROGRAM_INFO-001, Q-PROGRAM_INFO-002, Q-PROGRAM_INFO-007, Q-PROGRAM_INFO-013 … (+4) |
| QPAD02 | Giáo dục Quốc phòng - An ninh 2 (Công tác quốc phòng và an ninh) | 0 | 2 | có | 2 | tín chỉ của học phần trong khung CTĐT (khớp programCredit trong ontology) | Quyết định của chủ đề tài (Tấn), 2026-12-25: tín chỉ CTĐT = programCredit, không tính tích lũy/GPA (excludedFromAccumulation=true); chưa kèm văn bản CTĐT để cố vấn đối chiếu | Q-COURSE_INFO-028 | Q-PROGRAM_INFO-001, Q-PROGRAM_INFO-002, Q-PROGRAM_INFO-007, Q-PROGRAM_INFO-013 … (+4) |
| QPAD033 | Giáo dục Quốc phòng - An ninh 3 (Quân sự chung) | 0 | 1 | có | 1 | tín chỉ của học phần trong khung CTĐT (khớp programCredit trong ontology) | Quyết định của chủ đề tài (Tấn), 2026-12-25: tín chỉ CTĐT = programCredit, không tính tích lũy/GPA (excludedFromAccumulation=true); chưa kèm văn bản CTĐT để cố vấn đối chiếu | Q-COURSE_INFO-064 | Q-PROGRAM_INFO-001, Q-PROGRAM_INFO-002, Q-PROGRAM_INFO-007, Q-PROGRAM_INFO-013 … (+4) |
| QPAD044 | Giáo dục Quốc phòng - An ninh 4 (Kỹ thuật chiến đấu bộ binh và chiến thuật) | 0 | 2 | có | 2 | tín chỉ của học phần trong khung CTĐT (khớp programCredit trong ontology) | Quyết định của chủ đề tài (Tấn), 2026-12-25: tín chỉ CTĐT = programCredit, không tính tích lũy/GPA (excludedFromAccumulation=true); chưa kèm văn bản CTĐT để cố vấn đối chiếu | - | Q-PROGRAM_INFO-001, Q-PROGRAM_INFO-002, Q-PROGRAM_INFO-007, Q-PROGRAM_INFO-013 … (+4) |
| SOT301 | Nhập môn ngành Công nghệ thông tin | 0 | 1 | có | 1 | tính khi đăng ký, không tính tích lũy/điểm trung bình (khớp programCredit trong ontology) | Quyết định của chủ đề tài (Tấn), 2026-12-25: tín chỉ CTĐT = programCredit, không tính tích lũy/GPA (excludedFromAccumulation=true); chưa kèm văn bản CTĐT để cố vấn đối chiếu | Q-COURSE_INFO-070 | - |

Cách ontology biểu diễn: `credit` = tín chỉ tính tích lũy/GPA (0 nghĩa là không tính); `programCredit` = tín chỉ của học phần trong khung CTĐT; `excludedFromAccumulation` = có bị loại khỏi tín chỉ tích lũy và GPA không. Gold dùng `programCredit` khi có.
Việc cần làm: đối chiếu từng dòng với CTĐT/quy định chính thức, ghi nguồn vào `OFFICIAL_SOURCES`. Nếu số tín chỉ chính thức khác `programCredit`, sửa `programCredit` trong ontology (và tăng phiên bản), không sửa bảng trong code; phải làm trước khi đóng băng.

## 2. Câu COURSE_INFO mà gold khác ontology

- Có quy tắc đã chốt giải thích: **4** câu (Q-COURSE_INFO-001, Q-COURSE_INFO-028, Q-COURSE_INFO-064, Q-COURSE_INFO-070).
- **Chưa giải thích: 0** câu.

## 3. Dữ liệu thiếu: "chưa có" khác "không tồn tại"

- Học phần chưa có mô tả: **82**/201; chưa có chuẩn đầu ra: **80**/201. Trong số đó được câu hỏi nhắc tới: mô tả 11, chuẩn đầu ra 10.
- `expect_missing` không khớp ontology: **0**.
- Gold khẳng định "không có tiên quyết/song hành" (danh sách rỗng): **17** câu (Q-COURSE_INFO-008, Q-COURSE_INFO-018, Q-COURSE_INFO-022, Q-COURSE_INFO-028, Q-COURSE_INFO-032, Q-COURSE_INFO-033, Q-COURSE_INFO-036, Q-COURSE_INFO-065, Q-COURSE_INFO-068, Q-COURSE_INFO-085, Q-COURSE_INFO-115, Q-COURSE_INFO-116 … (+5)). Ontology không phân biệt được "không có" với "chưa nhập", nên các đáp án phủ định này chỉ đúng nếu dữ liệu tiên quyết của học phần đã đủ. Cần cố vấn xác nhận, hoặc giới hạn câu hỏi ở học phần đã rà.

## 4. Đáp án tổng hợp phụ thuộc tín chỉ đặc biệt

- **42** câu có danh sách môn/tổng tín chỉ chứa học phần ở mục 1: Q-GRAD_GAP-001, Q-GRAD_GAP-002, Q-GRAD_GAP-003, Q-GRAD_GAP-004, Q-GRAD_GAP-005, Q-GRAD_GAP-006, Q-GRAD_GAP-007, Q-GRAD_GAP-008, Q-GRAD_GAP-009, Q-GRAD_GAP-010, Q-GRAD_GAP-011, Q-GRAD_GAP-012 … (+30).

## Kết luận

- Quy tắc tín chỉ chưa có nguồn chính thức: **0** (-).
- Sai lệch gold–ontology chưa giải thích: **0**.
- `expect_missing` sai: **0**.
- Học phần 0 tín chỉ không có quy tắc: **0**.
