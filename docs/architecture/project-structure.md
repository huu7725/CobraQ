# Cấu trúc thư mục và quy tắc đặt tệp

```text
CobraQ/
├── README.md
├── setup.bat / start.bat / run.bat
├── requirements.txt
├── Dockerfile / render.yaml
├── backend/
│   ├── app/
│   │   ├── api/           # Route HTTP, phân quyền và kiểm tra đầu vào
│   │   ├── core/          # Cấu hình, bảo mật, audit và lưu trữ chung
│   │   ├── db/            # Kết nối DB và kho dữ liệu
│   │   ├── models/        # Mô hình bảng và bản ghi
│   │   ├── services/      # Logic nghiệp vụ
│   │   └── research/      # Thành phần nghiên cứu dùng trong API
│   ├── alembic/           # Migration
│   ├── .env.example       # Cấu hình mẫu
│   ├── .env               # Cấu hình thật, chỉ có cục bộ
│   └── data/              # Database, tài khoản, tài liệu và kết quả người dùng
├── frontend/
│   ├── index.html
│   ├── pages/             # Bản đồ và dashboard đánh giá
│   ├── js/                # JavaScript theo tính năng
│   ├── styles/            # CSS
│   ├── assets/            # Hình và biểu tượng của ứng dụng
│   └── vendor/            # Thư viện bên ngoài và giấy phép
├── docs/
│   ├── guides/            # Cài đặt và sử dụng
│   ├── features/          # Tính năng
│   ├── deployment/        # Triển khai
│   ├── testing/           # Hướng dẫn kiểm thử
│   ├── architecture/      # Cấu trúc và ghi chép thiết kế
│   ├── status/            # Trạng thái hệ thống
│   ├── reports/           # Tài liệu báo cáo gốc cục bộ
│   └── presentations/     # Poster và tài liệu trình bày
├── requirements/
│   ├── backend.txt        # Phụ thuộc ứng dụng
│   ├── windows-lock.txt   # Phiên bản đã khóa cho Windows/Python 3.12
│   ├── research.txt       # Huấn luyện và đánh giá tùy chọn
│   └── inference.txt      # Bộ phụ thuộc suy luận tùy chọn trước đây
├── scripts/
│   ├── admin/             # Quản trị tài khoản
│   ├── checks/            # Kiểm tra môi trường
│   ├── data/              # Nhập và chuẩn bị dữ liệu
│   └── reports/           # Sinh báo cáo
├── tests/
│   ├── test_*.py          # Kiểm thử ứng dụng và tích hợp
│   ├── postman/           # Collection kiểm thử API
│   └── fixtures/documents/# Tài liệu mẫu cục bộ
├── research/              # Công cụ nghiên cứu chạy dưới dạng module Python
│   ├── configs/ / corpus/ / datasets/ / rubrics/
│   ├── mission_maps/ / sources/ / results/ / tests/
│   └── tools/tessdata/    # Dữ liệu ngôn ngữ OCR
├── evaluation/metrics/    # Các hàm tính chỉ số
├── data/
│   ├── sources/documents/# Tài liệu đầu vào cục bộ
│   ├── research/         # Dữ liệu nghiên cứu được tạo khi chạy công cụ
│   └── chroma_db/        # Kho vector cục bộ hiện có
├── outputs/              # Kết quả sinh tự động: extraction, qa, reports, nhật ký
├── archives/             # ZIP lưu trữ cục bộ
└── .venv/                # Môi trường Python
```

## Quy tắc

1. Thêm API vào `backend/app/api`, logic dùng lại vào `services`, cấu hình chung
   vào `core`. Migration ở `backend/alembic`; không đổi đường dẫn dữ liệu đang dùng.
2. Trang HTML ở `frontend/pages`, JavaScript ở `frontend/js`, CSS ở
   `frontend/styles`. Chỉ đặt thư viện bên ngoài vào `vendor`, giữ giấy phép đi kèm.
3. Tài liệu viết tay vào nhóm thích hợp trong `docs`. Kết quả sinh tự động vào
   `outputs`; không trộn chúng với báo cáo gốc trong `docs/reports`.
4. Công cụ thao tác một nhiệm vụ ở `scripts/<tác vụ>`. Công cụ nghiên cứu tiếp tục
   ở package `research` để giữ các lệnh `python -m research.<tên>` và import ổn định.
5. Kiểm thử tích hợp ở `tests`; kiểm thử riêng cho module nghiên cứu ở
   `research/tests`. Tài liệu mẫu thuộc `tests/fixtures/documents`.
6. Tài liệu đầu vào thuộc `data/sources`; dữ liệu người dùng do ứng dụng quản lý
   thuộc `backend/data`. Corpus có cấu trúc của nghiên cứu ở `research/corpus`.
7. Tên tệp mã và thư mục dùng chữ thường, không dấu, dấu gạch dưới cho module
   Python. Giữ nguyên tên tài liệu gốc để không làm mất dấu vết nguồn.
8. Gốc dự án giữ README, manifest triển khai, điểm cài đặt phụ thuộc và lệnh chạy.
   Khóa API, database, tệp nguồn riêng, ZIP, model và kết quả chạy không đưa vào Git.

Đã đổi `output` thành `outputs` để thống nhất với các công cụ nghiên cứu. Các
đường dẫn web `/`, `/mission-map`, `/map`, `/research-ui.js` và `/favicon.ico`
vẫn hoạt động; tài nguyên CSS/JS dùng thư mục con tương ứng dưới `/assets`.
