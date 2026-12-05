# CobraQ - Trợ lý ôn tập và tạo câu hỏi Lịch sử 12

CobraQ là nguyên mẫu web hỗ trợ học sinh ôn tập SGK Lịch sử 12, giáo viên quản lý học liệu/câu hỏi và quản trị viên theo dõi hệ thống. Backend dùng FastAPI, frontend được FastAPI phục vụ trực tiếp từ `frontend/index.html`. Phạm vi học liệu hiện tại là SGK Lịch sử 12 - bộ Kết nối tri thức với cuộc sống.

## Khởi động nhanh trên Windows

Mở PowerShell tại thư mục gốc CobraQ. Hệ thống dùng duy nhất môi trường Python
`.venv`; frontend là HTML/JavaScript thuần, không cần cài npm.

```powershell
.\setup.bat   # Lần đầu hoặc khi cần cập nhật thư viện Python 3.12
.\start.bat   # Mỗi lần chạy ứng dụng
```

`setup.bat` tạo `.venv`, cài thư viện theo `requirements/windows-lock.txt` và tạo
`backend/.env` từ tệp mẫu nếu chưa có. Cấu hình `SECRET_KEY`, `ADMIN_EMAIL` và
`ADMIN_PASSWORD` trong `backend/.env`; thêm khóa API khi dùng AI đám mây.

Mở trình duyệt tại:

- Ứng dụng: <http://127.0.0.1:8000>
- Tài liệu API: <http://127.0.0.1:8000/docs>
- Kiểm tra server: <http://127.0.0.1:8000/health>

Giữ cửa sổ server mở trong khi sử dụng. Nhấn `Ctrl+C` để dừng.
`run.bat` chạy cùng ứng dụng, nạp cấu hình và dữ liệu trong `backend/data`.

### Cho người khác dùng trong cùng mạng Wi-Fi

Từ thư mục gốc, chạy:

```powershell
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

Dùng `ipconfig` để xem IPv4 của máy chạy server. Người dùng cùng mạng mở
`http://<IPv4>:8000`; Windows Firewall cần cho phép Python qua mạng riêng.
Hướng dẫn triển khai Internet nằm trong [DEPLOY_RENDER.md](../deployment/render.md).

## Chạy thử sản phẩm

1. Mở `http://127.0.0.1:8000`.
2. Chọn **Tiếp tục với tư cách khách** rồi vào **Luyện SGK đã duyệt**.
3. Chọn bài, loại câu hỏi và số lượng, sau đó bấm **Bắt đầu luyện**.
4. Chọn đáp án và nộp bài để xem lời giải, nguồn SGK và kết quả.
5. Chọn **Tra cứu SGK** để thử tìm một sự kiện, ví dụ `Chiến dịch Điện Biên Phủ năm 1954`.

Đây là dữ liệu held-out đã duyệt dùng để trình diễn luồng luyện tập. Chức năng sinh câu hỏi mới bằng adapter chỉ được bật sau khi batch verifier và pilot đạt quality gate; không coi JSON hợp lệ hoặc citation đúng provenance là bằng chứng tuyệt đối về tính đúng lịch sử.

## Kiểm thử bằng Postman

Collection có sẵn tại `tests/postman/CobraQ.postman_collection.json`. Import file này vào Postman, giữ biến `base_url` là `http://127.0.0.1:8000`, rồi chạy theo thứ tự Health, đăng ký/đăng nhập, danh mục luyện tập, bắt đầu phiên, nộp phiên và Tra cứu SGK. Hướng dẫn chi tiết và mã lỗi nằm trong [POSTMAN_TESTING.md](../testing/postman.md).

## Chạy bằng Docker

Đã cài Docker Desktop, chạy tại thư mục gốc:

```powershell
docker build -t cobraq .
docker run --rm -p 8000:7860 --env-file backend/.env cobraq
```

Sau đó mở `http://127.0.0.1:8000`. Dockerfile cài Python, Poppler và Tesseract cần cho xử lý tài liệu. Dữ liệu trong container là dữ liệu tạm nếu không mount volume.

## Deploy Render

Repository đã có `Dockerfile`, `render.yaml` và hướng dẫn tại [DEPLOY_RENDER.md](../deployment/render.md). Khi deploy cần khai báo các secret trong Render Dashboard, tối thiểu `SECRET_KEY`; không commit `.env`, API key hoặc dữ liệu người dùng. Gói Free có giới hạn RAM và không có persistent disk, phù hợp demo hơn là vận hành dữ liệu thật.

## Cấu trúc chính

Xem [sơ đồ thư mục](../architecture/project-structure.md) để biết vị trí từng
chức năng. Giao diện nằm ở `frontend/index.html`, backend ở `backend/app`, thư
viện ở `requirements`, kiểm thử ở `tests`, kết quả chạy ở `outputs`.
Các lệnh trong tài liệu này được chạy từ thư mục gốc CobraQ.

## Lưu ý cho người nhận repository

- Cần Python 3.11 trở lên; Windows nên dùng PowerShell.
- Không commit `backend/.env`, mật khẩu, API key, database người dùng hoặc file model lớn.
- Nếu chỉ muốn xem giao diện, có thể mở server local và dùng luồng khách; không mở `frontend/index.html` bằng `file://` vì frontend cần API HTTP.
- Nếu cổng 8000 đang bận, dừng tiến trình cũ hoặc dùng cổng khác, ví dụ `--port 8001`, rồi mở đúng URL mới.
- Dữ liệu và model nghiên cứu lớn có thể được loại khỏi Git; cần lấy đúng artifact/data tương ứng trước khi chạy thực nghiệm.

## Công nghệ

FastAPI, Uvicorn, SQLAlchemy/SQLite, JWT, ChromaDB, multilingual-e5-small, Tesseract OCR, TinyLlama và QLoRA/PEFT. Frontend là HTML/CSS/JavaScript một file, không cần bước build Node.js.

## Tài liệu liên quan

- [POSTMAN_TESTING.md](../testing/postman.md) - kiểm thử API.
- [DEPLOY_RENDER.md](../deployment/render.md) - deploy Render.
- [research/README.md](../../research/README.md) - pipeline nghiên cứu và đánh giá.
- [research/CURRENT_STATUS.md](../../research/CURRENT_STATUS.md) - tiến độ, giới hạn và điều kiện công bố.

MIT - sử dụng cho mục đích cá nhân và giáo dục.
