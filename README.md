# Quản lý vận hành TBA - PMT V3 Cloud

## Triển khai Render
1. Đẩy toàn bộ mã nguồn lên GitHub repository `nguyenlong123456vn-ai/quanly-tba-pmt-v3-cloud`.
2. Render: New + Blueprint, chọn repository này và áp dụng `render.yaml`.
3. Khi Render hỏi `ADMIN_PASSWORD`, đặt mật khẩu quản trị mạnh; lưu lại.
4. Chờ web service và PostgreSQL tạo xong. Mở URL Render cấp và đăng nhập bằng `admin` cùng mật khẩu vừa đặt.
5. Vào Tài khoản để tạo tài khoản người dùng.

## Tính năng
- Đăng nhập, vai trò admin/người dùng; PostgreSQL lưu dữ liệu bền vững.
- Nhập Excel MDAS; chống nhập trùng theo mã điểm đo + thời gian và SHA file.
- Dashboard, tổng hợp ngày, thống kê tháng, so sánh tháng trước/cùng kỳ, theo dõi xử lý, danh mục công suất, cấu hình.
- Xếp hạng tải cao nhất trong chuỗi quá tải liên tục 120 phút, khoảng cách mẫu tối đa 45 phút.

## Ngưỡng mặc định
Điện áp danh định 220V; cao >=240V; thấp <198V; lệch pha >=30%; tải >=100%; liên tục 120 phút; khoảng cách mẫu <=45 phút.

## Chuyển dữ liệu SQLite cũ
Chưa tự động nạp file SQLite cũ. Sau khi có file `quanly_tba.sqlite` gốc, chạy script chuyển đổi được cung cấp riêng và kiểm tra số dòng trước/sau. Không ghi đè hoặc xóa dữ liệu cũ.