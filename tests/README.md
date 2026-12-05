# Kiểm thử CobraQ

Chạy từ thư mục gốc bằng Python trong `.venv`.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m unittest research.tests.test_pipeline research.tests.test_evaluation -v
```

- `test_document_extraction.py`: Word/PDF/OCR, phân tách đáp án, quyền tài liệu,
  tải lại và lưu trữ qua API bằng dữ liệu tạm.
- `test_mission_maps.py`: nhiệm vụ, chứng cứ, chấm điểm và quyền truy cập.
- Các tệp `test_research_pipeline`, `test_pilot_gate`, `test_aqg_prompt`,
  `test_verify_adapter`: kiểm tra pipeline, prompt và các điều kiện đánh giá.
- `postman/CobraQ.postman_collection.json`: collection API; xem
  [hướng dẫn Postman](../docs/testing/postman.md).
- `fixtures/documents`: tài liệu mẫu riêng cục bộ, được loại khỏi Git.

Tệp Word đề cương 120 câu dùng cho kiểm tra đối chiếu nằm tại
`data/sources/documents`. PDF SGK gốc ở `research/sources`. Các kiểm thử tạo trạng
thái tài khoản hoặc tài liệu bằng thư mục tạm, không dùng kho người dùng thật.
