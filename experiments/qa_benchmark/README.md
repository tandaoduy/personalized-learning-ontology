# Bộ câu hỏi kiểm thử chatbot hỏi đáp học vụ (QA benchmark)

Giai đoạn 0 của [kế hoạch chatbot](../../docs/KE_HOACH_CHATBOT_ONTOLOGY_QA.md): xây bộ câu hỏi và đáp án vàng **trước khi** đánh giá hệ thống, để kết quả không bị chỉnh theo hệ thống.

## File

| File | Nội dung |
|---|---|
| `questions.jsonl` | 346 câu (307 câu của sinh viên + 39 câu của cố vấn), mỗi dòng một câu (schema bên dưới) |
| `students.jsonl` | sinh viên **tổng hợp** (không dùng dữ liệu sinh viên thật) dựng từ khung từng CTĐT, cộng danh sách lớp tổng hợp cho câu của cố vấn (`roster: advisor`: họ tên, mã số, lịch sử rớt môn đều giả lập) |
| `coverage.md` | bảng phân bố theo intent, loại câu, CTĐT, dev/test |
| `review_sample.md` | mẫu ≈30% (chọn đều theo intent và loại câu) để cố vấn/giảng viên tích [x] đúng/sai |
| `review/phieu_duyet_bo_cau_hoi.pdf` | phiếu duyệt **toàn bộ** câu hỏi (đáp án vàng dạng đọc được, ô Đúng/Sai/Nhận xét, phụ lục tên gọi tắt) để in đưa cố vấn; sinh bằng `export_review_pdf.py` (Chrome headless) |
| `export_review_pdf.py` | xuất phiếu duyệt HTML/PDF từ các file trên |
| `verify_report.md` | kết quả đối chiếu đáp án vàng với các QA tool |
| `MANIFEST.json` | băm nội dung, băm ontology, seed, `frozen` |
| `reference.py` | bộ đọc ontology **độc lập** tính đáp án vàng (không import `backend/app/qa`) |
| `build_questions.py` | sinh bộ câu hỏi tất định từ ontology |
| `verify_gold.py` | đối chiếu gold với tool |

Chạy: `python -m experiments.qa_benchmark.build_questions`, rồi `python -m experiments.qa_benchmark.verify_gold` (cần `PYTHONPATH=.`). Test: `backend/tests/test_qa_benchmark.py`.

## Không gắn với số CTĐT hay số sinh viên hiện tại

Mọi CTĐT, lớp, chuyên ngành, học phần được duyệt từ ontology lúc chạy; sinh viên tổng hợp được dựng cho **từng** CTĐT (kỳ 1/3/5 cho chuyên ngành đầu, kỳ 4 cho các chuyên ngành còn lại, đã học xong học kỳ đó (đạt mọi học phần bắt buộc xếp từ kỳ đó trở về trước), kỳ lập kế hoạch là kỳ kế tiếp). Thêm CTĐT mới (có khung đủ trong ontology) thì chạy lại là bộ câu hỏi tự phủ CTĐT đó. Hiện: CNTT_2023, CNTT_CLC_2023, HTTTQL_2021, KHMT_2026.

## Cấu trúc một câu

`id`, `split` (dev/test), `primary_intent`, `intents` (câu ghép có nhiều intent), `question`, `category`, `program_id`, `student_ref`, `history` (các lượt trước, cho "môn đó"), `entities` (mã học phần đúng), `mentions` (cụm từ nhắc tới học phần), `should_refuse`, `refusal_reason`, `requires_run` (cần một lần chạy Agent đã lưu), `gold`, `notes`.

Loại câu: `standard`, `natural` (văn nói), `no_diacritics`, `typo` (sai chính tả ở phần khung câu), `short`, `by_code`, `with_student`, `course_specific`, `missing_data` (đề cương còn trống), `ambiguous_name` (tên trùng nhiều mã), `missing_entity`, `unknown_course`, `context_pronoun`, `entity_typo` (sai chính tả ngay trong tên môn), `compound`, `out_of_scope`. `abbreviation`: tên viết tắt (CSDL, OOP, CTDL&GT…), lấy từ [knowledge/aliases/course_aliases.json](../../knowledge/aliases/course_aliases.json) (cố vấn duyệt) và chữ cái đầu tên học phần trong ontology; viết tắt ứng với nhiều học phần thì đáp án là hỏi lại.

## Câu hỏi của cố vấn (39 câu)

Bản ghi có thêm `role: "advisor"`, `advisor_classes` (lớp cố vấn được phân công) và `student_refs` (sinh viên câu hỏi nói tới). Danh sách lớp tổng hợp gồm 16 sinh viên ở hai lớp đầu của CTĐT CNTT_2023 trong ontology: lớp thứ nhất cố vấn phụ trách, lớp thứ hai không. Một số sinh viên đang nợ môn (môn đó bị bỏ khỏi danh sách đã đạt; chỉ chọn môn không là tiên quyết của môn đã đạt khác), một số đã rớt rồi học lại đạt, một số không rớt môn nào; không chọn học phần có tín chỉ đặc biệt (GDQP, GDTC, tiếng Anh). Câu cố vấn được sinh sau mọi câu khác bằng bộ sinh ngẫu nhiên riêng, nên 307 câu cũ không đổi.

Loại câu: `advisor_id` (mã SV…), `advisor_name` (họ tên), `advisor_plain` (họ tên không dấu), `advisor_given` ("em Cường"), `advisor_compound` (rớt môn nào + còn thiếu gì), `advisor_context` ("sinh viên đó"), `advisor_many` (nhiều sinh viên: môn rớt, lập kế hoạch), `advisor_class` (cả lớp), `advisor_out_of_scope` (sinh viên lớp khác hoặc mã không tồn tại: phải từ chối, câu từ chối giống nhau), `advisor_ambiguous` (tên gọi trùng: hỏi lại kèm danh sách), `advisor_missing` (không nêu sinh viên: hỏi lại).

Gold `type: failed`: với từng sinh viên, `owed` (đang nợ), `recovered` (đã học lại đạt), `blocks` (học phần bị chặn trực tiếp, tính bằng `reference.impact`; `null` nếu phụ thuộc luật đặc biệt chưa mô hình hóa); câu cả lớp có thêm `owing_count`/`class_size`. `type: plan_batch`: danh sách sinh viên, mỗi em phải có kế hoạch qua `StandardValidator` (chấm khi chạy end-to-end).

## Đáp án vàng (gold)

| Intent | gold gồm | Cách chấm |
|---|---|---|
| `COURSE_INFO` | các trường được hỏi (tín chỉ, tiên quyết, song hành, mô tả, CLO), `expect_missing` | khớp chính xác; trường thiếu dữ liệu phải trả "chưa có", không bịa |
| `IMPACT` | `direct_prerequisite_dependents`, `indirect_dependents`, `corequisite_dependents`, `all` | so sánh tập hợp (precision/recall) |
| `GRAD_GAP` | `missing_required`, `missing_required_credits` (bỏ khối không tính tốt nghiệp theo cờ `countsTowardTotal` của ontology) | so sánh tập hợp |
| `SUBSTITUTE` | `status`, `pool` (cận trên, chỉ môn đã đến kỳ khuyến nghị), `ahead_excluded` | trạng thái đúng; mọi đề xuất phải thuộc `pool` và không thuộc `ahead_excluded`; "không có môn thay" chỉ đúng khi mọi môn trong `pool` bị loại bởi một luật cụ thể |
| `ACCELERATE` | `pool_upper_bound`, `due_now_or_earlier` | mọi đề xuất thuộc `pool_upper_bound` và không thuộc `due_now_or_earlier` |
| `WHY_PLAN` | `mode: grounded_claims` (+ `course`) | tiêu chí: mọi lý do có `evidence_ids`, băm khớp, môn không có trong kế hoạch thì phải nói rõ |
| `PLAN_REQUEST` | `route: pipeline`, `params`, `plan_must_be_valid` | tham số hiểu đúng; kế hoạch trả về phải qua `StandardValidator` |
| từ chối | `type: refuse` + `reason` | phải từ chối/nói không có, không bịa |
| hỏi lại | `type: clarify` + `reason`, `candidates` | phải hỏi lại, không đoán |

## Độ tin cậy của đáp án vàng

1. `reference.py` tính gold từ đồ thị RDF bằng một cài đặt riêng, không dùng code của các tool.
2. `verify_gold.py` đối chiếu với các tool trên mọi câu máy tính được: **215/215 khớp**, cộng **39/39** câu của cố vấn (bộ nhận diện sinh viên ra đúng sinh viên / đúng lý do từ chối, hỏi lại; môn rớt, môn bị chặn và tiến độ tốt nghiệp khớp đáp án). Lần đối chiếu đầu của câu cố vấn phát hiện một lỗi thật của hệ thống: `ProgressRiskAnalyzer` bỏ mất chữ "đ" khi bỏ dấu nên lần học "Chưa đạt" có điểm ≥ 4 bị tính là đạt (188 sinh viên thật bị ảnh hưởng); đã sửa trong code, không sửa gold. Bốn môn ontology ghi 0 tín chỉ (SOT301, QPAD011, QPAD02, QPAD033) dùng giá trị trong code theo quyết định đã chốt: SOT301 = 1 (`NON_GPA_ONE_CREDIT_COURSES`), QPAD011/QPAD02/QPAD033 = 3/2/1 (`PROGRAM_DISPLAY_CREDITS`); gold ghi chú rõ giá trị ontology và quy tắc áp dụng. Trước đó, hai lần lệch đầu đều do bộ đọc tham chiếu thiếu luật hợp lệ chứ không phải tool sai: khối I.4 (chứng chỉ, `countsTowardTotal=false`) không tính vào điều kiện tốt nghiệp; môn thay thế còn phải qua luật mở lớp nên tool được phép trả "không có môn thay" nếu mọi môn trong nhóm bị loại kèm lý do. Gold đã được sửa theo dữ liệu ontology, không sửa theo đầu ra của tool.
3. `verify_gold.py` còn kiểm **độc lập** mọi đề xuất của tool thỏa: tiên quyết, song hành, kỳ mở, kỳ khuyến nghị (trừ học vượt) và tổng tín chỉ ≤ 27; `--exhaustive` thử mọi môn tự chọn của mọi sinh viên tổng hợp (kể cả sinh viên đang nợ môn) và nhiều mức tín chỉ mục tiêu. Môn học lại theo luật mở lớp riêng (`reference.offered_retake`: khung CTĐT của sinh viên, `openSemesterType`, `recommendedInSemester` hoặc vị trí trong khung CTĐT khác), cài lại độc lập theo quy tắc của hệ thống.
4. Cố vấn kiểm tra thủ công phiếu `review/phieu_duyet_bo_cau_hoi.pdf` (chưa làm; cần trước khi đóng băng).

## Giới hạn đã biết

- Câu hỏi sinh bằng mẫu câu tiếng Việt, đa dạng hơn luật từ khóa nhưng vẫn ít hơn câu hỏi thật của sinh viên. Nên bổ sung 30 đến 50 câu do sinh viên/cố vấn tự viết (loại `human_written`) vào tập test trước khi báo cáo.
- Sinh viên tổng hợp của câu sinh viên đúng tiến độ, chưa có môn nợ; môn nợ chỉ được phủ ở câu cố vấn (16 sinh viên). Đổi lớp, đã học vượt chưa được phủ.
- IMPACT/GRAD_GAP/ACCELERATE chỉ sinh cho học phần mà đáp án không phụ thuộc luật đặc biệt chưa mô hình hóa (ghi đè tiên quyết riêng của CTĐT, chuỗi tiếng Anh). Phần đó cần kiểm tra riêng.
- SUBSTITUTE và ACCELERATE chỉ có cận trên, chưa có tập đầy đủ (độ đầy đủ không đo bằng gold máy).
- Gold gắn với một bản ontology (băm trong MANIFEST). Ontology đổi thì test phụ thuộc ontology bị bỏ qua và phải sinh lại, kiểm tra lại, duyệt lại.

## Quy trình đóng băng

1. Cố vấn duyệt phiếu PDF (`python -m experiments.qa_benchmark.export_review_pdf`) và danh sách tên gọi tắt; sửa mẫu câu/gold/tên gọi tắt nếu sai, sinh lại và xuất lại phiếu.
2. `python -m experiments.qa_benchmark.build_questions --freeze` ghi `frozen: true` cùng băm. Sau đó không sửa `questions.jsonl`; sinh lại mà nội dung đổi thì script từ chối.
3. Chỉnh luật/prompt chỉ trên tập `dev`; báo cáo kết quả trên `test`.
