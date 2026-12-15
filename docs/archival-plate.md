# Bằng chứng riêng cho ảnh tư liệu JPEG gốc

Đây là kiểm tra **một ảnh tư liệu** ngoại tuyến, không phải OCR, bản dịch trang hay điều kiện để nghiệm thu chương. Không dùng để đổi hình Tier 1 thành Tier 2, xóa tọa độ, thay ảnh trong PDF, hay cho qua một mục đang chờ xử lý. Chỉ dùng PDF tin cậy, đúng ấn bản và SHA-256, trong thư mục riêng ngoài Git.

## 1. Đo ảnh gốc

```sh
python -B -m booktranslate.archival_plate measure source.pdf --expected "$PDF_SHA" --page 3
```

Chỉ nhận trang không xoay với đúng một lệnh đặt JPEG 8-bit opaque DeviceGray hoặc DeviceRGB, không lật, cắt, đổi tỉ lệ, mặt nạ, annotation, lớp hoặc tài nguyên đồ họa khác. Công cụ băm byte JPEG trích nguyên văn và các mẫu điểm ảnh do Pillow giải mã, không đổi kích thước hay màu. Mật độ nguồn hiệu dụng tính từ số pixel và kích thước đặt ảnh (điểm PDF); ảnh nguồn khoảng 200 ppi vẫn là ảnh 200 ppi, kể cả khi phóng lên để đối chiếu. Đây không phải xác nhận màu trên trình đọc hoặc độ rõ của chữ.

Nếu ảnh ghép nhiều tile, có crop/mask, màu Separation/CMYK, vector hoặc chú giải bên ngoài JPEG, tạm dừng. Không lấy JPEG thô thay ảnh như nhìn trên PDF. Cần đường đối chiếu riêng thực sự dựng lại bố cục và màu từ PDF, giữ bằng chứng vùng trang đúng vị trí và nhìn bên cạnh nguồn. Không có tùy chọn nới bộ lọc.

## 2. Đối chiếu và khóa dữ liệu

Người lập và người kiểm nguồn phải khác nhau. Mở đúng PDF gốc, đối chiếu đủ chữ và khung trên ảnh, đọc ngữ cảnh, phân loại và giữ văn bản gốc. Không thêm kiến thức và không đoán chữ hay ngôn ngữ. Sau đó người kiểm lập và ghim SHA-256 cho `scope.json`:

- `schema: 1`, `policy: "historical_facsimile"`, `plate` là ID, `printed` là trang in đã xác minh. `native` là toàn bộ kết quả `measure` chưa sửa.
- `items` theo thứ tự đọc: `id`, `role` (`caption`, `plate_label` hoặc `historical_body`), `source_lang` (`de` hoặc `en` đã kiểm), `source_text` và `bbox` trong ảnh (tọa độ điểm PDF, gốc trên trái). Chú thích chỉ được phép tối đa một dòng kiểm kê, có thể không có. Đoạn tư liệu dài thuộc `historical_body`, không nhập làm chú thích. `counts` đếm cả ba vai trò, kể cả số 0. Nếu không đọc chắc, đặt mục ở `unresolved` và dừng.
- `prepared_by`, `reviewer`, `checked` với từng trường `native_image`, `complete_inventory`, `language`, `roles` đúng; `unresolved: []` chỉ khi đã xử lý mọi điểm vướng.
- `glossary_sha256`, `glossary_rules_sha256` là mã của hai tệp thuật ngữ được giao; `draft_sha256` là mã tệp nháp đã đối chiếu. Tệp nháp gồm `schema: 1`, cùng `plate`, `target_lang: "vi"`, `items` cùng thứ tự, mỗi mục có `id`, `source_sha256` của nguyên văn UTF-8 (không tự thêm xuống dòng), và `vi` do người dịch soạn. Kiểm số, dấu, đơn vị và thuật ngữ có thể chặn lỗi; không đánh giá đủ nghĩa tiếng Đức hay độ chính xác y khoa.

## 3. Tạo bằng chứng, không xác nhận trang

```sh
python -B -m booktranslate.archival_plate evidence source.pdf --expected "$SCOPE_SHA" \
  --scope scope.json --draft draft.json --glossary GLOSSARY.md \
  --rules glossary_rules.json --out plate-evidence
```

Chỉ ghi vào thư mục mới: `native.jpg` là byte gốc và `archival-receipt.json` là biên nhận vùng ảnh. Không tạo PDF dịch, không kiểm chữ trên trang dàn lại, không ghi điểm độ phủ chương và không cho phép phát hành. Giữ ảnh, bản chép, bản dịch và biên nhận riêng tư. Dừng nếu còn đồ họa hoặc văn bản không kiểm kê được.

Vùng đã cắt hoặc có nhiều mảnh ảnh cần [đối chiếu vùng ảnh lưu trữ](archival-crop.md). Luồng đó ghi bằng chứng vùng, không xuất ảnh JPEG nguyên vẹn, không duyệt bản dịch hay xác nhận trang.
