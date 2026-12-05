# Duyệt học liệu bằng PDF có ô điền

## Gửi giáo viên

Gửi gói `Gui_giao_vien_PDF_co_o_dien.zip`. Giáo viên đọc hướng dẫn rồi mở các phiếu
PDF trong thư mục `01_Phieu_giao_vien` bằng trình đọc hỗ trợ ô điền PDF.

Giáo viên điền họ tên và ngày ở đầu mỗi tệp, sửa trực tiếp các ô nội dung,
tích một quyết định cho từng mục, lưu và gửi lại tệp. Không cần dùng Excel,
cài CobraQ hoặc chạy lệnh. Không dùng In thành PDF vì có thể làm mất ô điền.

Có sáu tập câu hỏi và ba tập xác nhận nguồn. Các phiếu bao phủ 199 nguồn,
60 câu nháp và 51 truy vấn. Nguồn dùng lại được chỉ rõ tệp chứa ô duyệt của nó.
Mỗi giáo viên giữ một bản riêng; cần xử lý bất đồng trước khi nhập bản thống nhất.

## Nhập kết quả vào CobraQ

1. Chạy ứng dụng bằng `start.bat`, đăng nhập tài khoản giáo viên hoặc quản trị viên.
2. Mở **Duyệt học liệu** và phần **Nhập phiếu giáo viên**.
3. Chọn một hoặc nhiều PDF trả về rồi bấm **Kiểm tra phiếu**.
4. Đọc danh sách mục, người duyệt, ngày và quyết định. Khi đủ điều kiện, bấm
   **Nhập kết quả đã kiểm tra**.

Nguồn được xử lý trước câu hỏi và nhãn truy xuất. Có thể nhập nguồn liên quan
cùng đợt với câu hỏi. Nếu một mục không hợp lệ, toàn bộ đợt chưa được nhập.
Phiếu đã nhập, dữ liệu cũ, thiếu tên/ngày hoặc thiếu nguồn đã duyệt đều được báo.

Hệ thống dùng cùng cơ chế kiểm tra cấu trúc và nguồn hiện có. Những câu tự luận
còn hướng dẫn chấm dạng placeholder cần được sửa trước khi chấp nhận.
Quyết định Cần sửa và Chưa đủ thông tin giữ trạng thái chờ duyệt.
Các ô chưa chọn không tạo quyết định.

Mỗi quyết định được lưu thành revision riêng, ghi người duyệt ngoài hệ thống,
ngày giáo viên khai, người tải phiếu và hash tệp. Ngày `reviewed_at` của hệ thống
là ngày nhập revision. Dữ liệu corpus/dataset gốc được giữ nguyên.

## Phiếu viết tay

Giáo viên có thể in và ghi tay. Bản giấy hoặc ảnh chụp cần được chuyển lại vào
các ô PDF trước khi nhập. Luồng này không tự nhận dạng chữ viết tay hay tự suy ra
phê duyệt từ nội dung nhận xét.

Nguồn ngoài A/B/C được giáo viên ghi rõ trong ô Nguồn khác. Giữ quyết định
Cần sửa hoặc Chưa đủ thông tin cho tới khi nhóm nghiên cứu ánh xạ được nguồn đó.

## Phạm vi kỹ thuật

API `POST /api/research/review-files/preview` kiểm tra mà không ghi dữ liệu;
`POST /api/research/review-files/import` yêu cầu hash của lần kiểm tra tương ứng.
Cả hai yêu cầu quyền teacher/admin. Mỗi tệp tối đa 16 MB, một đợt tối đa 20 tệp
và 64 MB. Ứng dụng local dùng một worker để khóa thao tác ghi revision.
