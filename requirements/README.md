# Thư viện Python

Chạy các lệnh từ thư mục gốc dự án.

- `backend.txt`: danh sách thư viện ứng dụng; `requirements.txt` ở gốc dẫn tới tệp này.
- `windows-lock.txt`: phiên bản đã khóa cho Windows/Python 3.12, được `setup.bat` ưu tiên.
- `research.txt`: gói tùy chọn cho huấn luyện LoRA/QLoRA và đánh giá NLP.
- `inference.txt`: bộ phụ thuộc suy luận tùy chọn trước đây, giữ nguyên các ràng buộc.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements/backend.txt
```

Hai bộ phụ thuộc nghiên cứu được giữ riêng vì có ràng buộc phiên bản khác nhau.
Chỉ cài bộ cần cho công cụ đang dùng; QLoRA cần môi trường GPU/OS phù hợp.
