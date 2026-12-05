# CobraQ

Ứng dụng ôn tập Lịch sử 12, quản lý học liệu, trích xuất Word/PDF/OCR và bản đồ
nhiệm vụ. Backend FastAPI phục vụ trực tiếp giao diện HTML/CSS/JavaScript.

## Cài đặt và chạy

Từ thư mục gốc trên Windows, dùng Python 3.12:

```powershell
.\setup.bat
.\start.bat
```

Mở [ứng dụng](http://127.0.0.1:8000), [API](http://127.0.0.1:8000/docs) hoặc
[kiểm tra server](http://127.0.0.1:8000/health). Nhấn `Ctrl+C` để dừng.
`run.bat` khởi động cùng ứng dụng; `.venv` là môi trường Python duy nhất.
Cấu hình cục bộ nằm trong `backend/.env`, dữ liệu đang dùng nằm trong `backend/data`.

## Vị trí các chức năng

| Thư mục | Nội dung |
|---|---|
| `backend/app` | API, xác thực, nghiệp vụ, cơ sở dữ liệu và mô hình |
| `backend/alembic` | Migration cơ sở dữ liệu |
| `frontend` | `index.html`, các trang, JavaScript, CSS và thư viện giao diện |
| `docs` | Hướng dẫn, kiến trúc, trạng thái, báo cáo và poster |
| `requirements` | Thư viện backend, bản khóa Windows và gói nghiên cứu tùy chọn |
| `scripts` | Công cụ quản trị, kiểm tra, nhập dữ liệu và tạo báo cáo |
| `tests` | Kiểm thử tích hợp, Postman và tệp mẫu cục bộ |
| `research` | Công cụ nghiên cứu, cấu hình, corpus, bộ dữ liệu và rubric |
| `evaluation` | Các hàm tính chỉ số đánh giá |
| `data` | Tài liệu nguồn cục bộ và dữ liệu sinh ra cho nghiên cứu |
| `outputs` | Kết quả trích xuất, ảnh QA, báo cáo và nhật ký thao tác |
| `archives` | Tệp ZIP lưu trữ cục bộ |

`Dockerfile`, `render.yaml`, `requirements.txt` và các lệnh `.bat` nằm ở gốc để
công cụ triển khai và người sử dụng có thể tìm trực tiếp. Dữ liệu, bí mật, model
và tệp lưu trữ cục bộ được loại khỏi Git và ngữ cảnh dựng Docker.

## Tài liệu

- [Mục lục tài liệu](docs/README.md)
- [Cấu trúc và quy tắc đặt tệp](docs/architecture/project-structure.md)
- [Cài đặt chi tiết](docs/guides/installation.md)
- [Trích xuất Word/PDF/OCR](docs/features/document-extraction.md)
- [Bản đồ nhiệm vụ](docs/features/mission-map.md)
- [Triển khai Render](docs/deployment/render.md)
- [Kiểm thử và Postman](docs/testing/postman.md)
- [Trạng thái hệ thống](docs/status/current-status.md)
- [Quy trình nghiên cứu](research/README.md)
- [Sinh trắc nghiệm có nguồn SGK, thực nghiệm C0–C3 từ dữ liệu tổng hợp](research/SOURCE_MCQ_PROTOCOL.md)
- [Ghi chép kiến trúc và roadmap trước đây](docs/architecture/project-history.md)

## Kiểm tra

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe scripts\checks\check_deps.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m unittest research.tests.test_pipeline research.tests.test_evaluation -v
```

Xem [tests/README.md](tests/README.md) và [scripts/README.md](scripts/README.md)
để chạy từng nhóm công cụ. Giao diện đánh giá độc lập nằm tại
`/assets/pages/evaluation.html`; bản đồ giữ đường dẫn `/map`.

Giáo viên có thể trả [phiếu PDF có ô điền](docs/guides/teacher-pdf-review.md);
người phụ trách chọn tệp trong **Duyệt học liệu** để kiểm tra và nhập kết quả.
