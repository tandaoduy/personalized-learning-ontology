# Hệ thống AI Agent hỗ trợ xây dựng kế hoạch học tập cá nhân hóa dựa trên ontology chương trình đào tạo và hồ sơ sinh viên

Hệ thống web Flask hỗ trợ sinh viên, cố vấn học tập và Phòng Đào tạo theo dõi kết quả học tập, phân tích tiến độ và lập kế hoạch học phần cho học kỳ kế tiếp. Quy tắc học vụ lấy từ ontology RDF/OWL và các luật xác định (deterministic). **Hệ thống không dùng mô hình ngôn ngữ lớn (LLM) hay mô hình học máy để ra quyết định.** Đây là Agent theo hướng **trí tuệ nhân tạo ký hiệu** (symbolic AI): tri thức, luật và thuật toán tìm kiếm được khai báo tường minh, không học từ dữ liệu.

### Hệ thống dùng gì để quyết định

| Câu hỏi cần trả lời | Kỹ thuật sử dụng |
|---|---|
| Chương trình đào tạo quy định gì? | **Ontology RDF/OWL** lưu học phần và quan hệ giữa chúng; đọc bằng **RDFLib** và **SPARQL** |
| Sinh viên được học những học phần nào? | **Luật điều kiện**: tiên quyết, học kỳ mở, CTĐT, lịch sử học |
| Nên ghép các học phần nào với nhau? | **Beam Search** kết hợp điểm ưu tiên heuristic |
| Phương án có đúng quy chế không? | **Bộ kiểm tra 11 ràng buộc** (`StandardValidator`) |
| Phương án rủi ro đến mức nào? | **Công thức tổng có trọng số**: tải tín chỉ, học lại, tiến độ |
| Đề xuất phương án nào? | **Xếp hạng đa tiêu chí** (6 tiêu chí) và **khoảng cách Jaccard** để các phương án khác nhau |
| Giải thích thế nào? | **Câu mẫu tiếng Việt** điền dữ liệu từ bằng chứng, không sinh văn bản tự do |
| Các bước chạy theo thứ tự nào? | **Máy trạng thái hữu hạn** điều phối, không tự lập kế hoạch bằng LLM |

Ontology được dùng để lưu trữ và truy vấn tri thức. Hệ thống không chạy bộ suy diễn OWL (như HermiT hay Pellet); việc suy luận điều kiện học do luật viết bằng Python thực hiện.

Ví dụ với học phần B có tiên quyết là A: hệ thống truy vấn ontology để biết `B` cần `A`, đối chiếu lịch sử học của sinh viên, rồi loại `B` nếu chưa đạt `A`. Cùng dữ liệu đầu vào và cùng phiên bản tri thức thì kết quả kiểm tra luôn giống nhau, và truy được về bằng chứng.

**Vì sao chọn cách này:** quyết định học vụ cần chính xác, giải thích được và kiểm chứng được. Đổi lại, hệ thống không hiểu câu hỏi bằng ngôn ngữ tự nhiên và không tự cải thiện từ phản hồi.

## Mục lục

1. [Tính năng](#1-tính-năng)
2. [Kiến trúc hệ thống](#2-kiến-trúc-hệ-thống)
3. [Các mô hình Agent sử dụng](#3-các-mô-hình-agent-sử-dụng)
4. [Công thức tính toán](#4-công-thức-tính-toán)
5. [Kiểm tra ràng buộc](#5-kiểm-tra-ràng-buộc)
6. [Cấu trúc thư mục](#6-cấu-trúc-thư-mục)
7. [Cài đặt và chạy](#7-cài-đặt-và-chạy)
8. [Kiểm thử, benchmark và dữ liệu](#8-kiểm-thử-benchmark-và-dữ-liệu)
9. [Giới hạn hiện tại](#9-giới-hạn-hiện-tại)

## 1. Tính năng

| Vai trò | Chức năng chính |
|---|---|
| Sinh viên | Xem hồ sơ, lịch sử học phần, GPA, tiến độ; nhận kế hoạch học tập; phản hồi, điều chỉnh và xác nhận phương án |
| Cố vấn học tập | Theo dõi sinh viên thuộc lớp được phân công, phân tích nguy cơ, mô phỏng kịch bản, ghi nhận tư vấn, báo cáo |
| Phòng Đào tạo | Quản lý học phần và quan hệ học phần trong ontology, chương trình đào tạo, lớp hành chính, phân công cố vấn |
| Quản trị viên | Quản lý tài khoản và lớp hành chính |

## 2. Kiến trúc hệ thống

```text
Giao diện web (Jinja, Tailwind, DaisyUI, Alpine.js, HTMX, Chart.js)
                              │
                       Flask Routes / API
                              │
        ┌─────────────────────┴──────────────────────┐
        │                                            │
  AgentPipeline + AgentOrchestrator        Luồng gợi ý trực tiếp
  (/api/agent/*)                           (/api/recommendations)
        │                                            │
        └──────────── Capabilities / Services ───────┘
                              │
     Ontology RDF (RDFLib, SPARQL)   +   Hồ sơ sinh viên (JSON/CSV)
```

Hai luồng dùng chung bộ máy `RecommendationEngine` (lọc học phần và Beam Search). Luồng Agent bổ sung: quản lý trạng thái, kiểm tra ràng buộc toàn phương án, đánh giá rủi ro, xếp hạng đa tiêu chí, giải thích có bằng chứng, phản hồi và xác nhận.

### 2.1. Nguồn tri thức và dữ liệu

| Nguồn | Nội dung | Tệp |
|---|---|---|
| Ontology chương trình đào tạo | Học phần, tín chỉ, tiên quyết, song hành, học kỳ mở, ngành, chuyên ngành, khung CTĐT | `knowledge/ontology/ontology_v23.rdf` (nguồn OWL: `TrainingProgramOntology_v23.owl`) |
| Truy vấn SPARQL | Truy vấn có định danh để tạo bằng chứng | `knowledge/queries/*.rq` |
| Luật và trọng số | Cấu hình rủi ro, xếp hạng, đa dạng | `knowledge/rules/ranking_pdf3_v1.json` |
| Hồ sơ sinh viên | Lịch sử học phần, GPA, chuyên ngành, mục tiêu | `data/DanhSachSinhVien.json` |

Nguyên tắc: không tự suy diễn mã học phần, tín chỉ hay quan hệ tiên quyết. Mỗi kết quả của Agent gắn với phiên bản ontology, phiên bản luật, hash hồ sơ sinh viên và bằng chứng.

## 3. Các mô hình Agent sử dụng

### 3.1. Loại Agent

Đây là **một Agent đơn, hướng mục tiêu**, điều phối theo **capability** (năng lực có hợp đồng vào/ra rõ ràng) bằng **máy trạng thái hữu hạn**, có con người phê duyệt ở bước cuối (human-in-the-loop).

| Mô hình / kỹ thuật | Vai trò | Vị trí trong mã |
|---|---|---|
| Máy trạng thái hữu hạn (FSM) | Điều phối, kiểm soát chuyển trạng thái, ngân sách, thời hạn | `backend/app/agent/orchestrator.py` |
| Truy vấn tri thức ontology (RDF + SPARQL) | Truy xuất tri thức và bằng chứng | `services/ontology_evidence_service.py` |
| Hệ luật (rule-based) | Lọc điều kiện học và kiểm tra ràng buộc | `services/recommendation/eligibility.py`, `validation/` |
| Beam Search heuristic | Sinh phương án ứng viên | `services/recommendation/candidate_generation.py` |
| Chấm điểm rủi ro tuyến tính có trọng số | Đánh giá rủi ro, độ an toàn | `services/plan_risk_service.py` |
| Xếp hạng đa tiêu chí (tổng có trọng số) | Ba chiến lược Safe / Balanced / Accelerated | `services/plan_ranking_service.py` |
| Khoảng cách Jaccard | Đảm bảo các phương án đủ khác nhau | `services/plan_ranking_service.py` |
| Sinh giải thích theo mẫu | Giải thích tiếng Việt gắn bằng chứng | `services/grounded_explanation_service.py` |

Đường dẫn trong bảng tính từ `backend/app/` (trừ dòng đầu).

### 3.2. Các capability theo thứ tự thực thi

| # | Capability | Đầu vào → Đầu ra |
|---|---|---|
| 1 | `load_student_context` | Mã sinh viên → ảnh chụp hồ sơ (kèm hash) |
| 2 | `load_knowledge_context` | Hồ sơ → ảnh chụp tri thức, danh mục học phần, phiên bản |
| 3 | `build_course_space` | Hồ sơ + tri thức → học phần đủ điều kiện / không đủ điều kiện kèm lý do |
| 4 | `generate_candidates` | Không gian học phần → tối đa 3 phương án (Beam Search) |
| 5 | `validate_candidates` | Phương án → hợp lệ / vi phạm kèm bằng chứng |
| 6 | `assess_plan_risk` | Phương án hợp lệ → điểm rủi ro, độ an toàn |
| 7 | `rank_valid_plans` | Phương án + rủi ro → phương án được chọn theo chiến lược |
| 8 | `explain_plans` | Xếp hạng + bằng chứng → giải thích |
| 9 | `normalize_feedback` | Phản hồi người dùng → yêu cầu điều chỉnh |
| 10 | `confirm` | Phương án được chọn → kiểm tra lại lần cuối rồi xác nhận |

### 3.3. Máy trạng thái

```text
received → loading_context → loading_knowledge → building_course_space
         → generating → validating → assessing_risk → ranking → explaining
         → awaiting_feedback ─┬─ xác nhận  → final_validating → confirmed
                              └─ điều chỉnh → replanning → (vòng lập kế hoạch mới)

Trạng thái dừng khác: no_plan_found, needs_data, failed
```

Chỉ phương án `valid` mới được đánh giá rủi ro, xếp hạng và hiển thị.

### 3.4. Ngân sách và an toàn

| Tham số | Giá trị mặc định |
|---|---|
| Số vòng lập kế hoạch tối đa | 3 |
| Số lần thử phương án tối đa | 60 |
| Số trạng thái mở rộng tối đa | 5000 |
| Thời gian hoạt động tối đa | 120 giây |
| Số lần thử lại một capability | 2 |
| Seed | 42 |

Thời hạn của từng lời gọi không vượt quá thời hạn còn lại của cả lượt chạy. Orchestrator từ chối kết quả sai ngữ cảnh, sai phiên bản tri thức, sai hash đầu vào hoặc quá hạn.

## 4. Công thức tính toán

### 4.1. Điểm ưu tiên của học phần

```text
P(c) = Tier(c) + H(c) + S(c)

H(c) = w_debt · debt(c) + w_link · link(c) + w_delay · delay(c)
```

| Thành phần | Định nghĩa | Trọng số |
|---|---|---|
| `debt` | 1 nếu là học phần học lại, ngược lại 0 | `w_debt = 1000` |
| `link` | Số học phần phụ thuộc | `w_link = 20` |
| `delay` | `max(0, kỳ_hiện_tại − kỳ_khuyến_nghị)`, chỉ tính cho học phần bắt buộc | `w_delay = 50` |
| `S` | 500 nếu mở đúng loại kỳ; 100 nếu mở mọi kỳ; 0 nếu khác | — |

| Tier (xét lần lượt từ trên xuống) | Điểm |
|---|---|
| Học lại | 60000 |
| Bắt buộc và mở khóa chuỗi (chỉ ở chế độ ưu tiên trả nợ) | 35000 |
| Bắt buộc, trễ kỳ | 30000 |
| Bắt buộc, đúng kỳ | 20000 |
| Bắt buộc, học trước | 10000 |
| Tự chọn theo nhóm CTĐT đã đến hạn | 30000 (trễ) hoặc 20000 (đúng kỳ) |
| Còn lại | 0 |

Ở chế độ ưu tiên trả nợ: `w_debt × 3`, `w_link × 2`, `w_delay × 2`.

> **Lưu ý:** mã hiện tại chưa nạp dữ liệu cho `dependency_count`, nên `link(c) = 0` khi chạy thật. Vì vậy `w_link` chưa có tác dụng và mức "mở khóa chuỗi" chưa được kích hoạt. Tiêu chí `unlock` ở bước xếp hạng (mục 4.4) được tính riêng và không bị ảnh hưởng.

### 4.2. Beam Search

- Độ rộng chùm: `B = 8`. Luồng Agent xét 24 ứng viên đầu danh sách và chạy 3 lần với seed 42, 43, 44.
- Mỗi bước thêm một học phần (hoặc cả nhóm song hành) vào trạng thái.
- Trạng thái bị loại nếu vượt trần tín chỉ hoặc vượt hạn ngạch tự chọn.
- Các trạng thái được so sánh theo thứ tự từ điển:

```text
key = (Σ P(c), số hạn ngạch tự chọn được lấp, tổng tín chỉ, số ngẫu nhiên phá hòa)
```

- Để tạo phương án khác nhau, khi seed khác 0 mỗi học phần có điểm dưới 10000 được cộng nhiễu ngẫu nhiên trong khoảng `[0, 5000]`.
- Với mục tiêu đúng tiến độ, trần là trần đăng ký của quy chế. Với mục tiêu học vượt, trần là `min(27, tín_chỉ_mục_tiêu)`.

Cấu hình đăng ký: tối thiểu 10, tối đa 27 tín chỉ. Hạn ngạch tự chọn của khung chung: đại cương 1, thể chất 2, cơ sở ngành 1, chuyên ngành 3 (đơn vị: học phần). Sinh viên có khung CTĐT riêng dùng yêu cầu của từng nhóm tự chọn trong khung đó.

### 4.3. Rủi ro và độ an toàn của phương án

```text
Risk   = 0.40 · load + 0.30 · retake + 0.30 · academic
Safety = 1 − Risk

load     = (T − L) / (U − L)          T: tổng tín chỉ, L: tối thiểu hiệu lực, U: tối đa
retake   = số học phần học lại / số học phần trong phương án
academic = 0 (normal) | 0.5 (mild_warning) | 1 (academic_warning)
```

Nếu `U = L` thì `load = 0`.

| Mức rủi ro | Điều kiện |
|---|---|
| `low` | `Risk ≤ 1/3` |
| `medium` | `1/3 < Risk ≤ 2/3` |
| `high` | `Risk > 2/3` |

`academic` là giá trị thay thế cho mục đích nghiên cứu, suy ra từ `ProgressRiskAnalyzer` (mục 4.6), **không phải cảnh báo học vụ chính thức**.

### 4.4. Sáu tiêu chí xếp hạng

| Tiêu chí | Công thức |
|---|---|
| `goal_fit` | Trung bình có trọng số của: mức hợp mục tiêu, tỷ lệ học phần mong muốn được chọn, tỷ lệ tránh được học phần không muốn |
| `mandatory` | Tổng tín chỉ học phần bắt buộc trong phương án |
| `unlock` | Số học phần chưa học có ít nhất một điều kiện (tiên quyết hoặc song hành) được phương án đáp ứng |
| `credit_fit` | `max(0, 1 − \|T − T_mục_tiêu\| / max(T_mục_tiêu − L, U − T_mục_tiêu, 1))` |
| `workload` | Cùng công thức `credit_fit`, với mốc tham chiếu 15 tín chỉ |
| `safety` | `1 − Risk` |

Mức hợp mục tiêu (`n` là kỳ hiện tại): mục tiêu đúng tiến độ là tỷ lệ học phần có kỳ khuyến nghị `≤ n+1`; mục tiêu học vượt là tỷ lệ học phần có kỳ khuyến nghị `> n`.

Hai tiêu chí dạng đếm (`mandatory`, `unlock`) được chuẩn hóa min-max trên tập phương án:

```text
x' = (x − min) / (max − min)          (x' = 1 nếu max = min)
```

### 4.5. Điểm chiến lược và đa dạng phương án

```text
Score_s(p) = Σ w_s,i · x'_i(p)        s ∈ {safe, balanced, accelerated}
```

| Tiêu chí | Safe | Balanced | Accelerated |
|---|---|---|---|
| `goal_fit` | 0.15 | 0.20 | 0.20 |
| `mandatory` | 0.20 | 0.20 | 0.15 |
| `unlock` | 0.10 | 0.15 | 0.30 |
| `credit_fit` | 0.15 | 0.20 | 0.15 |
| `workload` | 0.15 | 0.15 | 0.10 |
| `safety` | 0.25 | 0.10 | 0.10 |

Chọn lần lượt theo thứ tự Safe, Balanced, Accelerated. Một phương án chỉ được nhận nếu đủ khác mọi phương án đã chọn:

```text
d(A, B) = 1 − |A ∩ B| / |A ∪ B|  ≥  0.30
```

Tối đa 3 phương án. Phương án đề xuất là phương án có điểm Balanced cao nhất trong số đã chọn. Các trọng số này **chưa được hiệu chỉnh bằng thực nghiệm**.

### 4.6. Đánh giá tiến độ học tập

| Kết quả | Điều kiện (xét theo thứ tự) | Mức |
|---|---|---|
| `BEHIND_SCHEDULE` | Không còn kỳ trong kế hoạch, tín chỉ còn lại vượt `số_kỳ_còn_lại × tải_một_kỳ`, hoặc chuỗi tiên quyết còn lại dài hơn số kỳ còn lại | HIGH |
| `AT_RISK` | Có học phần bắt buộc bị chặn bởi học phần rớt, hoặc từ kỳ 3 có ≥ 2 học phần nợ | MEDIUM |
| `ON_TRACK` | Các trường hợp còn lại | LOW |

Tải một kỳ là số tín chỉ lớn nhất của một học kỳ trong CTĐT, không dùng mốc cố định.

### 4.7. Điểm độ khó của kế hoạch (luồng gợi ý trực tiếp)

```text
Difficulty = min(100, tải_tín_chỉ + độ_khó_học_phần + học_lại + áp_lực_tiên_quyết + tương_thích)
```

| Thành phần | Tối đa | Cách tính |
|---|---|---|
| Tải tín chỉ | 25 | ≤12: 5; ≤15: 12; ≤18: 18; ≤21: 22; còn lại: 25 |
| Độ khó học phần | 25 | Độ khó trung bình theo tín chỉ (thang 5) `/ 5 × 25` |
| Học lại | 20 | 8 điểm cho mỗi học phần học lại |
| Áp lực tiên quyết | 15 | Theo số học phần phụ thuộc: ≥5: 5; ≥3: 3; ≥1: 1 |
| Tương thích sinh viên | 15 | Theo GPA thang 10, cộng thêm khi tổng tín chỉ ≥19 hoặc có ≥2 học phần rớt |

Phân mức: ≤25 Dễ; ≤45 Khá nhẹ; ≤65 Trung bình; ≤80 Khó; còn lại Rất khó. Giờ tự học ước tính mỗi tuần: `[1.5 × T, 2.5 × T]`.

## 5. Kiểm tra ràng buộc

`StandardValidator` (phiên bản `standard-academic-v3`) kiểm tra 11 ràng buộc:

| Ràng buộc | Ý nghĩa |
|---|---|
| `course_existence` | Học phần tồn tại trong ontology |
| `catalog_credit_match` | Tín chỉ khớp danh mục |
| `duplicate_course` | Không trùng học phần trong phương án |
| `completed_course_retake` | Không học lại học phần đã đạt |
| `prior_study` | Không chứa học phần đã hoàn thành trong lịch sử |
| `prerequisite` | Đáp ứng tiên quyết |
| `corequisite` | Song hành được đăng ký cùng hoặc đã học |
| `curriculum_membership` | Thuộc CTĐT của sinh viên |
| `semester_offering` | Được mở trong kỳ đích |
| `credit_limit` | Tổng tín chỉ trong khoảng cho phép |
| `elective_quota` | Không vượt hạn ngạch tự chọn |

Ngoại lệ tín chỉ tối thiểu: nếu toàn bộ học phần còn đủ điều kiện cộng lại vẫn dưới mức tối thiểu, phương án đăng ký hết số đó được chấp nhận.

## 6. Cấu trúc thư mục

```text
personalized-learning-ontology/
├── backend/
│   ├── app/
│   │   ├── app.py              Khởi tạo Flask, phân quyền
│   │   ├── config.py           Cấu hình
│   │   ├── agent/              Orchestrator, pipeline, trace
│   │   ├── capabilities/       Các năng lực của Agent
│   │   ├── schemas/            Hợp đồng dữ liệu Pydantic
│   │   ├── validation/         StandardValidator
│   │   │   └── rules/          Từng luật kiểm tra
│   │   ├── services/           Ontology, rủi ro, xếp hạng, giải thích, dữ liệu
│   │   │   └── recommendation/ Lọc học phần, Beam Search, khung CTĐT
│   │   ├── models/             Mô hình sinh viên và gợi ý
│   │   ├── routes/             API và trang theo vai trò
│   │   ├── templates/          Giao diện Jinja
│   │   └── static/             CSS, JavaScript, thư viện vendor
│   └── tests/                  Kiểm thử pytest
├── knowledge/
│   ├── ontology/               RDF/OWL
│   ├── queries/                Truy vấn SPARQL
│   ├── rules/                  Cấu hình luật và trọng số
│   └── source_manifest.json    Khai báo nguồn tri thức
├── data/                       Dữ liệu demo
├── experiments/                Benchmark và thực nghiệm
├── benchmark_results/          Kết quả thực nghiệm
├── artifacts/                  Lượt chạy Agent và báo cáo sinh ra
├── scripts/                    Tiện ích
├── frontend/                   Mã nguồn CSS và công cụ build
├── docs/                       Tài liệu thiết kế và đặc tả
├── legacy/                     Mã tham khảo cũ
├── Dockerfile
└── run_app.py                  Điểm khởi động
```

## 7. Cài đặt và chạy

### Công nghệ

- **Backend:** Python (CI và Docker dùng 3.14), Flask 3, RDFLib 7, Pydantic 2.
- **Frontend:** Node.js (Docker dùng 22), Tailwind CSS, DaisyUI, Alpine.js, HTMX, Chart.js.

### Lệnh cài đặt

Cần cài sẵn Python, Node.js và Git. Chạy các lệnh sau trong PowerShell tại thư mục gốc của dự án.

```powershell
# 1. Tạo và kích hoạt môi trường ảo
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Cài thư viện Python
python -m pip install --upgrade pip
python -m pip install -r requirements.txt

# 3. Cài thư viện giao diện và build CSS
npm install
npm run build:ui

# 4. Chạy ứng dụng
python run_app.py
```

Nếu PowerShell chặn lệnh kích hoạt môi trường ảo, chạy lệnh sau rồi kích hoạt lại (chỉ có hiệu lực trong cửa sổ đang mở):

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Trên macOS hoặc Linux, thay lệnh kích hoạt bằng `source .venv/bin/activate`.

Mở <http://localhost:5000>. Kiểm tra nhanh bằng `GET /api/health`. Các lệnh đều chạy từ thư mục gốc. Với Flask CLI: `python -m flask --app backend.app.app:app run`. Điểm WSGI: `backend.app.app:app`.

Chạy chính thức:

```powershell
$env:APP_ENV = "production"
$env:SECRET_KEY = "thay-bang-chuoi-ngau-nhien-dai-va-bao-mat"
python run_app.py
```

Cấu hình nằm tại [`backend/app/config.py`](backend/app/config.py). Triển khai Docker: xem [hướng dẫn triển khai](docs/DEPLOYMENT.md).

### Tài khoản chạy thử

| Vai trò | Tên đăng nhập | Mật khẩu | Trang sau đăng nhập |
|---|---|---|---|
| Sinh viên | `SV202` | `Demo@12345` | `/student` |
| Sinh viên | `SV365` | `Demo@12345` | `/student` |
| Cố vấn học tập | `CV001` | `Demo@12345` | `/advisor` |
| Phòng Đào tạo | `phongdaotao` | `Demo@12345` | `/training-office` |
| Quản trị viên | `admin` | `admin@123` | `/admin` |

> Các tài khoản này chỉ dành cho demo và phát triển. Phải đổi mật khẩu hoặc khóa tài khoản trước khi triển khai thật.

## 8. Kiểm thử, benchmark và dữ liệu

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
python -m pytest --cov=backend.app.services --cov-report=term-missing
python scripts/run_full_regression.py
```

`run_full_regression.py` chạy cả test `integration` và lưu báo cáo tại `artifacts/full_regression/<UTC timestamp>/REPORT.md`. `experiments/run_benchmark.py` là báo cáo benchmark lịch sử, không phải kết quả hồi quy hiện hành.

Tái lập benchmark thuật toán:

```powershell
python experiments/benchmark_algorithms.py --limit 0 --output benchmark_results/benchmark_results_all.csv
```

Chuyển đổi dữ liệu sinh viên:

```powershell
python scripts/migrate_student_data.py
python scripts/migrate_student_data.py --input-json path/to/students.json --output-json path/to/students-v2.json --pdf path/to/transcript.pdf
```

**Bảo mật:** mật khẩu được băm bằng `werkzeug.security`; cookie phiên có `HttpOnly`, `SameSite=Lax`, hết hạn sau 60 phút; sinh viên chỉ truy cập được hồ sơ của mình; trang `/components/*` và `/api/debug/*` trả về 404 ở production. Không commit mật khẩu hoặc dữ liệu sinh viên thật; `data/` chỉ dành cho demo và phát triển.

## 9. Giới hạn hiện tại

- Luồng Agent chỉ nhận `target_term_id=next-term` (học kỳ hiện tại cộng một).
- Luồng Agent chỉ ánh xạ ngành CNTT và Khoa học máy tính.
- Trạng thái học vụ dùng trong tính rủi ro là giá trị thay thế, không phải cảnh báo chính thức.
- Trọng số rủi ro, xếp hạng và ngưỡng đa dạng chưa được hiệu chỉnh bằng thực nghiệm.
- Trọng số `link` trong điểm ưu tiên học phần chưa có tác dụng (mục 4.1).
- Dữ liệu lưu bằng tệp JSON/CSV, chưa dùng hệ quản trị cơ sở dữ liệu.
- Ontology và cấu hình MVP không được coi là quy định chính thức của Trường khi chưa có nguồn `official`. Xem [Nguồn dữ liệu và giới hạn](docs/DATA_LIMITATIONS_AND_SOURCES.md).

## Tài liệu liên quan

- [Sách hướng dẫn sử dụng](HDSD_HeThong_CoVanHocTap.md)
- [Thiết kế AI Agent](docs/THIET_KE_AI_AGENT.md)
- [Đặc tả triển khai MVP](docs/DAC_TA_TRIEN_KHAI_MVP.md)
- [Lộ trình MVP](docs/LO_TRINH_MVP.md)
