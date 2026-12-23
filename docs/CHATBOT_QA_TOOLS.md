# Công cụ hỏi đáp học vụ cho chatbot (QA tools)

Tài liệu kỹ thuật cho tầng công cụ của chatbot "hỏi đáp + gợi ý kế hoạch" (kế hoạch tổng thể: [KE_HOACH_CHATBOT_ONTOLOGY_QA.md](KE_HOACH_CHATBOT_ONTOLOGY_QA.md)).
Mã nguồn: [backend/app/qa/](../backend/app/qa/). Truy vấn SPARQL: [knowledge/queries/qa/](../knowledge/queries/qa/).

## 1. Nguyên tắc

- **Dữ kiện học vụ chỉ đến từ ontology và rule engine.** LLM (làm sau) chỉ hiểu câu hỏi và diễn đạt kết quả; không chọn môn, không tự nêu tiên quyết/tín chỉ.
- **Mọi công cụ theo CTĐT của chính sinh viên** (khung theo lớp/hồ sơ, mục theo chuyên ngành đã chọn). Không có khung CTĐT riêng thì từ chối (`STUDENT_PROGRAM_FRAMEWORK_MISSING`), không đoán.
- **Không tự viết lại quy tắc.** Công cụ gọi lại hàm của `RecommendationEngine`/`ProgressRiskAnalyzer` rồi gắn bằng chứng, nên không lệch với Eligibility, Validator và trang tiến độ.
- **Fail-closed:** mã môn lạ, lệch version ontology, thiếu bằng chứng → `EvidenceSourceError`, hoặc đưa vào danh sách bị loại kèm lý do. Dữ liệu thiếu (vd. môn chưa có mô tả) được báo ở `missing`, không bịa.
- **Mọi đề xuất luôn thỏa ràng buộc cứng** (xem mục 1A): tiên quyết, song hành, kỳ mở, kỳ khuyến nghị, tổng tín chỉ ≤ 27.
- **Công cụ chỉ gợi ý.** Áp dụng vào kế hoạch phải đi qua `AgentPipeline.replan_from_feedback` để `StandardValidator` kiểm lại (xem mục 6).

## 1A. Ràng buộc cứng của mọi đề xuất

Áp dụng cho mọi công cụ trả về môn để đăng ký (SUBSTITUTE, ACCELERATE, kế hoạch của pipeline). File [constraints.py](../backend/app/qa/constraints.py) kiểm lại lựa chọn độc lập với bước chọn, bằng `engine.get_eligibility_report` và `engine._effective_coreqs`:

| Ràng buộc | Cách bảo đảm |
|---|---|
| Tiên quyết (đạt tất cả) | môn không có trong danh sách đủ điều kiện của engine thì bị loại (`not_eligible`) |
| Song hành | `with_corequisites` thêm mọi môn song hành chưa đạt vào lựa chọn; chúng cũng phải đủ điều kiện và tính vào tín chỉ |
| Kỳ mở (lẻ/chẵn, `openSemesterType`) | luật `open_semester` của engine |
| Kỳ khuyến nghị | chế độ "đúng hạn" của engine loại môn có kỳ khuyến nghị sau kỳ kế tiếp (`recommended_semester`) |
| Tổng tín chỉ ≤ 27 | `engine.max_credits` (`REGISTER_MAX_CREDITS`), tính cả môn song hành (`credit_limit`) |

- `check_selection(engine, student, codes, allow_ahead=False)` trả `SelectionCheck(ok, violations, total_credits, courses)`; `require_valid` ném `QA_PLAN_CONSTRAINT_VIOLATION:...` (fail-closed).
- **Ngoại lệ duy nhất:** `ACCELERATE` (học vượt) bỏ luật kỳ khuyến nghị vì chính câu hỏi là xin học trước kỳ khuyến nghị; vẫn giữ nguyên các ràng buộc còn lại. `SUBSTITUTE` không có ngoại lệ này: môn của kỳ sau bị loại (`recommended_semester`).
- Kiểm tra độc lập ở bộ câu hỏi: `experiments/qa_benchmark/verify_gold.py --exhaustive` dùng bộ đọc tham chiếu (không dùng engine) kiểm mọi đề xuất của mọi sinh viên tổng hợp; xem `backend/tests/test_qa_constraints.py`.

## 2. Kiến trúc

```
Câu hỏi (VI)
   │  understanding.py: HybridParser (luật trước, LLM chỉ khi luật không hiểu) + EntityLinker
   ▼  ParsedQuestion = [ParsedIntent(intent, mentions→mã môn, fields, params)]
   │  router.py: QAToolRouter chọn tool theo intent
   ▼
┌─────────────────────────── backend/app/qa ───────────────────────────┐
│ find_impacted_courses   get_course_info    find_graduation_gap       │
│ find_substitutes        find_acceleration    explain_plan (WHY_PLAN) │
│            └──────── program_context.py (CTĐT sinh viên, bằng chứng) │
└───────┬───────────────────────┬─────────────────────────┬────────────┘
        ▼                       ▼                         ▼
RecommendationEngine     OntologyEvidenceService    ProgressRiskAnalyzer
(khung CTĐT, eligibility, (SPARQL, triple, version)  (tiến độ theo nhóm)
 Beam Search)
        │                       │
        └──────────► kết quả có cấu trúc + OntologyFactEvidence ──► composer + verifier (answer.py) ──► /api/qa/ask ──► khung chat
Áp dụng vào kế hoạch: FeedbackOperation ──► AgentPipeline.replan_from_feedback ──► StandardValidator
```

Mỗi công cụ là hàm thuần (đồng bộ, không ghi dữ liệu), nhận `engine`, `service` (`OntologyEvidenceService`), `student` (`StudentProfile`), `expected_ontology_version`. Engine và service phải dùng cùng một đồ thị ontology (`OntologyEvidenceService(path, graph=engine.graph)`), nếu không sẽ báo lỗi.

## 3. Danh sách công cụ

| Công cụ | Câu hỏi mẫu | File | Hàm vào |
|---|---|---|---|
| `IMPACT` | "Rớt môn A thì ảnh hưởng môn nào?" | [impact.py](../backend/app/qa/impact.py) | `find_impacted_courses(engine, service, student, code, version)` |
| `COURSE_INFO` | "Cho tôi biết thông tin môn A" | [course_info.py](../backend/app/qa/course_info.py) | `get_course_info(service, code, version, program_id=None)` |
| `GRAD_GAP` | "Em còn thiếu gì để tốt nghiệp?" | [graduation_gap.py](../backend/app/qa/graduation_gap.py) | `find_graduation_gap(engine, service, student, version)` |
| `SUBSTITUTE` | "Tôi không thích môn A, thay bằng môn nào?" | [substitute.py](../backend/app/qa/substitute.py) | `find_substitutes(engine, service, student, code, version)` |
| `ACCELERATE` | "Tôi có thể học vượt những môn nào?" | [accelerate.py](../backend/app/qa/accelerate.py) | `find_acceleration(engine, service, student, version, target_credits=None)` |
| `WHY_PLAN` | "Vì sao Agent đề xuất kế hoạch này / môn X?" | [why_plan.py](../backend/app/qa/why_plan.py) | `explain_plan(run_result, version, plan_id=None, course_code=None)` |
| `PROGRAM_INFO` | "Có bao nhiêu môn toán?", "Học phần đại cương gồm những môn nào?", "Chương trình KHMT học gì?" | [program_info.py](../backend/app/qa/program_info.py) | `get_program_info(engine, service, student, clause, version, original=None)` |

Câu hỏi lập kế hoạch kỳ sau (`PLAN_REQUEST`) và xác nhận kế hoạch dùng thẳng pipeline Agent có sẵn, xem mục 6; router chỉ chuyển tham số đã hiểu sang pipeline.

### 3.1 IMPACT: môn bị ảnh hưởng khi rớt một môn
- Duyệt ngược đồ thị tiên quyết (BFS, đường ngắn nhất) trên tiên quyết **hiệu lực của CTĐT sinh viên**: `engine._effective_prereqs`, `_effective_coreqs`, `_program_spec_matches`.
- Tiên quyết là "phải đạt tất cả": rớt A thì mọi môn có A trong danh sách tiên quyết đều bị chặn, bất kể các tiên quyết còn lại.
- Tiên quyết lan truyền (depth 1 = trực tiếp, ≥2 = gián tiếp). Song hành chỉ ảnh hưởng trực tiếp, không lan.
- Môn sinh viên đã đạt không bị ảnh hưởng và không truyền tiếp (`already_passed`).
- Bằng chứng từng cạnh: `Q_QA_DEPENDENTS_02` (`edge_evidence.rq`: tiên quyết danh mục hoặc nút ghi đè của CTĐT) và `Q_QA_DEPENDENTS_03` (`program_membership.rq`: môn thuộc khung). Cạnh không có trong ontology (chuỗi tiếng Anh) ghi ở `rule_sources` với tên hằng số.

### 3.2 COURSE_INFO: thông tin học phần
- Sáu mục: tên, tín chỉ, tiên quyết, song hành, mô tả, CLO; mỗi mục có `OntologyFactEvidence` riêng (`info.evidence_for(field)`).
- Tín chỉ qua `service.get_course_credit_evidence` (có quy tắc đăng ký: tiếng Anh 4 TC, GDTC 1 TC). Bốn môn ontology ghi 0 tín chỉ dùng giá trị trong code (đã chốt): SOT301 = 1 (`NON_GPA_ONE_CREDIT_COURSES`), QPAD011/QPAD02/QPAD033 = 3/2/1 (`PROGRAM_DISPLAY_CREDITS`). `CourseInfo` giữ cả `ontology_credit` và `credit_rule` để câu trả lời nói rõ "ontology ghi 0, theo quy tắc …". Validator không đổi (vẫn dùng `catalog_credit`). Tiên quyết/song hành qua `get_prerequisite_evidence`/`get_corequisite_evidence` (truyền `program_id` để lấy ghi đè của CTĐT).
- Tên, mô tả, CLO qua `Q_QA_COURSE_TEXT_01` (`course_text.rq`). Mục trống nằm ở `info.missing`; chatbot phải nói "chưa có dữ liệu".
- Mô tả/CLO được nhập ở trang Phòng Đào tạo (`TrainingOfficeService.create_course/update_course`, tham số `description`, `outcomes`); thuộc tính ontology: `courseDescription`, `CourseLearningOutcome`, `hasLearningOutcome`, `cloLabel/cloText/cloOrder/cloLevel`.

### 3.3 GRAD_GAP: còn thiếu gì để tốt nghiệp
- Bọc `ProgressRiskAnalyzer.progress_by_group(student.__dict__, engine, pending_limit=None)` (cùng nguồn với `/student/progress`) để lấy danh sách môn bắt buộc còn thiếu **đầy đủ**, nhóm tự chọn còn thiếu, môn nợ, môn bị chặn, môn trễ.
- Tổng tín chỉ CTĐT từ `engine.program_credit_summary(student)`; tín chỉ tích lũy lấy từ hồ sơ sinh viên; `credits_remaining = max(0, tổng - tích lũy)`.
- Bằng chứng: `Q_QA_GRADGAP_01` (`program_requirements.rq`: `programCode`, `totalCredits`, từng section với `electiveRequirement`...) + triple "môn thuộc khung" cho từng môn còn thiếu. `student_inputs_hash` ghi dấu vân tay hồ sơ (lớp, chuyên ngành, môn đạt/rớt) vì tiến độ sinh viên nằm ngoài ontology.
- **Không kiểm tra**: điểm trung bình tối thiểu, chuẩn đầu ra ngoại ngữ/tin học, điều kiện xét tốt nghiệp khác. Chúng được liệt kê ở `not_covered`; chatbot không được trả lời như đã kiểm tra.
- `curriculum_complete` = hết môn bắt buộc, hết nhóm tự chọn thiếu, hết môn nợ.

### 3.4 SUBSTITUTE: thay môn
1. Tra `program["courses"][A]`:
   - không thuộc CTĐT → `not_in_program`; đã đạt → `already_passed`;
   - **bắt buộc → `required_not_substitutable`** (kèm môn tương đương nếu có trong `EQUIVALENT_COURSES`);
   - tự chọn → bước 2.
2. Nhóm tự chọn của A (`program["groups"]`); `engine._program_group_remaining` ≤ 0 → `group_already_satisfied` (A vốn không cần).
3. Ứng viên = môn tự chọn **cùng section** với A và phải nằm trong `engine.get_eligibility_report` chế độ **đúng hạn** (tiên quyết, kỳ mở, kỳ khuyến nghị, hạn mức nhóm). Môn của kỳ sau (chỉ có ở chế độ học vượt) vào `rejected` với luật `recommended_semester`. Phần còn lại vào `rejected` với `failed_rules` và `reasons` của engine (vd. `prerequisite`, `open_semester`, `elective_quota`).
   Sau đó thay thử vào kế hoạch đúng tiến độ (bỏ A nếu A đang trong kế hoạch, thêm ứng viên và môn song hành) và chạy `check_selection`; vi phạm (vd. `credit_limit`) thì vào `rejected`. Mỗi ứng viên có `plan_credits_after` (≤ 27).
4. Mỗi ứng viên có `shortfall_vs_original` (phần yêu cầu nhóm mà môn này đóng góp ít hơn A, tính bằng đơn vị của nhóm: tín chỉ hoặc số học phần), danh sách song hành bắt buộc đăng ký cùng, và bằng chứng: thuộc cùng section, tiên quyết theo CTĐT, học kỳ mở.
5. Sắp xếp theo thứ hạng ưu tiên của engine (mọi ứng viên đều `on_schedule`).
- Trạng thái: `substitutable`, `no_alternatives`, `required_not_substitutable`, `group_already_satisfied`, `already_passed`, `not_in_program`.

### 3.5 ACCELERATE: học vượt
- "Học vượt" = môn đã đủ điều kiện nhưng khung CTĐT xếp ở kỳ sau. Ứng viên = `eligible("học vượt") − eligible("đúng hạn")`, loại môn học lại (cùng `engine.get_eligibility_report`, đổi `study_goal`, không sửa hồ sơ sinh viên).
- Chạy hai lần Beam Search giống `capabilities/generation.py` (seed 42, `ranked[:24]`, `_random_select_electives` rồi `_beam_search_optimize`): kế hoạch đúng tiến độ (không trần) và kế hoạch học vượt (trần = `min(target_credits, engine.max_credits)`).
- Kết quả: `baseline_*`, `accelerated_*`, `credit_headroom = max_credits − baseline_credits`, `candidates` (mỗi môn có `semesters_ahead`, `in_accelerated_plan`, bằng chứng), `added_other` (môn đúng tiến độ mà kế hoạch học vượt chọn thay đổi do xếp ưu tiên khác), `dropped`.
- `require_valid` kiểm kế hoạch đúng tiến độ (đúng kỳ khuyến nghị) và kế hoạch học vượt (bỏ luật kỳ khuyến nghị) trước khi trả; vi phạm thì lỗi, không trả kết quả. Mỗi ứng viên có `fits_with_baseline` và `plan_credits_if_added` (thêm vào kế hoạch đúng tiến độ có còn ≤ 27 không); `operations()` từ chối môn không vừa hoặc tổng vượt trần.
- Chưa tích hợp phân tích rủi ro; chỉ có số liệu thực (tín chỉ so với trần quy chế). Rủi ro đầy đủ sẽ có khi chạy qua pipeline.

### 3.6 WHY_PLAN: vì sao đề xuất kế hoạch này
- Không tự suy ra lý do. Đọc `explanations` (`GroundedExplanationBatch`) mà Agent đã sinh ở bước `explain_plans` và lưu trong kết quả run (`AgentRunStore.load_result(run_id)`), rồi trả nguyên văn các `GroundedClaim` kèm `evidence_ids`, `decision_ids`, `source_refs`.
- Kiểm tra toàn vẹn, thiếu hay lệch là báo lỗi (fail-closed, mã `WHY_PLAN_*`): lược đồ hợp lệ (`GroundedExplanationBatch`, `RankingResult`); băm `ranking_hash(RankingResult)` tính lại phải bằng `batch.ranking_hash` (phát hiện kết quả xếp hạng bị sửa/lệch); `knowledge_versions.ontology_version` của kế hoạch phải bằng phiên bản ontology hiện tại (ontology đổi thì phải lập kế hoạch lại); kế hoạch và `candidates` tương ứng phải tồn tại.
- Mặc định giải thích kế hoạch được đề xuất (`ranking.recommended_plan_id`); có thể chọn `plan_id` khác hoặc chỉ một `course_code` ("vì sao có môn X": chỉ claim `course_classification` của môn đó; môn không thuộc kế hoạch thì báo lỗi).
- Kết quả `PlanExplanation`: `plan_id`, `is_recommended`, `strategy` (safe/balanced/accelerated), `courses`, `claims` (xếp theo phân loại, hợp lệ, rủi ro, xếp hạng), `plan_hash/validation_hash/ranking_hash`, `template_version`, `knowledge_versions`, `evidence_ids`.

### 3.7 WHY_PLAN cho môn không có trong kế hoạch: "Vì sao môn B chưa được đề xuất?"
- Hỏi về một môn cụ thể ("vì sao có/không có môn X", "sao không có môn X trong kế hoạch", "môn X sao chưa được đề xuất"): môn có trong kế hoạch đề xuất thì dùng `explain_plan` như trên; môn không có (hoặc chưa có kế hoạch) thì dùng [course_status.py](../backend/app/qa/course_status.py) `explain_course_status`.
- Công cụ không tự xét điều kiện: đọc luật đã loại môn và dữ kiện của luật (`ExcludedCourse.failed_rules` + `ExcludedCourse.detail` của `RecommendationEngine.get_eligibility_report`, cùng nguồn với bước `build_course_space` của Agent). Luật tiên quyết kèm bằng chứng tiên quyết từ ontology.
- Trạng thái: `already_passed`, `not_in_program`, `not_eligible` (kèm luật), `eligible_not_in_plan` (môn tự chọn cùng nhóm với môn đã chọn, hoặc mức ưu tiên thấp hơn mọi môn trong kế hoạch, theo `priority_score` đã ghi trong run), `eligible_no_plan` (đủ điều kiện, chưa có kế hoạch để đối chiếu: không đoán).
- Câu trả lời dùng chung bộ câu với trang Kế hoạch học tập: [plain_reasons.py](../backend/app/services/recommendation/plain_reasons.py), ví dụ "NEC326 – An toàn và bảo mật thông tin chưa được đề xuất cho học kỳ 7 vì bạn chưa đạt học phần tiên quyết SOT320 – Kỹ thuật lập trình, cần học lại cho đạt trước." Không in mã luật (`prerequisite`, `ENGINE_FILTERED`, …) hay điểm số nội bộ.
- Trang Kế hoạch học tập: `EligibilityDecision` có thêm `reason_text` (câu lý do) và `blocking_courses`; `reason_code` là luật cụ thể (vd. `PREREQUISITE`, `OPEN_SEMESTER`) thay cho `ENGINE_FILTERED`. Mục "Vì sao một số học phần chưa được đề xuất?" hiển thị ở cả chế độ Agent. Lời giải thích kế hoạch (`grounded-explanation-vi-v2`) nói mức rủi ro và loại phương án bằng chữ, không in điểm 4 chữ số hay mã chiến lược.

### 3.8 PROGRAM_INFO: hỏi về cấu trúc chương trình đào tạo

Đọc khung CTĐT trong ontology (`hasCurriculumSection` → mục có `knowledgeBlock`, `hasRequiredCourse`, `hasElectiveCourse`,
`electiveRequirement`; thông tin CTĐT `programName`, `trainingDuration`, `totalCredits`, …). Câu hỏi chỉ dùng để chọn bộ lọc:
khối (đại cương = phần I, chuyên nghiệp = II, cơ sở ngành II.1, ngành/chuyên ngành II.2, tốt nghiệp II.3, thể chất/quốc phòng I.4,
ngoại ngữ I.3, hoặc ghi thẳng "II.1"), bắt buộc/tự chọn, học kỳ N, cụm tên môn sau "môn/học phần" ("môn toán" → tên bắt đầu bằng
"Toán"), và CTĐT được nêu tên (mặc định là CTĐT của sinh viên, lọc theo chuyên ngành). Không có bộ lọc thì trả tổng quan (số năm,
số học phần, tổng/bắt buộc/tự chọn tín chỉ, bằng cấp, các khối). Có bộ lọc thì "Kết luận: … có N học phần …" rồi danh sách theo
khối I → II, mỗi môn một dòng "mã – tên – N tín chỉ"; nhóm tự chọn ghi "chọn đủ N tín chỉ" (không cộng tín chỉ của mọi môn tự
chọn; CTĐT nhiều chuyên ngành thì không cộng dồn nhóm của các chuyên ngành). Tín chỉ dùng cùng quy tắc với `COURSE_INFO`.

**Học phần ngoài CTĐT.** Sinh viên được tìm hiểu mọi học phần của trường. Tìm theo tên mà CTĐT của sinh viên không có môn nào
→ liệt kê các môn cùng tên trong danh mục (trùng tên đứng đầu), mỗi môn ghi CTĐT có môn đó (`course_homes`: triple CTĐT → mục →
học phần), kèm gợi ý hỏi "X học gì?". "Học …" sau từ ghép ("khoa học", "tin học"…) không tính là khớp ("học máy" ≠ "Khoa học máy
tính"). `COURSE_INFO` của môn ngoài CTĐT vẫn trả lời đủ, tiêu đề ghi "(ngoài CTĐT … của bạn; thuộc CTĐT …)" thay vì "theo CTĐT".

### 3.9 GRAD_GAP theo góc hỏi: trễ tiến độ, cần học gấp

`params["focus"]` (chỉ đổi cách trình bày): `progress` ("có bị trễ tiến độ không", "đúng tiến độ không") → "Kết luận: có/không"
theo môn đã rớt chưa học lại và môn bắt buộc của các kỳ trước chưa học (`ProgressRiskAnalyzer`, `overdue_courses`);
`priority` ("cần học gấp", "nên ưu tiên") → môn rớt đang chặn môn sau (chặn nhiều trước), môn rớt khác, môn trễ.
"Tiến độ tốt nghiệp" vẫn là câu hỏi còn thiếu gì. Danh sách môn còn thiếu xếp theo khối I → II → III (`block_order`).

## 3A. Lớp hiểu câu hỏi

File [understanding.py](../backend/app/qa/understanding.py) (hiểu) và [router.py](../backend/app/qa/router.py) (điều phối). Lớp này chỉ hiểu câu hỏi, không trả lời nội dung học vụ.

| Thành phần | Vai trò |
|---|---|
| Tên gọi thiếu | "môn an toàn": khi không khớp được gì, cụm sau "môn/học phần" được dò trong tên **mọi học phần của danh mục**; môn thuộc CTĐT của sinh viên đứng trước, môn khác ghi "(ngoài CTĐT của bạn)" (nhiều hơn 3 môn thì chia hai nhóm Trong/Ngoài CTĐT). Một từ: phải là chữ đầu tên; sau cụm phải là từ hỏi/từ nối hoặc hết câu; "kinh tế học gì" coi "học" là động từ nên hỏi cả "Kinh tế chính trị…" lẫn "Nhập môn Kinh tế học". Nhiều môn → hỏi "Bạn muốn hỏi A hay B?"; một môn → hỏi xác nhận. Không bao giờ tự chọn |
| `normalize(text)` | chữ thường, bỏ dấu (đ→d), bỏ dấu câu; mọi so khớp đều trên văn bản này nên gõ không dấu vẫn hiểu |
| `EntityLinker(course_data, scope, aliases=None)` | cụm từ → mã học phần, theo thứ tự: (1) mã (`INS326`, cả mã chỉ gồm số); (2) tên đầy đủ, hoặc tên bỏ phần ngoặc ("Thị giác máy tính" cho "... (LT+TH)"; tên đầy đủ của môn khác thắng); (3) tên gọi tắt trong [knowledge/aliases/course_aliases.json](../knowledge/aliases/course_aliases.json) (cố vấn duyệt; trỏ tới **tên** học phần, `case_sensitive` cho viết tắt trùng từ thường như "AI"/"ai") và viết tắt chữ cái đầu sinh từ tên trong ontology (`initials`: CSDL, MMT…; bỏ viết tắt có nguyên âm trùng một từ trong tên môn); (4) chỉ khi chưa tìm thấy gì: so khớp gần đúng (`_fuzzy`) — chỉ chấp nhận đúng **một từ** sai, các từ khác khớp đúng vị trí; điểm ≥ 0,90 thì nhận, 0,80–0,90 thì `code=None` + 1 ứng viên (`uncertain`, router hỏi lại `course_uncertain`). Không phân biệt dấu, tên dài thắng tên ngắn. Trùng nhiều mã thì ưu tiên học phần thuộc CTĐT của sinh viên; vẫn mơ hồ thì `code=None` và `candidates` để hỏi lại. Tên khớp nhiều môn ("Giáo dục thể chất") thì thử tên đầy đủ gần đúng của riêng các môn đó |
| `RuleBasedParser` | tách câu thành mệnh đề (theo `? . ! ;` và tại "vì sao/tại sao/lý do"), mỗi mệnh đề gán một ý định theo luật từ khóa có thứ tự ưu tiên, trích `fields` (COURSE_INFO), `params` (`target_credits`, `goal`, `avoided_courses`/`preferred_courses`) |
| `LLMParser(linker, llm_call)` | `llm_call(prompt) -> str` được tiêm từ ngoài (không gắn cứng nhà cung cấp). Prompt chỉ chứa văn bản câu hỏi, không có điểm hay hồ sơ. LLM chỉ trả cụm từ nguyên văn trong câu hỏi; đầu ra bị kiểm: ý định phải thuộc danh sách, cụm từ phải có trong câu hỏi (chống bịa), mã học phần chỉ lấy qua `EntityLinker`. Sai định dạng thì ném `ValueError` |
| `GeminiIntentCaller` ([llm_gemini.py](../backend/app/qa/llm_gemini.py)) | một `llm_call` dùng **Gemini function calling**: khai báo mỗi ý định là một hàm (tham số chỉ gồm `course_mentions` nguyên văn, `fields`, `target_credits`; không có tham số mã học phần), `mode=ANY`, `temperature=0`, tắt tự động gọi hàm. Chỉ gửi văn bản câu hỏi; Gemini không thấy kết quả tool, chỉ gọi một vòng. Function call được đổi thành JSON đúng hợp đồng của `LLMParser`, nên vẫn qua mọi kiểm tra ở trên. Câu ngoài phạm vi → hàm `UNSUPPORTED` → quay về luật. `build_llm_call(Config)` bật khi `QA_LLM_PROVIDER=gemini` và có `GEMINI_API_KEY`, `GEMINI_MODEL`; thiếu thì trả `None` (chỉ dùng luật) |
| `HybridParser` | luật trước (nhanh, xác định, không tốn token); chỉ gọi LLM khi luật trả `UNKNOWN` hoặc ý định cần môn mà không tìm thấy môn. LLM lỗi/sai định dạng thì quay về kết quả của luật (`parser="rules(fallback)"`) |
| `QAContext` | `last_codes`, `last_run_id` để hiểu "môn đó", "kế hoạch vừa rồi"; router tự cập nhật sau mỗi câu |
| `QAToolRouter(engine, service, run_store=None, llm_call=None).answer(student, question, context=None, run_id=None, run_result=None)` | phân tích, gọi tool, trả `QAResponse(question, parsed, outcomes)` |

Ý định và cách xử lý (thứ tự ưu tiên trong một mệnh đề: WHY_PLAN > SUBSTITUTE > ACCELERATE > IMPACT > GRAD_GAP > PLAN_REQUEST > COURSE_INFO):

| Ý định | Tín hiệu | Tool |
|---|---|---|
| `WHY_PLAN` | vì sao, tại sao, lý do, giải thích | `explain_plan` (cần run đã lưu) |
| `SUBSTITUTE` | thay thế/thay bằng/đổi sang/môn khác; không thích/không muốn học (khi không phải yêu cầu lập kế hoạch) | `find_substitutes` |
| `ACCELERATE` | học vượt/học trước/học sớm/ra trường sớm | `find_acceleration` |
| `IMPACT` | rớt/trượt/không đạt/học lại | `find_impacted_courses` |
| `GRAD_GAP` | tốt nghiệp, còn thiếu, chưa học | `find_graduation_gap` |
| `PROGRAM_INFO` | chương trình/CTĐT/ngành + học gì/gồm/bao nhiêu; bao nhiêu/mấy môn; các môn đại cương/tự chọn/…; khối …; học kỳ N có những môn nào; có môn X không. Không nhận khi hỏi tình trạng của mình ("tôi chưa/đã/còn…") hay hỏi một môn cụ thể | `get_program_info` |
| `PLAN_REQUEST` | kế hoạch, kỳ sau/kỳ tới, nên học, gợi ý | không chạy: trả `route_to_pipeline` + `planning_hints` cho Agent pipeline |
| `COURSE_INFO` | tín chỉ, tiên quyết, song hành, mô tả, chuẩn đầu ra, thông tin | `get_course_info` |

`QAOutcome.status`: `ok`, `needs_clarification` (thiếu môn hoặc tên mơ hồ, kèm danh sách mã để chọn), `needs_plan` (hỏi WHY_PLAN khi chưa có run), `route_to_pipeline`, `unsupported` (không hiểu, `QA_INTENT_UNSUPPORTED`), `error` (lỗi fail-closed của tool, `error_code`). Câu ghép như "Kỳ sau tôi học những môn nào? Vì sao?" cho hai kết quả: `route_to_pipeline` rồi `needs_plan`; gọi pipeline xong, hỏi lại với `run_id` để nhận WHY_PLAN.

## 3B. Soạn câu trả lời, kiểm tra và endpoint chat

| Thành phần | Vai trò |
|---|---|
| `compose(response, names, known_codes)` ([answer.py](../backend/app/qa/answer.py), `qa-composer-v1`) | soạn câu trả lời tiếng Việt **theo mẫu** từ kết quả tool (không dùng LLM). Mỗi mã môn/số tín chỉ được viết ra đồng thời được ghi thành `Fact` trỏ tới `EvidenceItem` (triple ontology + truy vấn, quy tắc trong code `RULE_*`, hồ sơ sinh viên `STUDENT_*`, run của Agent). Tên môn trong câu trả lời lấy từ triple `courseName` của bằng chứng |
| `verify_text(text, facts, known_codes)` | mọi mã học phần (`INS326`; mã chỉ gồm số khi là mã có thật) và mọi "N tín chỉ" trong câu trả lời phải khớp một `Fact` có bằng chứng. Có vi phạm → **cả câu** thay bằng câu từ chối chuẩn (`refused=True`, `verified=False`) |
| Lỗi tool | `error_code` đổi thành câu tiếng Việt rõ ràng (vd. `WHY_PLAN_COURSE_NOT_IN_PLAN` → "Học phần bạn hỏi không có trong kế hoạch đề xuất…", `WHY_PLAN_STALE_ONTOLOGY_VERSION` → yêu cầu lập lại kế hoạch); mã chưa có câu riêng → câu từ chối chuẩn |
| `POST /api/qa/ask` ([qa_routes.py](../backend/app/routes/qa_routes.py)) | `{question}` (sinh viên) hoặc `{question, student_id}` (cố vấn, trong phạm vi lớp phụ trách). Câu ≤ 500 ký tự. Trả `answer`, `parts`, `facts`, `evidence`, `verified`, `refused`, `ontology_version`, `run_id`, `latency_ms`. Câu lập kế hoạch (`route_to_pipeline`) chạy luôn `AgentPipeline` (mục tiêu lấy từ câu hỏi hoặc hồ sơ), lưu run vào `AgentRunStore`, nên "Vì sao?" ngay sau đó giải thích đúng run này. Ngữ cảnh hội thoại (`QAContext`) giữ trong session theo sinh viên; `POST /api/qa/reset` xóa. Mỗi lượt ghi `artifacts/qa_logs/qa_turns.jsonl` với mã sinh viên đã băm |
| Khung chat ([_qa_chat.html](../backend/app/templates/student/_qa_chat.html), [qa-chat.js](../backend/app/static/js/qa-chat.js), [qa-chat.css](../backend/app/static/css/qa-chat.css)) | nút nổi (logo trợ lý) trên trang sinh viên và cố vấn; câu trả lời hiển thị kèm giờ gửi. Bằng chứng vẫn được API trả về và ghi nhật ký nhưng không hiện trên giao diện. Mọi chuỗi đều được escape trước khi định dạng (danh sách lồng 3 cấp, mã học phần, "Kết luận:/Lưu ý:/Gợi ý:") |

Đo trên dữ liệu thật (SV001): thông tin môn ~60 ms, ảnh hưởng khi rớt ~550 ms, lập kế hoạch qua Agent ~450 ms (sau khi engine đã nạp).

## 3C. Chatbot cho cố vấn

Cùng endpoint `/api/qa/ask`, cùng bộ soạn và bộ kiểm tra; khác ở chỗ sinh viên được nêu ngay trong câu hỏi.

| Thành phần | Vai trò |
|---|---|
| `StudentLinker(scope_students, roster_ids)` ([students.py](../backend/app/qa/students.py)) | tìm sinh viên trong câu hỏi: mã (`SV001`, `sv 1`, `mssv 68130001`, số trong danh sách "SV001, 002 và 4"), họ tên (có hoặc không dấu), tên gọi sau "em/bạn/sinh viên" ("em Bình"), lớp ("lớp 65.CNTT-1"), "cả lớp". **Chỉ tìm trong lớp cố vấn được phân công** (`advisor_scope.filter_students`): tên sinh viên lớp khác không bao giờ được so khớp. Mã ngoài phạm vi, mã không tồn tại, và "em <Tên viết hoa>" không khớp ai đều trả cùng một câu từ chối (không cho biết sinh viên có tồn tại hay không). Tên gọi trùng nhiều em → hỏi lại kèm mã; cố vấn nhiều lớp mà hỏi "cả lớp" → hỏi lớp nào. `masked_question` thay phần nêu sinh viên bằng "sinh viên": chỉ bản này được đưa cho bộ hiểu câu hỏi, cho LLM (nếu bật) và vào nhật ký |
| `FAILED_COURSES` ([failed_courses.py](../backend/app/qa/failed_courses.py)) | ý định mới: "rớt những môn nào", "đang nợ môn gì", "các môn đã rớt". Nêu một học phần cụ thể hoặc có "nếu/thì/ảnh hưởng" thì vẫn là `IMPACT`. `find_failed_courses` trả môn **đang nợ** (`failed_courses`, kèm điểm từng lần chưa đạt và học phần bị chặn trực tiếp qua `find_impacted_courses`) và môn **đã học lại đạt**; bằng chứng là băm các lần học trong hồ sơ. Sinh viên cũng hỏi được ("Em đã rớt những môn nào?") |
| `GRADE` ([course_grades.py](../backend/app/qa/course_grades.py)) | "môn SOT332 tôi bao nhiêu điểm", "GPA của tôi", "xem bảng điểm"; cố vấn: "điểm môn SOT332 của SV009 / của SV001, SV002 / của cả lớp". `find_grades` đọc điểm, trạng thái, các lần học trong hồ sơ (không tự tính); điểm không được nhập trả "miễn / không ghi điểm", không trả 0. Sinh viên nêu sinh viên khác thì từ chối (`QA_OTHER_STUDENT_GRADES`). Điểm rèn luyện, xin sửa điểm, "mấy điểm thì qua" không thuộc ý định này |
| Router | `parse(student, question)` và `run(student, parsed, …, detail=True)` tách nhau: câu về nhiều sinh viên chỉ được hiểu (và gọi LLM) **một lần**, rồi chạy tool cho từng em. `student=None`: ý định cần sinh viên trả `needs_clarification` (`student_missing`); hỏi thông tin học phần thì vẫn trả lời |
| `compose_sections` | một em: tiêu đề "Sinh viên 004 – … (lớp …)" + câu trả lời đầy đủ, gọi là "sinh viên" thay vì "bạn". Nhiều em: môn nợ, tiến độ tốt nghiệp, kế hoạch thành **một dòng mỗi em** (môn nợ chỉ liệt kê em có nợ, kèm "N/M sinh viên"); ý định khác trả đầy đủ dưới tên từng em. Mã sinh viên được ghi thành `Fact(kind="student")` để bộ kiểm tra không nhầm với mã học phần |
| Endpoint | không nêu sinh viên thì dùng `student_id` trong body, nếu không thì **sinh viên đang hỏi** của câu trước (chỉ nhớ khi câu trước nói về đúng một em; nhóm/lớp phải nêu lại). Giới hạn mỗi câu: lập kế hoạch 30 em (~0,5 s/em), môn nợ/tiến độ 100 em, ý định trả đầy đủ 10 em; vượt thì hỏi lại. Lập kế hoạch nhiều em: chạy `AgentPipeline` cho từng em, lưu từng run (hỏi tiếp "Vì sao…" với từng em); kế hoạch chỉ là đề xuất, chốt vẫn theo luồng xác nhận từng em. `data.students` cho khung chat hiện "Đang hỏi về: …". Nhật ký: câu hỏi đã che tên/mã, mã sinh viên băm |

Đo trên dữ liệu thật (lớp 65.CNTT-1, 79 em): môn rớt một em ~0,6 s (có tính môn bị chặn), cả lớp ~0,6 s (dạng ngắn), kế hoạch 3 em ~1,3 s.

## 4. Mô-đun dùng chung: `program_context.py`

| Hàm | Vai trò |
|---|---|
| `check_snapshot(engine, service, version)` | version ontology khớp; engine và service dùng cùng đồ thị |
| `resolve_student_program(engine, student)` | gọi `engine.program_node_for`, `engine._program_for_profile`, `_program_spec_matches`; trả `StudentProgram(node, program, program_id, scope)` hoặc lỗi `STUDENT_PROGRAM_FRAMEWORK_MISSING` |
| `membership_triples(service, node, code)` | `Q_QA_DEPENDENTS_03`: triple program → section → course |
| `section_requirement_triples(...)` | thuộc tính của section chứa môn (yêu cầu tự chọn) |
| `course_evidence(service, node, code, version, program_id)` | membership + `get_prerequisite_evidence` + `get_semester_offering_evidence` |

## 5. Hàm của hệ thống được dùng lại và phần đã sửa

Dùng lại nguyên trạng: `RecommendationEngine.program_node_for`, `_program_for_profile`, `_effective_prereqs`, `_effective_coreqs`, `_program_spec_matches`, `_program_group_remaining`, `_group_weight`, `_program_entry_semester`, `program_credit_summary`, `_random_select_electives`, `_beam_search_optimize`; `OntologyEvidenceService.get_prerequisite_evidence`, `get_corequisite_evidence`, `get_semester_offering_evidence`, `get_course_evidence`, `get_course_credit_evidence`; `ProgressRiskAnalyzer.progress_by_group`.

Hai thay đổi nhỏ, tương thích ngược, trên code có sẵn:
- [eligibility.py](../backend/app/services/recommendation/eligibility.py): tách `get_eligibility_report(student, priority_mode, study_goal=None)` (trả thêm danh sách môn bị loại kèm lý do và học kỳ kế tiếp). `get_eligible_courses` gọi lại hàm này nên hành vi cũ không đổi.
- [progress_risk_analyzer.py](../backend/app/services/progress_risk_analyzer.py): `progress_by_group(..., pending_limit=12)`; giao diện giữ 12, `None` = liệt kê đầy đủ.
- [ontology_evidence_service.py](../backend/app/services/ontology_evidence_service.py): thêm hai accessor chỉ đọc `graph`, `course_subjects`.

## 6. Áp dụng kết quả vào kế hoạch

Công cụ không sửa kế hoạch. Chatbot tạo thao tác phản hồi rồi gọi pipeline có sẵn (re-planning có kiểm tra bằng `StandardValidator`):

| Ý định | Thao tác `FeedbackOperation` | Hàm hỗ trợ |
|---|---|---|
| Thay môn | `{"kind":"replace","course_code":A,"replacement_course_code":B}` | `SubstituteResult.replace_operation(B)` (chỉ nhận B nằm trong `candidates`) |
| Học vượt | `change_goal` = `accelerated` và `add` từng môn | `AccelerationResult.operations(codes=None)` |
| Bỏ / thêm môn | `remove` / `add` | dựng trực tiếp |

Luồng: `FeedbackRequest(action="modify", operations=...)` → `AgentPipeline.replan_from_feedback` → `normalize_feedback` → `run_planning_flow` (Eligibility → Generation → Validation → Risk → Ranking → Explanation). Chỉ kế hoạch `status="valid"` được hiển thị.

## 7. Bằng chứng và truy vết

| Query ID | File | Dùng ở |
|---|---|---|
| `Q_QA_DEPENDENTS_02` | `edge_evidence.rq` | IMPACT (cạnh tiên quyết) |
| `Q_QA_DEPENDENTS_03` | `program_membership.rq` | IMPACT, GRAD_GAP, SUBSTITUTE, ACCELERATE (môn thuộc khung) |
| `Q_QA_COURSE_TEXT_01` | `course_text.rq` | COURSE_INFO (tên, mô tả, CLO) |
| `Q_QA_GRADGAP_01` | `program_requirements.rq` | GRAD_GAP (yêu cầu CTĐT) |
| `Q_PREREQ_01/02`, `Q_COREQ_01/02`, `Q_SEMESTER_01`, `Q_CREDIT_01` | `knowledge/queries/*.rq` | có sẵn, dùng trong COURSE_INFO, SUBSTITUTE, ACCELERATE |

Mỗi kết quả mang `OntologyFactEvidence` (`ontology_version`, `query_id`, `query_version`, `query_text`, `triples`, `evidence_id` xác định: cùng đầu vào cho cùng id). Quy tắc nằm trong code chứ không có triple (chuỗi tiếng Anh, môn tương đương, quy tắc lọc của engine) được ghi ở `rule_sources`.

## 8. Giới hạn và quyết định thiết kế

- Tiên quyết = phải đạt **tất cả** (đã xác nhận với chủ dự án).
- Song hành chỉ ảnh hưởng trực tiếp, không lan truyền.
- "Môn đã đạt" lấy từ `student.passed_courses` (không xét điểm chi tiết).
- Mirror Beam Search trong `accelerate._plan` bám `capabilities/generation.py` (seed 42); nếu generation đổi, cần cập nhật theo.
- Dữ liệu tiến độ sinh viên không nằm trong ontology (file JSON/CSV), nên bằng chứng phía sinh viên là `student_inputs_hash`, không phải triple.
- Phân tích rủi ro chưa nối vào ACCELERATE/SUBSTITUTE (làm khi áp dụng kế hoạch qua pipeline).
- Viết tắt và gõ sai: xem `EntityLinker` (mục 3A); bảng bí danh đang chờ cố vấn duyệt. Luật ý định là từ khóa nên câu rất lạ sẽ rơi về `UNKNOWN` hoặc LLM parser (đã biết: "học xong X thì làm được gì", "thay X bằng môn nào cùng nhóm" — chỉnh trên tập dev).
- Tốc độ (đo trên dữ liệu thật): nạp engine ~20 s một lần; mỗi lời gọi công cụ 0,1 đến 0,4 s.

## 9. Kiểm thử

| File | Nội dung chính |
|---|---|
| [test_qa_impact.py](../backend/tests/test_qa_impact.py) | IMPACT khớp `_dependency_sides` của engine cho mọi môn của 4 CTĐT; môn đã đạt; bằng chứng; fail-closed |
| [test_qa_course_info.py](../backend/tests/test_qa_course_info.py) | 6 mục + evidence, ghi bằng `TrainingOfficeService` rồi đọc lại; mục thiếu; theo CTĐT |
| [test_qa_planning_tools.py](../backend/tests/test_qa_planning_tools.py) | GRAD_GAP khớp trang tiến độ và không bị cắt (4 CTĐT), nợ/bị chặn, bằng chứng; SUBSTITUTE: bắt buộc/không thuộc CTĐT/đã đạt/nhóm đã đủ/ứng viên cùng nhóm, hợp lệ theo engine, mọi môn trong nhóm là ứng viên hoặc bị loại có lý do; ACCELERATE: ứng viên chỉ là môn kỳ sau, trần tín chỉ, thao tác đúng schema phản hồi, tính xác định |
| [test_qa_understanding_why_plan.py](../backend/tests/test_qa_understanding_why_plan.py) | chuẩn hoá, EntityLinker (mã, tên, mơ hồ, ưu tiên CTĐT), ý định và tham số, ngữ cảnh "môn đó", LLM parser (chỉ gọi khi luật yếu, chống bịa, fallback), router trên ontology thật, WHY_PLAN trên run thật của pipeline (nguyên văn claim, fail-closed khi sửa băm/phiên bản/thiếu dữ liệu, đọc từ `AgentRunStore`) |
| [test_qa_constraints.py](../backend/tests/test_qa_constraints.py) | `check_selection` bắt từng loại vi phạm (kỳ khuyến nghị, tín chỉ > 27, tiên quyết, song hành); SUBSTITUTE không đề xuất môn kỳ sau hoặc vượt trần; ACCELERATE tôn trọng trần và `operations`; kiểm tra vét cạn bằng bộ đọc độc lập |
| [test_qa_answer.py](../backend/tests/test_qa_answer.py) | verifier bắt mã/tín chỉ không có bằng chứng; mọi dữ kiện có bằng chứng; vi phạm → từ chối; tín chỉ theo quy tắc code (QPAD011 = 3, SOT301 = 1); ngoài phạm vi; môn không tồn tại/mơ hồ → hỏi lại; "môn đó" |
| [test_qa_advisor.py](../backend/tests/test_qa_advisor.py) | `StudentLinker` (mã, họ tên có/không dấu, tên gọi, danh sách, lớp, cả lớp, trùng tên, ngoài phạm vi, số thường không phải mã), che tên trong câu hỏi, ý định FAILED_COURSES (và không lấn câu IMPACT/GRAD_GAP cũ), `find_failed_courses` (nợ/đã học lại/môn bị chặn), câu trả lời một em và nhiều em qua bộ kiểm tra, mã sinh viên trong bộ kiểm tra, lỗi "Chưa đạt" của `ProgressRiskAnalyzer` |
| [test_qa_api.py](../backend/tests/test_qa_api.py) (integration) | trả lời có bằng chứng + log băm; kiểm tra đầu vào và vai trò; sinh viên không hỏi được hồ sơ người khác; nhiều lượt + reset; lập kế hoạch rồi "Vì sao?", hỏi môn không có trong kế hoạch; khung chat ở trang sinh viên và cố vấn; cố vấn: môn rớt rồi hỏi tiếp "sinh viên đó", không nêu sinh viên thì hỏi lại, sinh viên lớp khác bị từ chối (không lộ tên trong câu trả lời và nhật ký), lập kế hoạch 3 em, tóm tắt cả lớp và giới hạn, reset |
| [test_plain_reasons.py](../backend/tests/test_plain_reasons.py) | câu lý do dễ hiểu cho mọi luật (không lộ mã luật), lý do của engine kèm dữ kiện, `build_course_space` ghi `reason_text`/`blocking_courses`, chatbot "vì sao môn B chưa được đề xuất" (tiên quyết, đã đạt, đủ điều kiện nhưng không có trong kế hoạch), cách gọi "sinh viên" khi cố vấn hỏi, lời giải thích kế hoạch không in điểm số |
| [test_course_description_outcomes.py](../backend/tests/test_course_description_outcomes.py) | lưu/đọc mô tả và CLO, API, kiểm tra đầu vào |

Chạy: `python -m pytest backend/tests/test_qa_impact.py backend/tests/test_qa_course_info.py backend/tests/test_qa_planning_tools.py`.

## 10. Việc còn lại

1. Cố vấn duyệt bộ câu hỏi và bảng bí danh, rồi đóng băng (`MANIFEST.frozen`).
2. `PLAN_REFINE/PLAN_CONFIRM` trong chat (hiện chat lập kế hoạch và giải thích; sửa/chốt kế hoạch vẫn ở trang Kế hoạch).
3. Tùy chọn: LLM diễn đạt lại câu trả lời, vẫn qua `verify_text`.
4. Baseline LLM thuần/RAG và script chạy benchmark end-to-end trên tập test.
