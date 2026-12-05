# Giao diện CobraQ

Backend phục vụ `index.html` tại `/` và `/mission-map`. Frontend là HTML/JavaScript
thuần, không có bước build npm. Từ thư mục gốc, chạy `start.bat` rồi mở cổng 8000.

| Vị trí | Chức năng |
|---|---|
| `index.html` | Đăng nhập, điều hướng, tài liệu, quiz và quản trị |
| `pages/map.html` | Trang bản đồ cũ, được phục vụ tại `/map` |
| `pages/evaluation.html` | Dashboard chỉ số đánh giá độc lập |
| `js/documents.js` | Tải Word/PDF, theo dõi OCR và đối chiếu nguồn |
| `js/mission_map.js` | Bản đồ nhiệm vụ và quy trình giáo viên nhận xét |
| `js/research.js` | Tra cứu SGK, luyện tập và duyệt học liệu |
| `styles/ui.css` | Giao diện chung và bố cục desktop/mobile |
| `styles/mission_map.css` | Kiểu hiển thị bản đồ nhiệm vụ |
| `assets/favicon.svg` | Biểu tượng ứng dụng |
| `vendor/leaflet` | Thư viện bản đồ cục bộ và giấy phép |

Các tệp tĩnh được truy cập dưới `/assets`; JavaScript nghiên cứu giữ alias
`/research-ui.js`. API không phụ thuộc tên tệp HTML trên đĩa.

Hướng dẫn: [bản đồ nhiệm vụ](../docs/features/mission-map.md),
[trích xuất tài liệu](../docs/features/document-extraction.md).
Ảnh QA nằm trong `outputs/qa` tính từ thư mục gốc dự án.
