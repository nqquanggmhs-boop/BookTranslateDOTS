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

## Bằng chứng nhập PDF riêng (#12)

Lượt lõi `-S` **không** kiểm chứng bộ nhập PDF. Trên mốc triển khai có **3** ca tùy chọn chỉ cần `pypdf` (không còn là 2): tệp hỏng và dọn đầu ra; dải trang, ID, trang trắng và mã hóa; lệnh `init` cảnh báo số trang đơn độc và chặn trang chỉ có ảnh. Không gộp các ca này với kiểm thử dựng hình, hai bố cục PDF hoặc duyệt chuyên môn.

Trước khi gộp thay đổi liên quan đến nhập PDF, ghi vào PR mã commit đã kiểm, môi trường, tên ba ca và kết quả. Khi bước CI tùy chọn chưa chạy, cần bằng chứng cục bộ ở đúng phiên bản. Dùng Python 3.12, checkout sạch và môi trường ảo mới đặt ngoài checkout. Chỉ khâu cài đặt cần tải gói; có thể thêm `--no-index --find-links <thư-mục-wheel>` nếu đã có wheel đã kiểm. Ví dụ trên Linux:

```sh
sandbox=$(mktemp -d)
python -I -m venv "$sandbox/pdf-intake"
py="$sandbox/pdf-intake/bin/python"
"$py" -I -m pip --isolated --disable-pip-version-check install --require-hashes --only-binary=:all: --no-deps -r tools/pdf-intake-requirements.txt
"$py" -B -I tools/check_pdf_intake.py
```

Bước kiểm trả 0 khi cả ba ca chạy đạt, 1 khi thiếu ca, ca bị bỏ qua, lỗi hoặc thất bại dự kiến, 2 khi thiếu hoặc sai phiên bản `pypdf`. Không tính các ca tùy chọn khác là đã chạy. Khi nâng phiên bản, đối chiếu lại SHA-256 của wheel và cập nhật đồng thời tệp khóa và bộ kiểm.

**GitHub Actions:** mặc định không chạy bước bổ sung. Chỉ sau khi kiểm tra ngân sách và mã nguồn, người quản lý có thể đặt biến kho `MEDLOOM_PDF_INTAKE_SHA` bằng đúng SHA đầu nhánh PR đã xem, trước sự kiện `pull_request` cho commit đó. Đổi biến không tự khởi động lượt chạy. Xóa biến khi xong. Chỉ thêm một bước cuối ở Linux, giới hạn 2 phút trong giới hạn 8 phút hiện có; không thêm runner hay quyền ghi. Không bật nếu chưa xác minh được ngân sách. Bước này bị bỏ qua không phải là bằng chứng đạt.
