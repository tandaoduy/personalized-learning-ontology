# Sách hướng dẫn sử dụng

**Hệ thống AI Agent hỗ trợ xây dựng kế hoạch học tập cá nhân hóa dựa trên ontology chương trình đào tạo và hồ sơ sinh viên**

Trên giao diện, hệ thống hiển thị tên ngắn là *Hệ thống gợi ý kế hoạch học tập*.

> Kế hoạch do hệ thống đề xuất chỉ để tham khảo, không thay thế lịch mở lớp và quy định đăng ký học phần chính thức của Trường. Dữ liệu trong các hình là dữ liệu demo.

## Mục lục

1. [Giới thiệu chung](#1-giới-thiệu-chung)
2. [Đăng nhập và tài khoản](#2-đăng-nhập-và-tài-khoản)
3. [Dành cho sinh viên](#3-dành-cho-sinh-viên)
4. [Dành cho cố vấn học tập](#4-dành-cho-cố-vấn-học-tập)
5. [Dành cho Phòng Đào tạo](#5-dành-cho-phòng-đào-tạo)
6. [Dành cho quản trị viên](#6-dành-cho-quản-trị-viên)
7. [Quy tắc nghiệp vụ](#7-quy-tắc-nghiệp-vụ)
8. [Xử lý sự cố](#8-xử-lý-sự-cố)

---

## 1. Giới thiệu chung

| Vai trò | Việc làm được |
|---|---|
| Sinh viên | Xem tiến độ, hồ sơ, bảng điểm; sinh và xác nhận kế hoạch học tập |
| Cố vấn học tập | Theo dõi sinh viên lớp phụ trách, cảnh báo tiến độ, sinh và chốt kế hoạch, đánh giá hệ thống |
| Phòng Đào tạo | Quản lý chương trình đào tạo, học phần, gán chương trình cho lớp, tra cứu sinh viên, phân công cố vấn |
| Quản trị viên | Tạo, khóa, mở khóa tài khoản; quản lý lớp hành chính |

Cách cài đặt và chạy ứng dụng: xem [README.md](README.md). Sau khi chạy, mở `http://localhost:5000`.

---

## 2. Đăng nhập và tài khoản

### 2.1. Đăng nhập

![Màn hình đăng nhập](docs/assets/hdsd/01-trang-chu.png)

1. Nhập **Mã số đăng nhập** (mã sinh viên hoặc mã cố vấn).
2. Nhập **Mật khẩu**. Bấm biểu tượng con mắt để xem lại mật khẩu vừa gõ.
3. Bấm **Đăng nhập**. Hệ thống tự mở trang theo vai trò của tài khoản.

Tài khoản chạy thử (mật khẩu `Demo@12345`, riêng `admin` dùng `admin@123`):

| Vai trò | Tên đăng nhập |
|---|---|
| Sinh viên | `SV202`, `SV365` |
| Cố vấn học tập | `CV001` |
| Phòng Đào tạo | `phongdaotao` |
| Quản trị viên | `admin` |

Phiên đăng nhập có thời hạn 60 phút.

### 2.2. Đổi mật khẩu và đăng xuất

Bấm vào tên của bạn ở góc trên bên phải.

![Menu tài khoản](docs/assets/hdsd/09-menu-tai-khoan.png)

- **Hồ sơ cá nhân:** đổi tên hiển thị và mật khẩu.
- **Đăng xuất:** kết thúc phiên làm việc.

![Trang hồ sơ cá nhân](docs/assets/hdsd/07-tai-khoan.png)

Để đổi mật khẩu, nhập **Mật khẩu hiện tại**, **Mật khẩu mới** rồi bấm **Lưu thay đổi**.

---

## 3. Dành cho sinh viên

### 3.1. Trang chủ

![Trang chủ sinh viên](docs/assets/hdsd/03-sv-tong-quan.png)

- Ba ô chức năng: **Hồ sơ học tập**, **Kết quả học tập**, **Lập kế hoạch học tập**.
- **Tiến độ học tập:** tín chỉ đã đạt và miễn (màu xanh), tín chỉ chưa đạt (màu đỏ), điểm trung bình (GPA).

### 3.2. Hồ sơ học tập

![Hồ sơ học tập](docs/assets/hdsd/04-sv-ho-so.png)

Đây là căn cứ để hệ thống lập kế hoạch, nên cần nhập đúng.

1. Kiểm tra mã sinh viên, họ tên, khóa, lớp và ngành. Các ô màu xám không sửa được.
2. Chỉnh **Học kỳ hiện tại** và **Mục tiêu học tập** (Đúng hạn hoặc Học vượt) nếu cần.
3. Trong **Lịch sử học phần**, lọc theo **Năm học** và **Học kỳ**. Bấm biểu tượng thùng rác để xóa một dòng nhập sai.
4. Bấm **Lưu hồ sơ** ở cuối trang.

#### Thêm học phần đã học

Bấm **Thêm học phần**.

![Hộp thoại thêm học phần](docs/assets/hdsd/08-sv-them-hoc-phan.png)

1. Chọn **Học kỳ theo năm học**.
2. Gõ mã hoặc tên vào ô **Tìm học phần**, rồi chọn trong danh sách.
3. Nhập **Điểm học phần**.
4. Chọn trạng thái: **Tự động** (hệ thống tự xét Đạt/Chưa đạt), **Điểm đạt**, **Không tính điểm** hoặc **Miễn**.
5. Bấm **Thêm vào danh sách**, sau đó nhớ bấm **Lưu hồ sơ**.

Phím tắt: mũi tên lên xuống để chọn học phần, `Enter` để thêm và nhập tiếp, `Esc` để đóng.

### 3.3. Kết quả học tập

![Kết quả học tập](docs/assets/hdsd/05-sv-lich-su.png)

Trang hiển thị tín chỉ tích lũy, điểm trung bình, học kỳ hiện tại và bảng điểm từng học kỳ. Bấm **In bảng điểm** để in hoặc lưu PDF.

### 3.4. Lập kế hoạch học tập

![Trang lập kế hoạch](docs/assets/hdsd/06-sv-ke-hoach.png)

1. Chọn **Mục tiêu học tập**: *Đúng tiến độ* hoặc *Tăng tốc*.
2. Chỉnh **Số tín chỉ mục tiêu** bằng nút `−` và `+`. Dòng chữ nhỏ bên dưới gợi ý số tín chỉ cần cho học phần bắt buộc đến hạn.
3. Bấm **Sinh kế hoạch với AI Agent**.

Thanh **Quy trình Agent** cho biết tám bước: Hồ sơ, Ontology, Lọc điều kiện, Sinh phương án, Kiểm định, Rủi ro, Xếp hạng, Giải thích.

### 3.5. Đọc kết quả

![Kết quả kế hoạch](docs/assets/hdsd/06b-sv-ket-qua.png)

| Khu vực | Ý nghĩa |
|---|---|
| Nhãn trên đầu | Số phương án hợp lệ đang chờ bạn chọn |
| Thanh **Đang chọn** | Tên phương án, tổng tín chỉ, mức rủi ro, số ràng buộc đạt |
| **Học phần** và **Tín chỉ** | Số học phần đúng kỳ, trễ kỳ, học lại; vị trí tổng tín chỉ trong giới hạn 10–27 |
| Vòng tròn **11/11** | Phương án đạt đủ 11 ràng buộc học vụ |
| **Danh sách học phần học kỳ tới** | Mã, tên, tín chỉ, kỳ khuyến nghị và lý do gợi ý |

Số phương án có thể ít hơn ba nếu các phương án quá giống nhau hoặc sinh viên còn ít học phần để chọn.

#### Học phần có thể thay thế

Bấm thẻ **Có thể thay** để xem học phần cùng nhóm, cùng kỳ khuyến nghị mà bạn đủ điều kiện học. Thẻ **Học vượt** liệt kê học phần có thể học trước.

![Học phần có thể thay](docs/assets/hdsd/06d-sv-thay-the.png)

#### Giải thích lý do chọn

Cuộn xuống phần **Giải thích cơ chế gợi ý** để xem điểm ưu tiên của từng học phần được cộng từ những thành phần nào.

![Giải thích điểm ưu tiên](docs/assets/hdsd/06c-sv-giai-thich.png)

### 3.6. Điều chỉnh và xác nhận

- **Điều chỉnh:** đổi mục tiêu hoặc số tín chỉ, rồi bấm **Áp dụng điều chỉnh**.
- **Sinh lại từ đầu:** chạy một lượt mới.
- **In/Xuất PDF:** lưu lại kế hoạch.
- **Xác nhận phương án:** bấm nút này, xem lại bảng tóm tắt rồi xác nhận. Hệ thống kiểm định lại với dữ liệu mới nhất trước khi ghi nhận.

> Sau khi xác nhận, phương án bị khóa. Muốn thay đổi, bạn phải sinh kế hoạch mới.

---

## 4. Dành cho cố vấn học tập

Trang chủ cố vấn gồm: Tìm kiếm & Lọc sinh viên, Cảnh báo tiến độ học tập, Hồ sơ & Lịch sử học phần, Sinh kế hoạch học tập, Đánh giá hệ thống.

![Trang chủ cố vấn](docs/assets/hdsd/10-cv-tong-quan.png)

Cố vấn chỉ thấy sinh viên thuộc lớp được Phòng Đào tạo phân công.

### 4.1. Tìm kiếm và lọc sinh viên

![Danh sách sinh viên](docs/assets/hdsd/11-cv-sinh-vien.png)

1. Gõ mã hoặc họ tên vào ô tìm kiếm.
2. Bấm thẻ lọc: **Đúng tiến độ**, **Có học phần cần học lại**, **Có nguy cơ chậm tiến độ**, **Chậm tiến độ**.
3. Ở cột **Thao tác**: biểu tượng con mắt để xem hồ sơ, biểu tượng ngôi sao để sinh kế hoạch.

### 4.2. Cảnh báo tiến độ học tập

![Cảnh báo tiến độ](docs/assets/hdsd/12-cv-nguy-co.png)

Mỗi thẻ cho biết sinh viên, GPA, mức cảnh báo (**Có nguy cơ** hoặc **Chậm tiến độ**) và lý do. Dùng ô chọn ở góc phải để lọc theo mức. Bấm **Tư vấn & Gỡ nút thắt** để bắt đầu tư vấn cho sinh viên đó.

### 4.3. Hồ sơ và lịch sử học phần

![Hồ sơ sinh viên](docs/assets/hdsd/11b-cv-chi-tiet-sv.png)

1. Chọn sinh viên ở ô **Chọn sinh viên để tra cứu**, hoặc bấm **Tìm nâng cao**.
2. Xem GPA, tín chỉ, học kỳ, số học phần chưa đạt và bảng điểm từng kỳ.
3. Bấm **In hồ sơ** hoặc **Sinh kế hoạch học tập**.

Cố vấn chỉ xem hồ sơ của sinh viên đã có, không sửa được. Nút **Thêm hồ sơ** dùng để tạo sinh viên mới:

![Thêm hồ sơ sinh viên](docs/assets/hdsd/16-cv-ho-so-sv.png)

Nhập các ô có dấu `*`, thêm học phần đã học, rồi bấm **Lưu hồ sơ**.

### 4.4. Sinh kế hoạch cho sinh viên

Chọn sinh viên ở ô **Tìm theo mã hoặc họ tên**.

![Chọn sinh viên](docs/assets/hdsd/13-cv-kich-ban.png)

Sau đó chọn mục tiêu, số tín chỉ và bấm **Sinh kế hoạch**, giống mục 3.4.

![Kế hoạch của sinh viên](docs/assets/hdsd/13b-cv-ket-qua.png)

### 4.5. Chốt kế hoạch và nhận xét

Tại trang kết quả, bấm **Chốt kế hoạch & nhận xét**.

![Xác nhận và điều chỉnh kế hoạch](docs/assets/hdsd/14-cv-tu-van.png)

1. Bỏ dấu chọn ở học phần chưa phù hợp. Dùng biểu tượng bút để sửa, thùng rác để xóa.
2. Bấm **Thêm học phần** nếu cần. Chỉ thêm học phần đã kiểm tra đủ điều kiện.
3. Kiểm tra lại **số học phần** và **tổng tín chỉ**.
4. Nhập nhận xét, hướng dẫn cho sinh viên.
5. Bấm **Xác nhận kế hoạch tư vấn**.

### 4.6. Đánh giá hệ thống

![Đánh giá hệ thống](docs/assets/hdsd/15-cv-bao-cao.png)

Chấm sao cho **tính chính xác** và **tính hữu ích**, ghi ý kiến (không bắt buộc), rồi bấm **Gửi đánh giá hệ thống**. Trang này không tạo báo cáo tư vấn cho sinh viên.

---

## 5. Dành cho Phòng Đào tạo

![Trang chủ Phòng Đào tạo](docs/assets/hdsd/20-pdt-trang-chu.png)

### 5.1. Chương trình đào tạo

![Danh sách chương trình đào tạo](docs/assets/hdsd/22-pdt-ctdt.png)

- Lọc theo **Đang áp dụng** hoặc **Đã lưu trữ**, hoặc tìm theo mã và tên.
- **Tạo CTĐT mới:** thêm chương trình.
- Trên mỗi thẻ: **Xem khung CTĐT** và các nút xem lớp, sửa, lưu trữ, xóa.

![Xem khung chương trình đào tạo](docs/assets/hdsd/22b-pdt-xem-ctdt.png)

Trang xem gồm thông tin chung, cấu trúc khối kiến thức và bảng học phần theo tám học kỳ.

### 5.2. Quản lý học phần

![Quản lý học phần](docs/assets/hdsd/21-pdt-hoc-phan.png)

Chọn một học phần ở danh sách bên trái (hoặc tìm theo mã, tên).

![Chi tiết học phần](docs/assets/hdsd/21b-pdt-chi-tiet-hp.png)

1. Sửa tên, số tín chỉ, đơn vị quản lý và việc có tính vào điểm trung bình tích lũy hay không.
2. Thêm hoặc bỏ **học phần tiên quyết** và **học phần song hành**.
3. Xem danh sách **học phần được mở khóa**.
4. Bấm **Lưu vào ontology**, hoặc **Hoàn tác** để bỏ thay đổi.

> Thay đổi được ghi trực tiếp vào ontology và ảnh hưởng đến các kế hoạch sinh sau đó. Hãy kiểm tra kỹ trước khi lưu.

### 5.3. Gán chương trình cho lớp

![Gán chương trình cho lớp](docs/assets/hdsd/24-pdt-lop.png)

Tìm lớp, bấm **Đổi CTĐT** rồi chọn chương trình. Toàn bộ sinh viên của lớp sẽ theo chương trình đó.

### 5.4. Tra cứu sinh viên

![Tra cứu sinh viên](docs/assets/hdsd/23-pdt-sinh-vien.png)

Tìm theo mã hoặc tên, lọc theo lớp, bấm biểu tượng ở cột **Xem điểm** để mở bảng điểm.

### 5.5. Phân công cố vấn

![Phân công cố vấn](docs/assets/hdsd/25-pdt-co-van.png)

1. Lọc **Chưa phân công** để thấy lớp còn thiếu cố vấn.
2. Bấm **Phân công** hoặc **Đổi cố vấn**, rồi chọn cố vấn.
3. Biểu tượng màu đỏ dùng để gỡ phân công.

---

## 6. Dành cho quản trị viên

![Trang chủ quản trị](docs/assets/hdsd/30-ad-trang-chu.png)

### 6.1. Tài khoản sinh viên

![Tài khoản sinh viên](docs/assets/hdsd/31-ad-sinh-vien.png)

Tìm theo mã hoặc tên, lọc theo trạng thái. **Thêm sinh viên** để tạo mới. Biểu tượng con mắt để xem thông tin, ổ khóa để khóa hoặc mở khóa tài khoản.

### 6.2. Tài khoản cố vấn và Phòng Đào tạo

![Tài khoản cố vấn](docs/assets/hdsd/32-ad-co-van.png)

![Thêm cố vấn học tập](docs/assets/hdsd/32b-ad-them-cv.png)

Nhập **Mã đăng nhập**, **Họ và tên**, **Đơn vị**, rồi bấm **Tạo tài khoản**. Mật khẩu mặc định của tài khoản mới hiển thị ngay trong hộp thoại; người dùng cần đổi sau lần đăng nhập đầu.

Tài khoản Phòng Đào tạo quản lý tương tự:

![Tài khoản Phòng Đào tạo](docs/assets/hdsd/33-ad-pdt.png)

### 6.3. Quản lý lớp hành chính

![Quản lý lớp](docs/assets/hdsd/34-ad-lop.png)

![Thêm lớp](docs/assets/hdsd/34b-ad-them-lop.png)

Bấm **Thêm lớp**, nhập mã lớp, khóa, khoa/trường quản lý rồi bấm **Tạo lớp**. Chương trình đào tạo của lớp do Phòng Đào tạo gán (mục 5.3).

---

## 7. Quy tắc nghiệp vụ

- Không đề xuất học phần đã đạt.
- Học phần thiếu tiên quyết hoặc song hành bị loại.
- Tổng tín chỉ đăng ký từ 10 đến 27. Nếu số học phần còn đủ điều kiện cộng lại dưới 10 tín chỉ, phương án đăng ký hết số đó vẫn được chấp nhận.
- Học phần rớt được ưu tiên học lại cao nhất.
- Học phần **Miễn** được tính là đạt.
- Học phần học lại không được cộng tín chỉ hai lần; điểm tính vào trung bình tích lũy là điểm cao nhất trong các lần học.
- Mức rủi ro và cảnh báo tiến độ chỉ hỗ trợ tư vấn, không phải cảnh báo học vụ chính thức.

---

## 8. Xử lý sự cố

| Hiện tượng | Cách xử lý |
|---|---|
| Không đăng nhập được | Kiểm tra mã và mật khẩu. Nếu chưa có tài khoản hoặc tài khoản bị khóa, liên hệ quản trị viên |
| Ứng dụng không khởi động | Chạy từ thư mục gốc; kiểm tra tệp `knowledge/ontology/ontology_v23.rdf` và `data/DanhSachSinhVien.json`; xem log trong cửa sổ lệnh |
| Lần mở đầu tiên chậm | Hệ thống đang nạp ontology; đợi trang tải xong |
| Không có phương án nào | Kiểm tra hồ sơ (ngành, học kỳ hiện tại, lịch sử học phần) và điều kiện tiên quyết |
| GPA hoặc tín chỉ sai | Kiểm tra điểm, trạng thái và học kỳ của từng dòng trong lịch sử học phần |

Kiểm tra máy chủ còn hoạt động: mở `http://localhost:5000/api/health`.
