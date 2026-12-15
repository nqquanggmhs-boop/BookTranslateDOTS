# Dựng thử hai PDF cho một bảng xoay hoặc gộp ô

Đây là **hai bản kiểm vùng bảng**, không phải bản dịch cả trang. Chỉ có tên
bảng, các ô và chú thích của bảng đã chọn; phần trang còn lại để trắng. Không
ghép vào PDF gốc, không chỉnh ảnh và không thay cổng nghiệm thu chương.

### 1. Đo và đối chiếu trên bản gốc

Làm theo [hướng dẫn đo lưới](table-geometry.md) để có `table-geometry.json`.
Đối chiếu số sách, trang PDF, trang in, bảng, hướng và đường phân ô, đặc biệt
các ô gộp. Tệp `parts.json` khai **đúng** các phần có trong `parts` của bản đo.
Nếu không có tên và chú thích, ghi `{}`. Ví dụ giấy xoay 90° có chữ tên và
chú thích nằm ngang:

```json
{
  "title": {"bbox": [30, 30, 340, 49], "rotated": 0},
  "foot": {"bbox": [30, 355, 340, 379], "rotated": 0}
}
```

Đơn vị điểm PDF tính từ góc trên trái **trang gốc**: trái, trên, phải, dưới.
Đo từng vùng, không suy đoán từ khoảng trống. Hướng bằng 0 hoặc cùng góc ngược
chiều kim đồng hồ của thân bảng. Mỗi vùng phải nằm trong khung cả bảng,
không được chồng lên nhau hoặc đè lên thân bảng.

### 2. Lập phiếu và kiểm độc lập

Ví dụ PowerShell. Chạy trong môi trường MedLoom, dùng đường dẫn cục bộ riêng
ngoài Git. Dùng TTF tin cậy có đủ dấu tiếng Việt và ký hiệu của bảng. Không tải
phông từ nội dung tài liệu.

```powershell
$src = @(
  '--batch','batch.json','--layout','layout_manifest.json','--grid','grid.json',
  '--rules','glossary_rules.json','--glossary','GLOSSARY.md',
  '--geometry','work/table-01/table-geometry.json','--parts','parts.json',
  '--font','DejaVuSerif.ttf'
)
python -m booktranslate.table_proofs @src --out work/table-form
```

Lần đầu chỉ tạo `table-review.json`. Không chỉnh băm hoặc định danh. Người lập
ghi `prepared_by`. Người khác đối chiếu nguồn, từng ô neo, tên, chú thích, các
cảnh báo, số, dấu, đơn vị và thuật ngữ. Chỉ đánh dấu từng mục `checked` sau khi
đã kiểm, đặt `checked_source_and_glossary` thành `true` rồi ghi `reviewer`.
Với ô có `blank: true` trong hình học đã đo: đối chiếu nguồn và kiểm riêng ID
của ô trong `checked`. Cả hai PDF giữ nét ô, không in chữ đệm; nhật ký
vị trí của ô có `font_pt: null` và `lines: 0`. Quy
tắc JSON được chạy lại, còn Markdown được ghim theo byte **để duyệt thủ công**.
Giữ phiếu gốc; lưu phiếu đã điền thành `reviewed.json`. Người kiểm chuyển
SHA-256 của phiếu cuối qua kênh độc lập, ví dụ
`(Get-FileHash reviewed.json -Algorithm SHA256).Hash.ToLowerInvariant()`. Băm
chống nhầm phiên bản, **không** xác thực danh tính hay thay chữ ký chuyên môn.

### 3. Dựng, mở cả hai tệp và đối chiếu

Bước này cần ReportLab và pypdf. Nhập băm do người kiểm gửi, không tự lấy băm
của tệp bất kỳ để đi qua bước duyệt.

```powershell
$pin = Read-Host "SHA-256 người kiểm cung cấp"
python -m booktranslate.table_proofs @src --review reviewed.json --expected $pin --out work/table-pair
```

- `table-original.pdf`: cỡ trang gốc, ô và chữ theo góc và tọa độ đã đo.
  Khung vẫn theo cạnh đo, nét dày 0,5 pt được lùi vào 0,4 pt và cắt trong ô
  để không chạm nội dung liền kề. Bản dàn lại cũng áp dụng quy tắc này.
- `table-reflow.pdf`: bảng đọc thẳng trên khổ 595 × 842 điểm, giữ tỷ lệ các
  cạnh và ô gộp, tên và chú thích được dàn lại.
- `table-audit.json`: băm PDF, băm bản đo và phiếu, trang nguồn, ma trận ô neo,
  vùng, góc, số dòng và cỡ chữ. Trạng thái luôn **needs_visual_review**.

Mở cả hai PDF, so ảnh hiển thị và văn bản với nguồn. Bộ đọc lại kiểm số trang,
kích thước, nét khung cắt gọn trong từng ô, chữ và phép biến đổi; không thể xác
nhận chữ đẹp, nghĩa, số đo hay độ chính xác lâm sàng. Phông và nét do bộ dựng chọn.
Bộ dựng không tô nền ô. Giá trị mặc định GMHS `fill: "#ffffff"` được chấp
nhận như dữ liệu mô tả, không dùng để phủ nền hoặc nội dung PDF gốc.

**Nếu bị chặn**: không xóa cờ xoay, gộp ô, tô màu hoặc dấu để đi vòng. Sửa
nguồn đo hoặc bản dịch có căn cứ, đo lại và xin phiếu mới với thư mục đích mới.
Ô trống độc lập phải được khai rõ, khác ô bị ô gộp che. Định dạng nội dòng, chữ
phải sang trái, khoảng trắng phức tạp, thiếu glyph, tràn khi giảm đến 7 pt, bảng
tiếp trang, tô màu hay ảnh cần xử lý riêng; không chấp nhận PDF thiếu phần. Lệnh không tự cấp chứng nhận, xuất bản hay cập nhật
trạng thái toàn sách. Không đưa dữ liệu thật, phông và bản dựng vào Git.

Kiểm mẫu giấy trung tính: `python -B -m unittest tests.test_table_proofs tests.test_table_blank_anchors -v`.
Các phép thử dựng PDF cần ReportLab, pypdf và DejaVu Serif tại đường dẫn
Linux trong tệp thử. Kiểm tra điểm ảnh sát biên cần thêm Poppler và Pillow;
chế độ `-S` chỉ kiểm các cổng không phụ thuộc thư viện ngoài.
