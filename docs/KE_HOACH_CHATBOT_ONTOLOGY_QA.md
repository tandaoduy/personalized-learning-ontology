# Kế hoạch: Chatbot hỏi đáp học vụ dựa trên Ontology + SPARQL (Ontology-based QA)

**Vị trí trong đồ án:** thành phần thứ hai, bổ trợ cho AI Agent lập kế hoạch học tập.
**Trạng thái triển khai:** tầng công cụ (IMPACT, COURSE_INFO, GRAD_GAP, SUBSTITUTE, ACCELERATE, WHY_PLAN) và lớp hiểu câu hỏi (ý định, liên kết thực thể, router) đã có; kiến trúc và hàm sử dụng xem [CHATBOT_QA_TOOLS.md](CHATBOT_QA_TOOLS.md). Bộ câu hỏi kiểm thử (491 câu: 446 câu sinh viên gồm viết tắt, mơ hồ, ngoài phạm vi, hỏi tiếp, hỏi điểm, và 45 câu cố vấn; gold độc lập, đối chiếu 350 + 45 câu với tool, 0 lệch; rà soát gold bằng `audit_gold.py`; phiếu duyệt PDF) xem [experiments/qa_benchmark/README.md](../experiments/qa_benchmark/README.md); còn thiếu cố vấn duyệt mẫu và đóng băng. Đã có composer/verifier (`answer.py`), endpoint `/api/qa/ask` và khung chat trên trang sinh viên và trang cố vấn với nút "Xem bằng chứng" (CHATBOT_QA_TOOLS.md mục 3B, 3C); cố vấn hỏi môn rớt, tiến độ tốt nghiệp và lập kế hoạch cho một hoặc nhiều sinh viên lớp mình phụ trách. Chưa làm: chạy so sánh baseline.
**Nguyên tắc bất biến (theo CLAUDE.md):** LLM chỉ *hiểu câu hỏi* và *diễn đạt câu trả lời*; mọi dữ kiện học vụ (mã môn, tín chỉ, tiên quyết, điều kiện tốt nghiệp) phải đến từ ontology/rule engine kèm evidence. Không có evidence thì chatbot từ chối, không đoán.

## 1. Tái sử dụng những gì đã có

| Nhu cầu của chatbot | Đã có trong repo | Cần làm thêm |
|---|---|---|
| Tiên quyết / song hành (có ghi đè theo CTĐT) | `OntologyEvidenceService.get_prerequisite_evidence`, `get_corequisite_evidence`, `knowledge/queries/*.rq` | Bọc thành tool |
| Chuỗi tiên quyết | `recommendation/ontology.py: get_prerequisite_chain`, API `/api/courses/<code>/prerequisite-chain` | Thêm chiều ngược (môn nào *phụ thuộc* môn A) |
| Khung CTĐT, số tín chỉ nhóm | `knowledge/queries/curriculum/view_program_*.rq`, `check_program_totals.rq`, `curriculum_sparql.py` | Tool "khung CTĐT" |
| Tiến độ SV theo nhóm | `ProgressRiskAnalyzer.progress_by_group`, `/student/progress` | Tool "còn thiếu gì để tốt nghiệp" |
| Giải thích kế hoạch | `grounded_explanation_service.py`, `capabilities/explanation.py`, `agent_run_store.py` | Tool "vì sao Agent đề xuất" đọc từ run đã lưu |
| Evidence, version, provenance | `OntologyFactEvidence`, `knowledge_versions` | Gắn vào mọi câu trả lời |
| Khung thực nghiệm, baseline | `experiments/run_stage6_baselines.py`, `run_ontology_ablation.py`, `docs/BASELINE_EXPERIMENT_PROTOCOL.md` | Thêm bộ QA benchmark |

Chưa có: bộ phân loại ý định (intent), tool dependents/impact, tool "thiếu gì để tốt nghiệp" ở dạng truy vấn có evidence, endpoint chat, bộ câu hỏi kiểm thử.

## 2. Kiến trúc đề xuất

```
Câu hỏi (VI) ─► [1] Intent + Entity extraction ─► [2] Query Planner ─► [3] Tool/SPARQL executor
                    (LLM hoặc rule/fuzzy)            (chọn template)       (ontology + student data)
                                                                               │ evidence
Trả lời + evidence + version ◄─ [5] Answer verifier ◄─ [4] Answer composer ◄───┘
                                  (mọi claim phải có evidence)   (template hoặc LLM paraphrase)
```

Quyết định thiết kế:
- **Template SPARQL có tham số, không để LLM sinh SPARQL tự do** ở bản chính. Lý do: kiểm chứng được, deterministic, đúng yêu cầu của cô. Text-to-SPARQL bằng LLM chỉ làm biến thể thực nghiệm (nếu còn thời gian).
- **Entity linking** tên môn (tiếng Việt, viết tắt, sai dấu) → mã môn qua ontology (`courseCode`, label) + fuzzy match. Mơ hồ thì hỏi lại, không chọn bừa.
- **Intent v1 (5 nhóm), đúng 4 ví dụ của cô + 1:**
  1. `PREREQ_OF` — "Muốn học môn B cần hoàn thành môn nào?"
  2. `GRAD_GAP` — "Em còn thiếu học phần nào để tốt nghiệp?"
  3. `FAIL_IMPACT` — "Nếu rớt môn A thì ảnh hưởng những môn nào?" (duyệt ngược đồ thị tiên quyết + song hành, lọc theo CTĐT/học kỳ mở)
  4. `WHY_PLAN` — "Vì sao Agent đề xuất kế hoạch này?" (đọc `GroundedExplanation` của run)
  5. `COURSE_INFO` — tín chỉ, loại học phần, học kỳ mở
- **Answer verifier:** mỗi mã môn/số tín chỉ trong câu trả lời phải xuất hiện trong evidence của lượt đó; thiếu → thay bằng câu từ chối chuẩn. Đây là điểm khác biệt khoa học so với baseline.
- **Quyền riêng tư:** câu hỏi cá nhân (`GRAD_GAP`, `WHY_PLAN`) chỉ truy cập hồ sơ của chính sinh viên đang đăng nhập; cố vấn theo `advisor_scope.py`. Chạy qua `input_guard.py`.

## 3. Các giai đoạn

### Giai đoạn 0 — Chốt phạm vi và bộ câu hỏi (≈1 tuần)
- Viết đặc tả `docs/DAC_TA_CHATBOT_QA.md`: intent, schema đầu vào/ra, định dạng evidence, quy tắc từ chối.
- **Xây bộ câu hỏi kiểm thử trước khi code** (tránh thiên vị): 150–250 câu, mỗi intent ≥ 25 câu, gồm: câu chuẩn, diễn đạt tự nhiên/sai chính tả, môn không tồn tại, câu mơ hồ, câu ngoài phạm vi, câu cần hồ sơ SV. Mỗi câu có *đáp án vàng* (gold) tạo bằng truy vấn ontology rồi **cố vấn/giảng viên kiểm tra thủ công** một mẫu. Lưu `experiments/qa_benchmark/questions.jsonl`.
- Đóng băng protocol (tương tự `STAGE6_FROZEN_PROTOCOL.md`).

### Giai đoạn 1 — Lớp tri thức: các tool truy vấn có evidence (≈1–2 tuần)
- Trích SPARQL thành file trong `knowledge/queries/qa/` (đúng định hướng "extract queries" đang dở): `prereq_of`, `dependents_of`, `program_structure`, `course_info`.
- Module mới `backend/app/qa/tools.py`: mỗi tool trả `QAFact` = dữ liệu + `OntologyFactEvidence` + query id/version.
- `dependents_of`: duyệt ngược `hasPrerequisiteCourse`/`corequisiteWith`, tôn trọng ghi đè theo CTĐT (`program_prerequisites.rq`).
- `graduation_gap`: dùng khung CTĐT + lịch sử SV; **không tự tính lại quy tắc**, tái dùng `progress_by_group` và validator quota.
- Test đơn vị từng tool theo mẫu `test_ontology_evidence.py`.

### Giai đoạn 2 — Hiểu câu hỏi và soạn câu trả lời (≈2 tuần)
- Bản **rule-based/fuzzy** (không LLM) làm baseline nội bộ: từ khóa + entity linking.
- Bản **LLM-assisted**: LLM chỉ xuất JSON `{intent, entities}` (structured output, kiểm schema bằng Pydantic); sau đó composer dùng template tiếng Việt; LLM chỉ tùy chọn *paraphrase*, kèm verifier chặn thêm dữ kiện mới.
- Hội thoại nhiều lượt tối thiểu: nhớ môn đang nói tới ("còn môn đó thì sao?"), hỏi lại khi mơ hồ.
- Schema mới trong `backend/app/schemas/`: `QARequest`, `QAAnswer` (`answer_text`, `claims[]`, `evidence_ids[]`, `ontology_version`, `refused`, `latency_ms`).

### Giai đoạn 3 — Tích hợp hệ thống (≈1 tuần)
- Route `POST /api/qa/ask` (thêm vào `agent_routes.py` hoặc `qa_routes.py`), phân quyền như `/api/students/*`.
- UI: khung chat ở `/student` và `/advisor`, mỗi câu trả lời có nút "Xem bằng chứng" (hiện triples, query id, version) — tái dùng thành phần hiển thị evidence nếu đã có ở trang kế hoạch.
- `WHY_PLAN` liên kết với `agent_run_store` (run id đang hiển thị).
- Ghi log mỗi lượt (câu hỏi, intent, evidence ids, thời gian) để phục vụ đánh giá; ẩn danh theo quy ước hiện có.

### Giai đoạn 4 — Thực nghiệm so sánh (≈2 tuần)
Các hệ thống so sánh (cùng bộ câu hỏi, cùng LLM nếu có):

| Mã | Hệ thống | Mục đích |
|---|---|---|
| QA-B1 | LLM thuần, không ngữ cảnh | Cận dưới (không ontology) |
| QA-B2 | LLM + RAG trên văn bản CTĐT (PDF/chunk) | Baseline "không ontology" công bằng |
| QA-B3 | Rule-based + ontology, không LLM | Giá trị riêng của ontology |
| QA-O1 | Ontology-QA + LLM (intent + paraphrase) | **Hệ thống đề xuất** |
| QA-O2 | Ontology-QA + LLM sinh SPARQL tự do (tùy chọn) | So sánh template vs text-to-SPARQL |

Chỉ số (khớp 4 yêu cầu của cô):
- **Độ chính xác:** exact-match tập mã môn (Precision/Recall/F1) so với gold; tỉ lệ *hallucination* (mã môn/tín chỉ không có trong ontology).
- **Mức độ đầy đủ:** recall trên tập đáp án (vd. đủ tất cả môn bị ảnh hưởng); với `GRAD_GAP` là recall nhóm còn thiếu.
- **Khả năng truy vết:** tỉ lệ claim có evidence hợp lệ (evidence coverage — tái dùng định nghĩa từ `experiments/`), tỉ lệ evidence kiểm lại được bằng cách chạy lại truy vấn.
- **Thời gian phản hồi:** p50/p95, tách thời gian LLM và thời gian truy vấn.
- **Bổ sung:** tỉ lệ từ chối đúng (câu ngoài phạm vi/môn không tồn tại), độ ổn định (chạy lại 3 lần, cùng kết quả).
- Kiểm định: McNemar hoặc bootstrap CI cho chênh lệch độ chính xác; báo cáo theo từng intent.
- Đánh giá người: 2 cố vấn chấm mẫu ~50 câu (đúng/đầy đủ/dễ hiểu, thang Likert) + Cohen's κ.
- Ablation: bỏ entity linking fuzzy, bỏ verifier, bỏ ghi đè theo CTĐT → đo mức suy giảm.

Script: `experiments/run_qa_benchmark.py`, kết quả `docs/QA_BENCHMARK_RESULTS.md`, cùng cấu trúc với `run_stage6_baselines.py`.

### Giai đoạn 5 — Viết đồ án / bài báo (≈2 tuần, chạy song song cuối GĐ4)
- Thêm RQ5: *"Ontology-grounded QA cải thiện độ chính xác và khả năng truy vết so với LLM/RAG thuần như thế nào?"* vào `KE_HOACH_THUC_NGHIEM_BAI_BAO.md`.
- Cập nhật `DATA_LIMITATIONS_AND_SOURCES.md` (giới hạn: một trường, một ontology, câu hỏi tiếng Việt, gold do nhóm xây).
- Nếu có thể, chạy QA trên bộ UIUC (`run_uiuc_external_validation.py`) để chứng minh khả năng chuyển giao.

## 4. Rủi ro và cách giảm

| Rủi ro | Giảm thiểu |
|---|---|
| Gold do chính nhóm tạo → bị cho là thiên vị | Cố vấn kiểm mẫu; công bố quy trình; κ giữa người chấm |
| Baseline RAG yếu → so sánh không công bằng | Cho RAG cùng nguồn văn bản, thử vài cấu hình chunk/top-k, báo cáo cấu hình tốt nhất |
| Tên môn tiếng Việt mơ hồ/viết tắt | Từ điển alias từ ontology + hỏi lại khi điểm tin cậy thấp |
| LLM thêm dữ kiện khi paraphrase | Verifier chặn; tùy chọn tắt paraphrase (dùng template) |
| Lộ dữ liệu SV qua chat | Ràng buộc quyền theo phiên, `input_guard`, không đưa dữ liệu thô vào prompt ngoài những gì cần |
| Lệch version ontology/SV | Mỗi câu trả lời gắn `ontology_version`; stale thì tính lại |

## 5. Tiêu chí hoàn thành (Definition of Done)

- 5 intent chạy end-to-end, mọi câu trả lời có evidence hoặc lý do từ chối.
- Hallucination rate của QA-O1 = 0% trên bộ test (do verifier), và báo cáo số liệu của baseline để so sánh.
- Bộ test ≥150 câu đã đóng băng; script benchmark tái lập được bằng một lệnh.
- `python -m pytest` xanh, có test cho từng tool và verifier.
- Tài liệu: đặc tả, kết quả benchmark, cập nhật CLAUDE.md phần kiến trúc.

## 6. Việc nên làm ngay (tuần này)

1. Gửi cô xác nhận danh sách 5 intent và các baseline QA-B1/B2/B3.
2. Viết 30–40 câu đầu tiên của bộ test (mỗi intent 6–8 câu) để xác định yêu cầu thực của tool.
3. Cài `dependents_of` + `QAFact` (phần khó nhất về logic, và chưa có sẵn).
4. ~~Quyết định LLM sử dụng~~ **Đã chốt (2026-12-25): một LLM qua API (Gemini, đã tích hợp ở `backend/app/qa/llm_gemini.py`) cho cả QA-B1, QA-B2, QA-O1.**
   - Lý do: giá trị khoa học nằm ở ontology + verifier nên cả bốn hệ thống phải dùng *cùng* một LLM; mô hình cục bộ nhỏ hiểu tiếng Việt/viết tắt kém, khiến chênh lệch bị quy cho mô hình chứ không phải ontology; chi phí API cho ~300 câu × 4 hệ thống × 3 lần chạy là nhỏ.
   - Cố định để tái lập: `GEMINI_MODEL` ghi cụ thể (không dùng alias "latest") vào protocol đóng băng; `temperature=0`; lưu phản hồi thô của mọi lần gọi (`rows.jsonl`); chạy lại 3 lần và báo cáo độ ổn định, không giả định temperature 0 là tất định tuyệt đối.
   - Phạm vi LLM của QA-O1: chỉ *hiểu câu hỏi* (function calling, không thấy kết quả tool/hồ sơ). Câu trả lời dùng template tiếng Việt, **không paraphrase** ở bản chính, nên ảo giác bằng 0 theo thiết kế; paraphrase (nếu còn thời gian) là biến thể QA-O1+ riêng.
   - Mô hình cục bộ (Ollama) chỉ làm phụ lục/ablation "chạy được khi không có API", không dùng cho kết quả chính.
5. Chạy thực nghiệm: `python experiments/run_qa_benchmark.py --system B3|O1|B1 --split dev|test [--repeat 3]` (QA-B2 chưa cài đặt). Kết quả ở `artifacts/qa_benchmark_runs/<hệ thống>_<thời điểm>/` (`rows.jsonl`, `summary.md`, `meta.json`). Chưa báo cáo số liệu cho đến khi bộ câu hỏi được đóng băng.
