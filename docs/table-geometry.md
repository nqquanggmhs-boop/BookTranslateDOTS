# Đo và đối chiếu một bảng xoay hoặc có ô gộp

`table_geometry` lập **bản đồ nháp** từ lô GMHS, bản đồ trang gốc, số đo lưới
và quy tắc thuật ngữ. Lệnh không đọc đường dẫn PDF do bộ cũ ghi lại, không sửa
ảnh hoặc bản dịch, không dựng PDF và không cấp biên nhận duyệt. Không xóa
`rotated` hoặc thông tin ô gộp để đi qua đường nhập bảng chữ nhật.

## Số đo do người kiểm tra cung cấp

Mở trang gốc và xác định **thân** bảng (`body_bbox`), không dùng khung cả bảng
(`bbox`, có thể chứa cả tên và chú thích). Trên bản đọc thẳng, đo từng đường
phân cách theo **điểm PDF**, gốc ở góc trên trái của thân bảng. Không chia đều.
Ví dụ thân bảng [30, 50, 150, 350] xoay 90° có kích thước đọc thẳng 300 × 120:

```json
{
  "schema": 1,
  "page": 3,
  "table": "sheet",
  "rotated": 90,
  "x_edges": [0, 70, 195, 300],
  "y_edges": [0, 30, 80, 120],
  "batch_sha256": "THAY_BANG_SHA256_CUA_LO",
  "layout_sha256": "THAY_BANG_SHA256_CUA_BAN_DO"
}
```

`page` là số trang PDF từ 1, `table` là ID vùng trên trang, **không phải**
số bảng in hoặc UID có đuôi `_rows`. `rotated` là góc quay ngược chiều kim đồng hồ
của bảng khi đặt lại lên trang gốc (0, 90 hoặc 270). Hai băm SHA-256 viết thường
phải khớp đúng byte tệp đã dùng khi đo. Trên PowerShell dùng
`(Get-FileHash -Algorithm SHA256 batch.json).Hash.ToLowerInvariant()`, làm tương tự
với bản đồ. Để mọi tệp thực và thư mục xuất **ngoài Git**, mỗi lần một đích mới.

```sh
python -m booktranslate.table_geometry batch.json --layout layout_manifest.json --grid grid.json --rules glossary_rules.json --out work/table-01
```

## Đọc kết quả

- `table-geometry.json` giữ nguyên văn nguồn và dịch, tiêu đề, chú thích cuối bảng,
  số trang in, số trang PDF, cảnh báo và băm bốn đầu vào. Đây là dữ liệu riêng.
- `cell_rowspans` và `cell_colspans` trong bản đồ gốc là danh sách bộ ba
  **[hàng từ 0, cột từ 0, độ dài ≥ 2]**. Nếu lô có khai thông tin này, nó phải khớp.
  Chỉ ô neo chứa chữ. Ví dụ `[0, 1, 2]` ở `cell_colspans` gộp cột 2–3 ở dòng 1:
  chỉ có một bản dịch, ô thứ ba phải là `""` trong cả hai ngôn ngữ.
- Chỉ khi đối chiếu nguồn thấy ô độc lập thực sự để trống, khai thêm
  `blank_anchors` trong tệp đo, ví dụ `[[2, 1], [5, 4]]`. Tọa độ hàng và cột
  tính từ 0, sắp xếp từ trên xuống rồi trái sang phải trong lưới đọc thẳng.
  Mỗi tọa độ là một ô chưa gộp, có đúng chuỗi rỗng `""` cả trong nguồn lẫn
  bản dịch. Ô bị phủ bởi ô gộp không được khai là ô trống. Không bỏ chữ hoặc
  dùng dấu cách để đánh dấu. Nếu không có ô trống đã kiểm, bỏ hẳn trường này.
- `cells` liệt kê mỗi ô neo một lần với `row` và `col` **từ 1**, `rowspan`,
  `colspan`, `upright_bbox` cục bộ và `bbox` trên trang gốc (gốc trên trái).
  `slots` trỏ từng vị trí lưới về ID ô neo, không sao chép chữ vào ô bị phủ.
  Ô độc lập đã khai trống có ID riêng, khung đo riêng và `blank: true`.
- Trên trang đang xét, mỗi phần bảng phải trỏ về đúng ID vùng bằng đuôi
  `_rows`, `_title` hoặc `_foot`. Không bỏ qua phần không xác định được bảng;
  số bảng đã khai không được trùng với vùng bảng khác trên cùng trang.
- Dấu so sánh, phép tính và dấu điện tích trong tiêu đề, ô và chú thích được
  đối chiếu cả khi đứng một mình. Chỉ coi các cách ghi tương đương rõ ràng là
  giống nhau (ví dụ `>=` và `≥`); không thay dấu bằng diễn giải, không đổi
  vị trí chỉ số trên/dưới và không sửa nguyên văn đầu vào.
- Đối chiếu thủ công cạnh lưới, hướng, ký hiệu, từng ô và chú thích với nguồn.
  Băm khớp không chứng minh số đo đúng. Trạng thái duy nhất là
  `needs_geometry_review`; không dùng kết quả để đánh dấu đã kiểm hình hay chuyên môn.

Chỉ nhận một bảng văn bản đủ bản dịch, lưới tối đa 1.024 vị trí, khoảng cách
cạnh ít nhất 1 điểm. Mã thoát 2 nếu có ô trống chưa khai đúng, bảng tiếp trang đã
đánh dấu, thông tin mâu thuẫn, ảnh, ký hiệu/đơn vị được kiểm phát hiện thay đổi
hoặc hình học không hỗ trợ. Kiểm số, dấu, thuật ngữ có giới hạn như các bước
QA văn bản và hình; không đoán nghĩa. Chưa nối bản đồ này với bộ dựng hai
PDF hoặc cổng duyệt hình; đường nhập chuẩn vẫn từ chối bảng phức tạp.

Chạy mẫu giấy trung tính: `python -B -S -m unittest tests.test_table_geometry -v`.
