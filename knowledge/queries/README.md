# Truy vấn ontology

`prerequisites.rq`: Q_PREREQ_01, truy xuất quan hệ `hasPrerequisiteCourse`. Subject được truyền qua initBindings; mã người dùng không được ghép vào câu SPARQL.

OntologyEvidenceService giữ graph riêng từ nội dung RDF/XML đã đọc. Phiên bản ontology là SHA-256 bytes nguồn; query_version là SHA-256 nội dung query. Không đồng nhất tên file v23 với content version.

Kết quả trả OntologyFactEvidence, không phải kết luận validity. Môn không tồn tại/không rõ mã hoặc version không khớp gây lỗi. Query không có quan hệ trả kết quả rỗng cho môn tồn tại; đây chỉ là sự vắng mặt trong snapshot, không chứng minh ontology đầy đủ.

Rule PREREQ_COMPLETED_01 nằm trong backend/app/validation/prerequisite_rule.py, phiên bản integrity-prerequisite-v2. Rule đối chiếu completed_courses, trả EvidenceRecord có liên kết fact, query, triple và KnowledgeVersion. Chưa là Standard Validator cho toàn kế hoạch; chưa kết nối API hiện tại.

Bên gọi phải lưu cả fact và kết luận rule để giữ query_version và đầy đủ provenance. Kiểm thử: python -m pytest backend/tests/test_ontology_evidence.py.

## Tiên quyết / song hành theo CTĐT

Tiên quyết và song hành có thể được ghi đè cho riêng một CTĐT (môn X cần tiên quyết ở CTĐT A nhưng không cần ở CTĐT B). Mô hình: `TrainingProgram` → `hasProgramCourse` → `ProgramCourse_<CTĐT>_<môn>` với `ofCourse`, `prerequisiteMode` / `corequisiteMode` (`none` = bỏ trong CTĐT này, `custom` = danh sách riêng) và `programPrerequisite` / `programCorequisite`. Môn không có nút này dùng quan hệ chung trong danh mục (`hasPrerequisiteCourse`, `corequisiteWith`), quan hệ chung không bị sửa.

`program_prerequisites.rq` (Q_PREREQ_02) và `program_corequisites.rq` (Q_COREQ_02) bind `?program` và `?course`. Khi validator có `knowledge.program_id` và CTĐT có ghi đè, evidence lấy từ hai truy vấn này (triple gồm nút ghi đè và mode); không có ghi đè thì dùng Q_PREREQ_01 / Q_COREQ_01, evidence_id giữ nguyên như trước.

Q_COURSE_01 (course_exists.rq) tra mã môn; Q_CREDIT_01 (course_credit.rq) tra tín chỉ qua hasCredit/credit. Môn không tồn tại có fact kết quả rỗng; catalog thiếu/mâu thuẫn tín chỉ gây lỗi nguồn.

## Khung CTĐT (`curriculum/`)

Truy vấn cho khung CTĐT do Phòng Đào tạo nhập: `TrainingProgram` → `CurriculumSection` (khối I.1–I.4, II.1–II.3; II.2 có phần theo chuyên ngành qua `forSpecialization`) → `hasRequiredCourse` / `hasElectiveCourse`, X tự chọn (`electiveRequirement` + `electiveRequirementUnit` = `credits` | `courses`), và `Curriculum_<mã>` → `ProgramSemester` (học kỳ khuyến nghị). Khối I.4 có `countsTowardTotal = false`.

- `view_*.rq` (Q_CURR_VIEW_01–05): danh sách CTĐT; khối kiến thức, học phần, học kỳ, tiên quyết/song hành áp dụng (`view_program_relations.rq`) của một CTĐT (`?program` truyền qua initBindings).
- `check_*.rq` (Q_CURR_CHECK_01–11): mỗi dòng kết quả là một vi phạm, 0 dòng = ổn. Kiểm tra: học phần lặp trong CTĐT; khối/chuyên ngành/cờ tính tổng; phần trùng; tín chỉ của phần; X tự chọn; xếp học kỳ; học kỳ bắt đầu của nhóm; tổng theo học kỳ; tổng CTĐT (phần chung + chuyên ngành lớn nhất); học phần đã lưu trữ (cảnh báo); cấu trúc nút tiên quyết/song hành riêng.
- Thông tin chung của CTĐT (mục I văn bản CTĐT) nằm trên nút `TrainingProgram`: `managedByUnit` (Unit cấp khoa/trường), `forMajor` (Major), `programNameEn`, `majorCode`, `studyLevel` (Đại học | Sau đại học), `studyMode` (Chính quy | Vừa làm vừa học), `trainingDuration` (năm), `teachingLanguage`, `degreeName`, `degreeNameEn`, `lastUpdated` (YYYY-MM). Xem bằng `view_program_info.rq` (Q_CURR_VIEW_06); `check_program_info.rq` (Q_CURR_CHECK_13, cảnh báo) báo CTĐT có khung riêng còn thiếu/sai các mục này.
- Chuyên ngành của CTĐT: `TrainingProgram hasProgramSpecialization Specialization` (chọn khi tạo/sửa CTĐT, trong các chuyên ngành của ngành `Major hasSpecialization`, hoặc tạo mới và gắn vào ngành). Khối II.2 chỉ có phần theo các chuyên ngành này; `check_program_specializations.rq` (Q_CURR_CHECK_14) báo chuyên ngành không thuộc ngành hoặc phần khung dùng chuyên ngành chưa chọn.
- Q_CURR_CHECK_12: `program_prerequisite_edges.rq` lấy cạnh tiên quyết (riêng của CTĐT + danh mục), `curriculum_sparql.prerequisite_cycles` dò vòng lặp đi qua một môn được ghi đè.
- CTĐT cũ dùng khung chung `Curriculum_IT` (Semester1..8) nằm ngoài phạm vi các kiểm tra.
- Tín chỉ trong khung: môn ontology ghi `credit = 0` (GDTC, GDQP-AN, Nhập môn ngành) mang `programCredit` (ghi khi lưu khung; `credit` giữ 0, không dùng cho GPA/tích lũy). Các truy vấn tính tổng dùng `COALESCE(programCredit, credit)`.

Chạy trên ontology hiện hành (chỉ đọc; mã thoát 1 nếu có vi phạm mức error):

```
python scripts/check_curriculum_ontology.py
python scripts/check_curriculum_ontology.py --program <mã CTĐT>
python scripts/check_curriculum_ontology.py --json
```

Kiểm thử: `python -m pytest backend/tests/test_curriculum_sparql.py` (mỗi truy vấn kiểm tra được thử với một kiểu dữ liệu hỏng tương ứng).
