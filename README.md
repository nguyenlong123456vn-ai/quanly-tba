# Quản lý vận hành TBA - PMT V3 Cloud

## Cấu hình triển khai miễn phí
- Render Web Service: Free.
- PostgreSQL: dùng nhà cung cấp PostgreSQL có gói miễn phí bên ngoài Render (ví dụ Neon).
- Không khai báo database Render trong Blueprint để tránh tự tạo tài nguyên trả phí.
- DATABASE_URL phải là connection string PostgreSQL; không dùng SQLite trên Render Free vì filesystem không bền vững.
- ADMIN_PASSWORD phải được đặt riêng trong Environment Variables; không lưu mật khẩu vào GitHub.

## Triển khai
1. Tạo PostgreSQL project miễn phí tại nhà cung cấp được chọn.
2. Trên Render tạo Blueprint từ repository này, branch main.
3. Khi Render yêu cầu DATABASE_URL, nhập connection string PostgreSQL; đặt ADMIN_PASSWORD và giữ SECRET_KEY do Render tự tạo.
4. Chọn gói Free cho Web Service và kiểm tra tổng phí là $0 trước khi xác nhận.
5. Sau khi deploy, mở URL Render cấp, đăng nhập bằng admin và mật khẩu đã đặt.
6. Vào Tài khoản để tạo tài khoản cho người dùng khác.

## Tính năng hiện có
- Đăng nhập, vai trò admin/người dùng.
- Nhập Excel MDAS; chống nhập trùng theo mã điểm đo + thời gian và SHA file.
- Dashboard, tổng hợp ngày, thống kê tháng, so sánh tháng trước/cùng kỳ.
- Theo dõi xử lý, danh mục công suất, cấu hình cảnh báo.
- Xếp hạng tải cao nhất trong chuỗi quá tải liên tục 120 phút, khoảng cách mẫu tối đa 45 phút.

## Ngưỡng mặc định
Điện áp danh định 220V; cao >=240V; thấp <198V; lệch pha >=30%; tải >=100%; liên tục 120 phút; khoảng cách mẫu <=45 phút.

## Sao lưu và dữ liệu cũ
- Không lưu dữ liệu vận hành trên filesystem của Render Free.
- Sao lưu PostgreSQL định kỳ bằng pg_dump hoặc chức năng backup của nhà cung cấp; lưu bản sao ngoài cloud.
- File SQLite cũ chưa được tự động chuyển vào PostgreSQL. Chỉ nhập sau khi có đúng file gốc; đối chiếu số bản ghi trước/sau và giữ nguyên file gốc.
