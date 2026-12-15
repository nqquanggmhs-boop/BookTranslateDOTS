# Bản kiểm cả trang có bảng, dòng đầu trang và số trang in

Chỉ dùng khi **toàn bộ** nội dung trang gồm đúng một dòng đầu trang,
một số trang in, một bảng chữ hình chữ nhật có tiêu đề, các ô và chú thích
liên kết cùng trang. Không cắt mất văn bản xung quanh để vừa khuôn này.
Có đoạn khác, hình khác, đường trang trí, phông không đúng hoặc không rõ
thứ tự đọc thì giữ nguyên nguồn và dừng. Đây không phải lệnh xuất bản.

## Thao tác cục bộ

1. Đo vùng chữ, ô trống, mép ô, hướng bảng và trang như
   [bản kiểm bảng](table-proofs.md). Dùng đúng PDF, hai tệp thuật ngữ, TTF
   và SHA-256 từ nguồn đã đối chiếu. Trong batch và layout chỉ có một trang,
   một vùng bảng; ba đơn vị theo thứ tự tiêu đề, thân, chú thích. Dòng đầu
   và số trang được kiểm trực tiếp trên PDF, không nhập thành đoạn giả.
2. Dựng phiếu. Hai bản thử trong bộ nhớ chỉ nhằm tính tọa độ, không được
   xuất ra ở bước này. Không đổi giá trị băm hay thông số để qua lỗi.

```powershell
$sheet = @(
  '--batch','batch.json','--layout','layout.json','--grid','grid.json',
  '--rules','glossary_rules.json','--glossary','GLOSSARY.md',
  '--geometry','table-geometry.json','--parts','parts.json',
  '--font','Regular.ttf','--italic','Italic.ttf',
  '--source-pdf','source.pdf','--source-sha256','SHA256_NGUON'
)
python -m booktranslate.table_furniture @sheet --out inspect
```

   Luôn kiểm liên kết. Nếu các tên đích riêng cùng trỏ một điểm chung thì
   đọc [quy tắc đối chiếu lại đích](table-links.md), thêm
   `$sheet += @('--shared-note-map','map.json')` **trước cả hai lần chạy**
   khi đã kiểm nguồn. Không truyền bản đồ cho đích trực tiếp đã chính xác.
3. Người kiểm khác người lập đối chiếu cả trang nguồn, từng ô, ký hiệu,
   thuật ngữ, đích bấm, dòng đầu, số trang in, thứ tự đọc, màu và đường kẻ.
   Xem `frame`, `source_links` và `plan` của cả hai bản. Trên một bản sao
   của `inspect/sheet-review.json`, chỉ điền `prepared_by`, `reviewer`,
   `checked_source_and_glossary` và từng mục `checked` sau khi đã kiểm.
   Nhận SHA-256 bản đã điền từ người kiểm qua kênh riêng. Mã băm chống
   thay đổi, không xác thực danh tính người kiểm.

```powershell
python -m booktranslate.table_furniture @sheet --review checked.json --expected SHA256_PHIEU --out pair
```

4. Mở `sheet-original.pdf` (đúng khổ, vị trí và hướng đã đo) và
   `sheet-reflow.pdf` (595 × 842 pt, bảng thẳng). Cả hai giữ dòng đầu và
   số trang nguồn tại chỗ. Tên tệp và tiêu đề PDF phân biệt hai bản chưa
   duyệt, không chèn chữ vào lề. Kiểm thủ công ở 300 dpi, bấm từng dấu,
   đọc lại từng dòng và đối chiếu `sheet-audit.json`. `needs_visual_review`
   không phải xác nhận nội dung hay lâm sàng, không đủ để chốt chương.
   Giữ nguồn, phiếu và kết quả trong thư mục riêng ngoài Git.

## Ranh giới kiểm chứng

- Trang không xoay (mỗi cạnh tối đa 900 pt); bảng có thể xoay. Chấp nhận
  hai đối tượng chữ ngang cùng dòng, từ trái sang phải ở 41 pt trên cùng,
  phông thường nhúng, cỡ 7–16 pt. Tên phông trùng không đủ: dùng TTF đã
  ghim để dựng lại từng nét chữ theo hướng, tọa độ, cỡ và màu đã đọc.
  Bản dựng nguồn phải khớp nguyên ảnh nguồn tại hai độ phân giải, không
  che vùng chữ trong phép kiểm này. Lỗi glyph, nét chữ chồng nhau hoặc
  đặc tính phông không dựng lại chính xác đều dừng. Phải khớp số trang in, không
  tràn khi dàn lại. Vùng bảng từ 45 pt trở xuống.
- Mỗi ô đơn có đúng một nền sáng đặc và đủ cạnh. Mỗi đoạn kẻ chung thẳng,
  rộng 0,2–1 pt, nối nút lưới đã đo, không trùng cạnh. Trong PDF nguồn,
  đầu trang và số trang đi trước các nền, tiếp theo là nét, cuối cùng là
  chữ bảng theo thứ tự đọc. Dừng với ô gộp, cắt xén, trong suốt, đối tượng
  lạ, sai dạng chữ hoặc cỡ chữ không vừa. Không tô đè, không sao chép
  stream, tài nguyên phông, thao tác hay chú giải nguồn vào bản dựng.
- PDFium đọc lại đối tượng, chữ, đích bấm và RGB tại 144/288 dpi. So sánh
  chính xác ngoài vùng bảng của bản gốc, và cả phần tĩnh của bảng ngoài
  khung mực chữ nguồn/đích; nới một điểm ảnh để tránh cắt răng cưa khi
  **so sánh**, không nới quyền vẽ. So dải đầu trang ở cả hai bản, không
  cho nội dung khác ở lề. Bản dàn lại tính cả nửa bề rộng nét ở mép.
- `python -B -m unittest tests.test_table_furniture -v` dùng **bảng giấy
  giả lập**, ReportLab, pypdf, PDFium, Pillow, DejaVu Sans, MuPDF và Poppler.
  FontTools chỉ để tạo phông thử có glyph khác hình nhưng trùng tên; không
  phải thư viện của lệnh dựng.
  Cần PyMuPDF và PDFium 5.13 trở lên khi đối chiếu lại đích dùng chung.
  Kiểm bằng Poppler độc lập với PDFium. Không coi test tùy chọn bị bỏ qua
  ở CI không có thư viện PDF là bằng chứng dựng sách thật.
