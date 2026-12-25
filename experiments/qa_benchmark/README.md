# Bộ câu hỏi kiểm thử chatbot hỏi đáp học vụ (QA benchmark)

Giai đoạn 0 của [kế hoạch chatbot](../../docs/KE_HOACH_CHATBOT_ONTOLOGY_QA.md): xây bộ câu hỏi và đáp án vàng **trước khi** đánh giá hệ thống, để kết quả không bị chỉnh theo hệ thống.

## File

| File | Nội dung |
|---|---|
| `questions.jsonl` | **491 câu** = 307 câu gốc của sinh viên + 39 câu của cố vấn + 102 câu bổ sung + 43 câu bổ sung lần 2 (trong đó 45 câu của cố vấn: 39 + 6 câu hỏi điểm), mỗi dòng một câu (schema bên dưới). Số này phải khớp `MANIFEST.json` (có test kiểm tra) |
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
| `audit_gold.py` → `audit_gold.md` | rà soát chỗ gold khác ontology hoặc không kiểm chứng được: học phần 0 tín chỉ và nguồn chính thức, câu "không có tiên quyết", dữ liệu thiếu |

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

## Câu bổ sung (102 câu, 2026-12)

Các trường hợp sinh viên hỏi thật lúc thử chatbot. Sinh từ bộ sinh ngẫu nhiên riêng (`SEED + 2`) sau mọi câu khác, nên 346 câu cũ
không đổi (id mới nối tiếp: `Q-PROGRAM_INFO-001…044`, `Q-COURSE_INFO-093…113`, `Q-GRAD_GAP-038…061`…). Đáp án vàng do
`reference.py` tính (bộ lọc khối/loại/học kỳ/tên trên khung CTĐT, `homes`, `progress`, `partial_candidates`).

| Loại câu | Nội dung | Đáp án vàng |
|---|---|---|
| `program_own`, `program_no_diacritics` | CTĐT của mình: khối đại cương / cơ sở ngành / tốt nghiệp / ngoại ngữ / thể chất, bắt buộc/tự chọn, học kỳ N, tên ("môn toán") | `type: program_courses`: danh sách môn, tín chỉ bắt buộc, yêu cầu từng nhóm tự chọn |
| `program_overview`, `program_other`, `program_list` | tổng quan CTĐT của mình / CTĐT khác (tính mọi chuyên ngành), danh sách CTĐT | số năm, tổng/bắt buộc/tự chọn tín chỉ, số học phần; danh sách CTĐT |
| `outside_program` | tìm môn mà CTĐT của mình không có ("có môn học máy không"); hỏi thông tin môn ngoài CTĐT | vẫn phải trả lời: các môn cùng tên trong danh mục và CTĐT có môn đó (`homes`); `in_program: false` |
| `progress`, `priority` | "có bị trễ tiến độ không", "cần học gấp môn nào" (hồ sơ chậm tiến độ / đang nợ môn / đúng tiến độ) | `on_track`, `debts`, `overdue` (môn bắt buộc kỳ trước chưa học), `blocking` |
| `shorten_with_debts` | muốn rút ngắn thời gian học khi đang nợ môn | như `ACCELERATE`, thêm `debts` phải được nhắc |
| `why_must` | "vì sao tôi phải học môn X" | `category`: bắt buộc / tự chọn theo CTĐT |
| `partial_name` | gọi tên môn không đầy đủ ("môn an toàn", "môn đồ án") | `type: clarify`, `reason: course_partial`: mọi môn có cụm từ đó, môn trong CTĐT của sinh viên (`in_program`) nêu trước |

Hồ sơ tổng hợp thêm: mỗi CTĐT hai sinh viên đã học xong kỳ 5, `profile: late` (bỏ hai môn bắt buộc kỳ 1–3, ghi ở `not_taken`) và
`profile: debt` (rớt hai môn kỳ 1–4, có môn đang chặn môn kỳ sau; bỏ một môn bắt buộc kỳ trước).

Đối chiếu tool lần đầu phát hiện bốn lỗi thật của hệ thống, đã sửa trong code (không sửa gold): (1) đếm CTĐT bỏ sót học phần có mã
phụ trong `EQUIVALENT_COURSES` (SOT348 = INT6900); (2) "môn đồ án" bị coi là "môn đó" (bỏ dấu trùng "do"); (3) "xử lý cần học
trước" bị coi là gõ sai "Xử lý ảnh"; (4) "đồ án có mấy" bị đọc thành "Đồ án cơ…". Chạy qua bộ hiểu câu (chỉ luật) thì ba mẫu câu
của tập dev bị hiểu sai ý và đã sửa luật theo tập dev: "khối tốt nghiệp" (không phải hỏi còn thiếu gì để tốt nghiệp), "sao em phải
học môn X", "X cần học trước môn nào" (tiên quyết, không phải học vượt).

## Câu bổ sung lần 2 (43 câu, 2026-12)

Các tình huống phải sửa lúc thử khung chat Sao Mai ([chat_cases.py](chat_cases.py), bộ sinh riêng `SEED + 3`, nối sau 448 câu cũ).

| Loại câu | Nội dung | Đáp án vàng |
|---|---|---|
| `follow_up`, `follow_up_unknown` | "còn X thì sao", "tiên quyết là gì" sau một câu trước; môn hỏi tiếp không tồn tại | trường được hỏi, lấy phần thiếu từ `history`; môn không có thì nói không có, không trả lời môn cũ |
| `course_overview`, `code_only` | "X là gì"; "mã môn X" | đủ mọi trường kể cả chuẩn đầu ra; chỉ mã (`type: code_only`) |
| `rude_only`, `rude_with_question` | có từ ngữ khiếm nhã | `type: remind`; hoặc `remind: true` kèm đáp án của câu hỏi |
| `own_failed` | sinh viên hỏi môn mình rớt | `type: own_failed`: môn và điểm từng lần |
| `grade_*` | sinh viên hỏi điểm môn, GPA, bảng điểm; hỏi điểm người khác thì từ chối | `type: grades` lấy từ hồ sơ tổng hợp (điểm giả lập) |
| `advisor_grade*` | cố vấn hỏi điểm một / nhiều sinh viên / cả lớp; lớp khác thì từ chối | như trên, theo từng sinh viên |

Hồ sơ tổng hợp thêm: mỗi CTĐT một sinh viên có đủ điểm (`…-graded`), trong đó một môn đã học lại.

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
2. `verify_gold.py` đối chiếu với các tool trên mọi câu máy tính được: **350/350 khớp**, cộng **45/45** câu của cố vấn (bộ nhận diện sinh viên ra đúng sinh viên / đúng lý do từ chối, hỏi lại; môn rớt, môn bị chặn và tiến độ tốt nghiệp khớp đáp án). Lần đối chiếu đầu của câu cố vấn phát hiện một lỗi thật của hệ thống: `ProgressRiskAnalyzer` bỏ mất chữ "đ" khi bỏ dấu nên lần học "Chưa đạt" có điểm ≥ 4 bị tính là đạt (188 sinh viên thật bị ảnh hưởng); đã sửa trong code, không sửa gold. Năm học phần ontology ghi 0 tín chỉ (SOT301, QPAD011, QPAD02, QPAD033, QPAD044) dùng giá trị trong code theo quyết định nội bộ đã chốt: SOT301 = 1 (`NON_GPA_ONE_CREDIT_COURSES`), QPAD011/QPAD02/QPAD033/QPAD044 = 3/2/1/2 (`PROGRAM_DISPLAY_CREDITS`); gold ghi chú rõ giá trị ontology và quy tắc áp dụng. **Quyết định này chưa được đối chiếu với CTĐT/quy định chính thức**: `audit_gold.py` đánh dấu "chưa có nguồn" cho cả năm học phần, và 42 câu có danh sách môn/tổng tín chỉ phụ thuộc chúng (xem `audit_gold.md`). Còn ba học phần 0 tín chỉ khác không có quy tắc (MAE3098, MAE3099, SH1), gold lấy đúng giá trị ontology. Trước đó, hai lần lệch đầu đều do bộ đọc tham chiếu thiếu luật hợp lệ chứ không phải tool sai: khối I.4 (chứng chỉ, `countsTowardTotal=false`) không tính vào điều kiện tốt nghiệp; môn thay thế còn phải qua luật mở lớp nên tool được phép trả "không có môn thay" nếu mọi môn trong nhóm bị loại kèm lý do. Gold đã được sửa theo dữ liệu ontology, không sửa theo đầu ra của tool.
3. `verify_gold.py` còn kiểm **độc lập** mọi đề xuất của tool thỏa: tiên quyết, song hành, kỳ mở, kỳ khuyến nghị (trừ học vượt) và tổng tín chỉ ≤ 27; `--exhaustive` thử mọi môn tự chọn của mọi sinh viên tổng hợp (kể cả sinh viên đang nợ môn) và nhiều mức tín chỉ mục tiêu. Môn học lại theo luật mở lớp riêng (`reference.offered_retake`: khung CTĐT của sinh viên, `openSemesterType`, `recommendedInSemester` hoặc vị trí trong khung CTĐT khác), cài lại độc lập theo quy tắc của hệ thống.
4. `audit_gold.py` rà soát gold với ontology: 0 sai lệch chưa giải thích, 0 `expect_missing` sai; còn 5 quy tắc tín chỉ chưa có nguồn chính thức và 17 câu khẳng định "không có tiên quyết/song hành" trên dữ liệu mà ontology không phân biệt được "không có" với "chưa nhập".
5. Cố vấn kiểm tra thủ công phiếu `review/phieu_duyet_bo_cau_hoi.pdf` (chưa làm; cần trước khi đóng băng).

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

## Chạy hệ thống trên bộ câu hỏi

`python experiments/run_qa_benchmark.py --system B3 --split dev` (B3: luật + ontology, không LLM; O1: thêm Gemini hiểu câu hỏi, cần `QA_LLM_PROVIDER=gemini`, `GEMINI_API_KEY`, `GEMINI_MODEL`; B1: LLM thuần chỉ nhận câu hỏi; B2 chưa cài đặt). Test bộ chấm: `backend/tests/test_qa_run_benchmark.py`.

Phạm vi chấm của bộ chạy hiện tại và các điều cần biết khi đọc kết quả:

- **Bỏ qua** câu cố vấn và câu cần chạy Agent (`requires_run`, `PLAN_REQUEST`, gồm `WHY_PLAN`): ghi `skipped`, không tính vào mẫu số.
- **Chưa chấm được bằng máy** (`correct = null`, cần chấm tay): điểm số / GPA, `program_list`, `program_overview`, câu nhắc nhở lẫn câu hỏi. Vẫn đo ảo giác và độ trễ.
- Chấm theo **tập mã học phần** trích từ văn bản câu trả lời (mọi hệ thống như nhau), trừ ba trường hợp mà câu trả lời ontology còn liệt kê cả kế hoạch đúng tiến độ / môn bị chặn: ACCELERATE, SUBSTITUTE và `own_failed` của B3/O1 chấm theo kết quả có cấu trúc của tool (`structured`), còn B1 chấm theo văn bản. Mã do chính người hỏi gõ không bị tính là ảo giác.
- Hành vi từ chối / hỏi lại của B1 được đoán theo từ khóa (heuristic), của B3/O1 lấy từ trạng thái từng phần của câu trả lời. Nên chấm tay mẫu để xác nhận heuristic B1.
- ACCELERATE/SUBSTITUTE chỉ có cận trên: "không đề xuất môn nào" không bị tính là sai, nên độ đầy đủ của hai intent này chưa đo.
- Bộ chấm được viết sau khi xem kết quả B3 trên tập `dev` và đã sửa 5 chỗ chấm sai do chính bộ chấm (không sửa gold hay hệ thống để khớp). Trước khi báo cáo, đóng băng bộ chấm cùng bộ câu hỏi.
