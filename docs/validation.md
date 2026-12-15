# Kiểm thử và giới hạn

Chỉ dùng dữ liệu tổng hợp. Từ thư mục gốc của checkout **sạch**, chạy:

```sh
python -B -m unittest discover -s tests -v
python -B -S -m unittest discover -s tests -v
python -B -m booktranslate check examples/demo/project.json --out work/proof-01
python -B -m booktranslate release examples/demo/project.json --review examples/demo/review.json --out work/release-01
python -B -m booktranslate verify work/release-01
```

Lượt đầu có kiểm thử PDF nếu đã cài pypdf. Lượt `-S` loại bỏ site-packages để kiểm tra lõi không có phụ thuộc; các ca PDF tùy chọn sẽ hiện `skipped`. Không tính ca bị bỏ qua là đã đạt. Lệnh `check` với mẫu phải báo 2 chương, 4 trang, 11 đoạn, 3 học liệu, 0 lỗi và đúng 1 cảnh báo; `verify` trả cùng SHA-256 biên nhận với `release`.

## Những gì được kiểm

- **Intake:** UTF-8, ID, thứ tự/trang, hình bị thiếu hoặc tên không an toàn, cắt caption, bbox, liên kết tượng trưng/hard link, đường dẫn và tên Windows; PDF giả có trang trống và PDF mã hóa.
- **Bộ chuyển đổi:** khối trang Luka, manifest hình đầy đủ, lô GMHS giữ lời dịch, số dấu ngắt và vị trí từng ô; không bỏ qua bảng hoặc hình chưa hỗ trợ.
- **QA:** kiểu trường cũ/mới, Unicode, luật trùng, phân cách số, nồng độ, so sánh, khoảng, số mũ, đơn vị ghép, hoán đổi và mất lần xuất hiện. Kiểm tra literal không phải dịch hay đánh giá tình huống y khoa.
- **Luồng duyệt:** không chấp nhận chuỗi con cắt số, thiếu chứng cứ, thiếu giải thích, dữ liệu thay đổi sau duyệt, dùng nhầm duyệt mẫu, bỏ sót cảnh báo hoặc đổi ảnh dù giữ tên. Thất bại không ghi đè đợt cũ.
- **Đầu ra:** so sánh mẫu chuẩn trong `tests/test_render.py` cho hai cột, liên kết trích dẫn, lời giải từng đáp án, mặt thẻ và cloze. Bản đọc không lộ đáp án từ bản nháp. Kiểm kê phát hiện tệp thêm, thiếu hoặc sửa; dùng `verify --expected` để khóa cả biên nhận.
- **Riêng tư:** `prepare` không sao chép nguyên bộ quy tắc, MCQ hoặc tệp lạ. Kiểm thử ngắt socket cho đoạn `check/release`; CLI không gọi mô hình hay mở URL. Thư mục làm việc và kết quả vẫn có thể chứa nội dung được bảo hộ.

## Điều kiện trước khi dùng nội dung thật

1. Chọn một đợt nhỏ có nguồn được phép dùng. So từng đoạn với nguồn gốc, gồm số trang, cột, nhãn và hình. Không giả định PDF tự tách đúng.
2. Xác minh đúng phiên bản glossary đã nạp, đối chiếu các trường không tự kiểm, các từ chuyên môn, số, đơn vị và chứng cứ. Có người có chuyên môn duyệt, không xem kết quả kiểm tra tự động là chứng nhận.
3. Kiểm tra trực quan trên máy đích và kiểm thử importer riêng nếu có kế hoạch nhập học liệu. Chưa có OCR, overlay, đo hiển thị ứng dụng thật, xuất APKG/EPUB hoặc tích hợp sản xuất.
