# Kiểm riêng lớp chữ trên hình PDF

Dùng khi [nhãn Tier 1](label-masks.md) gồm chữ đen tách biệt nhưng viền chữ
khử răng cưa có nhiều mức xám. Đây **chỉ là bản xem trước một hình**. Không
sửa PDF nguồn, không nới điều kiện cho ảnh thuần raster, không thay nhãn bằng
chú giải ngoài hình và không duyệt chương hoặc tạo PDF xuất bản.

## Điều kiện

- Dùng dự án GMHS đã kiểm, PDF cục bộ đúng phiên bản (SHA-256 do người cấp
  nguồn xác nhận), đúng số **trang PDF tính từ 1**, không dùng số trang in.
  Hình phải là bản cắt RGB PNG trực tiếp từ PDFium, không chỉnh, đúng hộp
  điểm tính từ góc trên trái, biên nằm trên lưới 300–600 dpi. Không thay
  bằng ảnh chụp màn hình hay tự điều chỉnh sai lệch điểm ảnh.
- Cần pypdf, Pillow, ReportLab, TTF có đủ ký tự và pypdfium2 hỗ trợ bật/tắt
  đối tượng (đã thử 5.13.0). Chỉ xử lý tài liệu và phông tin cậy, cục bộ.
  Không đưa sách, phông, ảnh hay phiếu thật vào Git.
- Một đối tượng chữ đen riêng cho mỗi nhãn; không gộp nhiều đối tượng.
  Chữ ngang hoặc xoay 90°/270°, không kéo xiên, phải khớp văn bản, hướng,
  cỡ chữ và vị trí nguồn. Hộp đo vừa hai bản chữ: mỗi lề ít nhất 2 pixel,
  không quá một cỡ chữ lớn nhất. Dừng khi có nét hình khác chạm hộp, nền
  không trắng sau khi ẩn chữ, hình lồng, vùng cắt chữ hay tình huống mơ hồ.
  Không dùng OCR tự đoán chữ, không tẩy theo màu. Cần kiểm cả ảnh nhúng:
  công cụ không phát hiện được chữ đóng sẵn bên trong ảnh raster.

## Thao tác (PowerShell)

Thư mục đầu ra phải mới. Mã hình, phông và đường dẫn dưới đây là ví dụ.

```powershell
$pin = Read-Host "SHA-256 tệp nguồn đã đối chiếu, chữ thường"
$src = @(
  '../paper/project.json', '--figure', 'model', '--source', '../source.pdf',
  '--expected', $pin, '--dpi', '360', '--font', '../fonts/Regular.ttf'
)
python -m booktranslate.vector_labels @src --out ../trial
```

PDFium chỉ tạm ẩn chữ trong bộ nhớ, dựng lại và kiểm khôi phục đúng ảnh
ban đầu. Hãy đối chiếu từng nhãn với trang gốc và bản dịch hiện hành:

1. Kiểm `original.png`, `glyphs.png` (chênh lệch do ẩn chữ),
   `underlay.png` (hình không có các nhãn đã đo), `candidate.png` và
   `edit-mask.png` (trắng = phần nét chữ nguồn hoặc đích được phép đổi).
   Ngoài mặt nạ này ảnh phải giữ nguyên từng pixel. Đặc biệt kiểm trục,
   mũi tên, số, dấu, đơn vị và hướng đọc. Giữ nguyên mũi tên (kể cả dạng
   ký tự ASCII), tam giác chỉ hướng, ký hiệu toán học và nét bổ sung như
   dấu gạch phủ. Không đổi thứ tự, số lần lặp hoặc vị trí tương đối so
   với các giá trị và đơn vị. Chỉ chấp nhận các cách viết tương đương đã
   biết như `>=` và `≥`. Không tự đảo ký hiệu theo góc xoay.
2. Sao chép `review.json` thành `reviewed.json`. Người lập ghi `prepared_by`.
   Người kiểm độc lập ghi tên khác vào `reviewer`, chỉ đặt `ink_only` và
   `direction_and_text_checked` thành `true` cho nhãn thực sự đạt.
   Không chỉnh trường khác. Khi còn nghi ngờ hãy dừng, đo hoặc sửa lại.
3. Người kiểm gửi băm tệp đã duyệt qua kênh riêng:
   `(Get-FileHash ../reviewed.json -Algorithm SHA256).Hash.ToLowerInvariant()`.
   Dựng lại với cùng môi trường và kiểm **đúng tệp đã duyệt**:

```powershell
$verified = Read-Host "SHA-256 do người kiểm cung cấp"
python -m booktranslate.vector_labels @src --preview ../trial --review ../reviewed.json --review-pin $verified --out ../checked
```

`mask-receipt.json` chỉ ghi nhận đối chiếu bản xem trước. Băm và tên không
xác thực danh tính hoặc tự chứng minh nội dung đúng. Sau đó có thể [dựng hai PDF
đối chiếu](vector-proofs.md); vẫn phải kiểm từng bố cục và duyệt chuyên môn.
