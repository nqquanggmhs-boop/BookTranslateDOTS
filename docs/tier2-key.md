# Hình Tier 2: giữ nguyên ảnh, đối chiếu từng nhãn bằng khóa song ngữ

Chỉ dùng khi người kiểm nguồn xác định chữ **thật sự không thể tách khỏi hình**
mà không làm hỏng thông tin. Không dùng vì bộ dựng chưa hỗ trợ vector, không
đủ thời gian, hoặc mặt nạ Tier 1 chưa đạt. Không bỏ nhãn khỏi lô cũ để nhập lại.

Đây là hai **bản kiểm vùng hình** trên trang trống, không phải hai bản dịch
toàn trang. Công cụ không sửa ảnh, không đặt chữ đè lên hình, không nối tự
động vào `proof_bundle`, không duyệt chuyên môn, không mở khóa phát hành.

Nếu không có chỗ trống đã kiểm, **không bịa tọa độ**. Dùng [trang đối chiếu riêng](tier2-companion.md) và giữ nguyên PDF nguồn.

## Chuẩn bị ngoại tuyến

1. Dùng [source_crop](source-crop.md) để lấy PNG RGB 300–600 DPI và biên nhận
   từ PDF có SHA-256 đã đối chiếu. Dùng đúng PNG đó khi [nhập GMHS](gmhs-visual.md).
   Giữ nguyên thông tin và nhãn đã có. Chỉ nhận một `figure_caption` chưa phân
   tầng (`tier: null`, không có ứng viên Tier 1), không phải bảng, không chia
   chú thích. Bổ sung `GLOSSARY.md` và quy tắc đã kiểm vào dự án, chạy
   `booktranslate check` và lấy `fingerprint` của kết quả đã xử lý hết lỗi.
2. Người dịch lập `key.json`: `schema: 1`, `figure` là ID chú thích hình,
   `labels` là danh sách **theo đúng thứ tự nguồn**. Mỗi phần tử có đúng
   `id`, `text_en`, `text_vi`. Ví dụ trung tính:
   `{"id":"line","text_en":"Blue line","text_vi":"Đường xanh"}`.
   Không gom nhiều nhãn thành một. Dùng chữ thuần; giữ dấu, chỉ số, đơn vị.
   Giữ nguyên mũi tên, dấu so sánh, ký hiệu hướng và vị trí tương đối với số, đơn vị và dấu.
   Người kiểm vẫn phải xác nhận mũi tên chỉ đúng đối tượng trong bản dịch.
3. Người kiểm nguồn **khác người dịch** xem PDF cạnh PNG và kiểm đủ nhãn,
   đường kẻ, màu, vị trí, caption, nghĩa, thuật ngữ và vùng trống cho khóa.
   Lập `scope.json` với các trường sau, chỉ xác nhận sau khi đối chiếu:

| Trường | Nội dung bắt buộc |
|---|---|
| `schema`, `figure`, `tier` | `1`, ID chú thích, số nguyên `2` |
| `policy`, `reason` | `inseparable_photo`, `chemical_structure` hoặc `overlapping_graph`; ghi lý do cụ thể bằng lời |
| `crop` | Toàn bộ đối tượng JSON trong `crop-receipt.json`, không sửa trạng thái hay làm tròn số |
| `labels` | Danh sách gốc độc lập, mỗi dòng có `id`, `text_en`, `bbox` và `role` là `label`, `axis`, `legend`, `tick` hoặc `unit` |
| `observed_labels` | Số nhãn đếm từ bản gốc, từ 1 tới 512; từng ID duy nhất trong dự án |
| `key_bbox` | Khung trống đã đo, không đè ảnh, chú thích hay nội dung khác |
| `assessment_sha256`, `glossary_sha256`, `key_sha256` | Lần lượt là `fingerprint` ở bước 1, SHA-256 của `GLOSSARY.md` và `key.json` |
| `prepared_by`, `reviewer` | Định danh người dịch và người kiểm nguồn |
| `checked_inseparable`, `checked_inventory`, `checked_glossary`, `checked_key_space` | Từng xác nhận phải là `true`; tạm dừng nếu còn nghi vấn |
| `unresolved` | Danh sách vấn đề; chỉ nhận `[]` |

Mọi hộp là `[trái, trên, phải, dưới]` theo điểm PDF tính từ góc trên trái
trang gốc. Hộp nhãn phải nằm trong hình và được phép chồng nhau; chỉ dùng
để kiểm nguồn. Mỗi nhãn có thể bị sót khi đọc ảnh và lô nhập có thể thiếu
tọa độ văn bản. Công cụ không thay thế việc đếm, kiểm nghĩa hoặc đo chỗ trống.

## Đối chiếu hai bản thực tế

Cần ReportLab, Pillow, pypdf, pypdfium2 và một phông TTF đủ ký tự. Dùng
SHA-256 chữ thường nhận riêng từ người duyệt. Không lấy mã từ chính tệp
chưa kiểm để tự duyệt. Tên và SHA là bằng chứng đối chiếu, không xác thực
danh tính. Thư mục đầu ra phải mới; chỉ làm trong thư mục riêng ngoài Git.

```sh
python -B -m booktranslate.tier2_key paper/project.json \
  --source-pdf input.pdf --scope scope.json --expected "$SOURCE_PIN" \
  --key key.json --font normal.ttf --out preview
```

Mở cả `tier2-original.pdf` và `tier2-reflow.pdf` cạnh nguồn. Bản đầu giữ
nguyên vị trí ảnh và khung chú thích; bản sau đặt ảnh và khóa trên trang
đọc riêng. Cả hai giữ chữ gốc trên hình, dịch caption, liệt kê EN : VI ngoài
ảnh. Tràn khung, thiếu ký tự, băm sai hoặc thay đổi điểm ảnh đều phải xử lý
trước khi thử lại. Hãy giữ cùng môi trường dựng cho hai lần kiểm.

Người thứ ba kiểm từng nhãn, caption, màu, độ rõ, vị trí, dấu, đơn vị và cảnh
báo. Sao `tier2-review.json` thành `preview/checked.json` bên cạnh hai PDF.
Điền `reviewer`, xác nhận từng ô `checked` và `checked_unchanged_art` của
**cả hai** bản, cùng `checked_warnings`. Không đổi trường khác, không ký nếu
còn vấn đề. Gửi mã SHA-256 của tệp đã kiểm qua kênh độc lập.

```sh
python -B -m booktranslate.tier2_key paper/project.json \
  --source-pdf input.pdf --scope scope.json --expected "$SOURCE_PIN" \
  --key key.json --font normal.ttf --out evidence \
  --review preview/checked.json --review-pin "$VISUAL_PIN"
```

Lần hai dựng lại từ nguồn, đọc vị trí/chữ/điểm ảnh trong PDF và so từng
byte với hai tệp đã kiểm. `region_checked` trong `tier2-receipt.json` chỉ áp
dụng cho vùng đó, `placement: side_key`, `book_approved: false`. Đừng ghi
nhận là thay chữ trực tiếp. Vẫn cần ghép trang, kiểm toàn trang và duyệt
chuyên môn riêng. Kiểm thử trung tính: `python -B -m unittest tests.test_tier2_key -v`.
