# Công cụ vận hành

Chạy từ thư mục gốc dự án bằng Python trong `.venv`.

| Công cụ | Chức năng |
|---|---|
| `checks/check_deps.py` | Kiểm tra khả năng nhập các thư viện |
| `admin/create_admin.py` | Áp dụng tài khoản quản trị từ `backend/.env` |
| `data/ingest_history12.py` | OCR SGK và tạo corpus, chỉ mục nghiên cứu |
| `reports/build_product_report.py` | Tạo báo cáo khi có đủ manifest và artifact nghiên cứu |

```powershell
.\.venv\Scripts\python.exe scripts/checks/check_deps.py
.\.venv\Scripts\python.exe scripts/data/ingest_history12.py --help
```

PDF mặc định ở `research/sources/history12_kntt_2023_sample.pdf`; dữ liệu OCR ngôn
ngữ ở `research/tools/tessdata`. Corpus xuất vào `data/research`, báo cáo sinh vào
`outputs/reports`. Công cụ nghiên cứu chuyên biệt được giữ trong package `research`.
