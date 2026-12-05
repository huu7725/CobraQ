# Chạy C0–C3 với dữ liệu chưa duyệt

Luồng này dành cho thực nghiệm kỹ thuật theo yêu cầu người thực hiện. Không cần
quyết định duyệt nguồn/câu hỏi. Dữ liệu giữ nguyên trạng thái `review_required`;
không tạo nhãn giáo viên và không đưa câu sinh vào ngân hàng dành cho học sinh.
Kết quả có `phase=exploratory`, `data_policy=unreviewed_exploratory`.

## Contract dùng chung

Huấn luyện, Auto-Exam và API khôi phục dùng prompt v2.1, JSON envelope
`{"questions":[...]}`, `choices` là danh sách `{label,text}` và tự luận mang loại
`short_essay`. API duyệt cũ chuyển đổi `short_answer`/dictionary ở ranh giới lưu trữ.
JSON phải đúng nguyên bản; không cắt markdown hoặc sửa JSON lỗi để tính là đạt.
Hai API dùng chung `LocalTransformersBackend`; không cắt prompt ngầm.

## Chuẩn bị và chạy

Dùng Python có PyTorch CUDA, Transformers 4.x, PEFT, Accelerate và bitsandbytes.
Lần chạy trên máy hiện tại dùng `outputs/runtime/c0c3/Scripts/python.exe`.
Tải riêng TinyLlama 1.1B vào `models/TinyLlama-1.1B-Chat-v1.0` trước khi chạy.
Chạy các lệnh từ thư mục gốc, thay `RUN_DIR` bằng thư mục mới:

```powershell
python -m research.prepare_exploratory --output RUN_DIR --model models/TinyLlama-1.1B-Chat-v1.0
python -m research.train_lora --train RUN_DIR/train.jsonl --validation RUN_DIR/validation.jsonl --config RUN_DIR/config.json --model models/TinyLlama-1.1B-Chat-v1.0 --output RUN_DIR/adapter --allow-unreviewed --qlora --audit-output RUN_DIR/token-audit.json
python -m research.run_exploratory --run-dir RUN_DIR --limit 10
```

Preparer loại câu có placeholder chưa hoàn thiện, câu sai schema và nguồn không đủ
làm chứng cứ; ghi rõ từng mẫu loại trong manifest. Train/validation tách theo chunk
nguồn, seed 42. Không sửa kho `research/reviews` hay tệp nguồn.

Runner dùng chung model nền, yêu cầu sinh, seed và decoding cho C0/C1/C2/C3.
C0/C1 không có adapter; C2/C3 nạp adapter vừa huấn luyện. Chỉ C1/C3 có ngữ liệu trong
prompt. Profile này dùng keyword retrieval theo bài, 700 ký tự context và tối đa
768 token đầu ra. Toàn bộ lỗi JSON/schema/runtime và đầu ra bị giới hạn token được
lưu; không loại các lượt thất bại khỏi mẫu số.

## Đọc kết quả

Trong RUN_DIR có snapshot dữ liệu, config, manifest SHA-256, token audit,
adapter/training_manifest.json, c0c3-10.jsonl và c0c3-10.summary.json.
Mặc định chạy 10 yêu cầu mỗi cấu hình theo 10 ID pilot đã khóa, đủ 6 chủ đề.
Có thể chọn `--limit 40` để chạy toàn bộ bộ yêu cầu, hoặc số khác từ 1–40.
Tệp kết quả đã tồn tại không bị ghi đè.

Nếu bị ngắt, tiếp tục bằng `python -m research.run_exploratory --run-dir RUN_DIR --limit 10 --resume`.
Runner kiểm tra thứ tự yêu cầu, hash dữ liệu/model/adapter, thư viện và mã suy luận;
chỉ chạy lượt còn thiếu. Thực nghiệm đã hoàn thành được giữ nguyên khi chạy lại
`--resume`. Nội dung cuối tệp bị ghi dở được báo lỗi để phục hồi, không tự bỏ dòng.

Các số đo tự động phản ánh cấu trúc JSON, kiểm tra mốc thời gian/citation và tài
nguyên. Độ đúng ngữ nghĩa, chất lượng sư phạm và hiệu quả học sinh chưa được đánh
giá. Không có retrieval gold đã duyệt thì không công bố Recall/MRR như kết quả gold.
Đây là đánh giá sinh câu trên cùng miền SGK, không phải tập kiểm tra factuality
độc lập. Bộ khôi phục hiện chỉ có 42 câu trắc nghiệm hoàn chỉnh để train/validation;
18 câu tự luận còn placeholder bị loại. Thiết kế 40 yêu cầu vẫn gồm cả trắc nghiệm
và tự luận, nên cần ghi rõ giới hạn dữ liệu này khi so sánh.

Luồng pilot/full gốc vẫn giữ tiêu chí GO/NO-GO. Lần chạy exploratory không tự cấp
GO hoặc kế thừa kết quả huấn luyện cũ.

## Phiên quiz

Quiz yêu cầu JWT, mã phiên ngẫu nhiên, chủ phiên, đề và nhóm được server lưu tại
`DATA_DIR/quiz_sessions`. Kiểm tra thành viên/đề giao khi bắt đầu và nộp; thời gian
do server đo. Nộp lại cùng đáp án trả cùng kết quả, không nhân bản lịch sử; đổi đáp
án sau khi nộp bị từ chối. Phiên và đáp án tạm được tiếp tục sau tải lại trang trong
cùng tab/tài khoản. Bài nhóm không giới hạn thời gian có thời hạn lưu phiên 24 giờ.
Kho JSON được khóa trong một tiến trình; cấu hình triển khai hiện dùng một worker.
