# Sinh câu trắc nghiệm Lịch sử 12 có ràng buộc nguồn

Tên hướng nghiên cứu: **Nghiên cứu sinh câu hỏi trắc nghiệm Lịch sử 12 có ràng buộc
nguồn bằng mô hình ngôn ngữ nhỏ kết hợp RAG và LoRA.**

Phiên bản triển khai đầu tiên giới hạn ở câu điền mốc năm trong một nhận định SGK.
Dữ liệu đầu vào hiện là corpus OCR/trích xuất 199 đoạn của SGK Kết nối tri thức,
bản mẫu 10/2023. Không diễn giải corpus này thành toàn bộ SGK hiện hành.

Vòng `source-mcq-20261205` được giữ làm chẩn đoán kỹ thuật: phát hiện chỉ dẫn/mảnh
OCR lọt bộ lọc và lỗi LMFE ghi đè alphabet của tokenizer byte-fallback tiếng Việt.
Vòng xác nhận `source-mcq-clean-20261205` dùng dataset `year-cloze-clean-v2`, bộ lọc
chặt hơn và decoder đã có regression test token thực. Hai vòng không gộp số đo.
Đây là xác nhận kỹ thuật trong quá trình phát triển. Một số dạng nhận định đã xuất
hiện khi chẩn đoán vòng đầu; dù test tách nguồn train, không gọi vòng sau là một
nghiên cứu xác nhận độc lập hoàn toàn chưa từng quan sát. Số liệu có tính thăm dò.

## Câu hỏi nghiên cứu

1. RAG có làm tăng tỷ lệ chọn đúng mốc năm theo nguồn trong bộ câu tổng hợp không?
2. QLoRA trên dữ liệu tổng hợp có giảm lỗi phương án, sao chép chỉ dẫn và lệch
   nhận định so với cùng model nền không?
3. Sự kết hợp RAG–QLoRA đạt tỷ lệ qua các kiểm tra tự động nào, với thời gian và
   VRAM bao nhiêu trên GPU 4 GB?

## Dữ liệu không cần gán nhãn thủ công

Tự lấy các câu văn có một mốc năm rõ ràng từ nguồn, che mốc bằng `[NĂM]`, tạo ba
năm nhiễu khác nhau và trộn nhãn đáp án. Lưu đầy đủ nguyên văn, mã đoạn, trang PDF,
trang sách và SHA-256 nguồn. Không lấy câu còn placeholder, mục tiêu bài học hoặc
câu hỏi chỉ dẫn làm dữ kiện. Câu nhiều mốc năm bị loại khỏi profile đầu tiên.

Các cặp instruction/response này là **dữ liệu tổng hợp**, vẫn có đáp án máy tạo
để huấn luyện LoRA; chúng không phải dữ liệu giáo viên phê duyệt. Không tạo thông
tin người duyệt hoặc thay trạng thái `review_required`. OCR và quy tắc chuyển câu
có thể chứa lỗi; nguồn chính thống không tự chứng minh đầu ra chuyển đổi đúng.

Tách train/validation/test theo trang nguồn. Các trang có nội dung trùng hoặc
gần trùng được gộp trước khi tách. Mọi biến thể phương án của cùng dữ kiện nằm
trong một tập. Phân bố bài thực tế và mẫu loại được lưu trong manifest.

Test gồm các dữ kiện không nằm trong train/validation. Câu test và đáp án chuẩn
không đưa vào huấn luyện, chọn checkpoint hay điều chỉnh ngưỡng sau khi đo.
Corpus truy xuất vẫn chứa trang SGK test: đó là nguồn RAG cần tìm, không phải
nhãn test được đưa vào prompt. Chỉ C1/C3 nhìn thấy nguồn truy xuất; C0/C2 nhận
nhận định đã che năm và không nhận đáp án máy tạo.

## Thực nghiệm

| Điều kiện | RAG | Adapter |
|---|---|---|
| C0 | Không | Không |
| C1 | Có | Không |
| C2 | Không | QLoRA tổng hợp |
| C3 | Có | QLoRA tổng hợp |

Cùng checkpoint nền, tokenizer, seed, greedy decoding, giới hạn token và grammar
JSON cho cả bốn nhóm. Từ khóa truy xuất và trích đoạn tập trung được chọn chỉ từ
nhận định đã che năm; không dùng đáp án test để chọn nguồn. Không sửa JSON lỗi
sau khi sinh để tính thành công. Grammar không chứa năm đúng hoặc mã đáp án.

Vì JSON bị ràng buộc khi sinh, tỷ lệ JSON/schema là kiểm tra kỹ thuật, không phải
bằng chứng model đã học tốt hơn. Quy tắc giới hạn prompt/token và mọi lỗi runtime
đều được báo cáo; không bỏ lượt thất bại khỏi mẫu số.

## Chỉ số và giới hạn kết luận

- Chọn đúng năm: nội dung phương án được model chọn bằng năm máy trích từ nguồn.
- Giữ nhận định: câu sinh giữ đúng nhận định đã che mốc; phát hiện lộ đáp án ở stem.
- Phương án: đủ bốn nhãn, năm khác nhau, đáp án thuộc lựa chọn.
- Sao chép chỉ dẫn: phát hiện một số mẫu câu chỉ dẫn trong nội dung sinh; đây là
  bộ lọc bằng quy tắc, chưa bảo đảm bắt được mọi diễn đạt tương đương.
- Hỗ trợ năm trong lời giải: đối chiếu các mốc với nguồn tham chiếu; không thay
  thế đánh giá suy luận/ngữ nghĩa.
- Nguồn: đo tìm lại đúng đoạn gốc trên bộ truy vấn tổng hợp. Không gọi đây là
  Recall/MRR trên gold do giáo viên xác nhận.
- Tài nguyên: latency, token, đầu ra chạm giới hạn, VRAM và kích thước adapter.

Một câu qua các kiểm tra trên chỉ **đạt kiểm tra cơ học trên bộ tổng hợp**. Chưa
kết luận chất lượng sư phạm, tính đúng mọi sự kiện hoặc hiệu quả học sinh. Không
tự đưa câu sinh vào ngân hàng phục vụ kiểm tra thật.

## Tái lập

Từ thư mục gốc, dùng Python trong môi trường GPU đã cài đầy đủ dependencies:
Trên máy hiện tại, executable là `outputs/runtime/c0c3/Scripts/python.exe`.

```powershell
$researchPython = '.\outputs\runtime\c0c3\Scripts\python.exe'
& $researchPython -m research.prepare_source_mcq --output RUN_DIR --model models/TinyLlama-1.1B-Chat-v1.0 --train-limit 128 --test-limit 12
& $researchPython -m research.train_lora --train RUN_DIR/train.jsonl --validation RUN_DIR/validation.jsonl --config RUN_DIR/training-config.json --model models/TinyLlama-1.1B-Chat-v1.0 --output RUN_DIR/adapter --allow-unreviewed --qlora --audit-output RUN_DIR/token-audit.json
& $researchPython -m research.run_source_mcq --run-dir RUN_DIR
& $researchPython -m research.report_source_mcq --run-dir RUN_DIR
```

`RUN_DIR` phải là thư mục mới. Nếu lần sinh bị ngắt, chạy lại runner với `--resume`;
hash dữ liệu, mã, model, adapter, grammar và thư viện phải khớp trước khi tiếp tục.
Thay bất kỳ phần đo nào thì tạo lần chạy mới. Các kết quả exploratory cũ được giữ
riêng; không gộp thành cùng thí nghiệm vì dữ liệu và cơ chế sinh đã thay đổi.
