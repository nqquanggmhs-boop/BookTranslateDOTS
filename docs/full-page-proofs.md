# Bản kiểm cả trang có bảng xoay và hình đã dịch nhãn

Đây là quy trình đối chiếu cục bộ, không phải gói đọc hay bản phát hành.
Mỗi lần ghép **một bảng** đứng cuối thứ tự đọc của một trang. Bản dàn lại
giữ bảng thẳng và đủ cỡ chữ trong vùng trống phía dưới cùng trang. Không tự
bỏ ô, giản lược nhãn, chèn trang hay duyệt lâm sàng.

## Khoanh và đối chiếu nguồn trước

1. Lưu PDF gốc chỉ đọc, đúng ấn bản và băm SHA-256 do nguồn tin cậy cung cấp.
   Lưu `batch.json` và `layout.json` **đầy đủ** gồm chữ, chú thích, hình, bảng.
   Ghi riêng trang PDF (từ 1), trang in, số bảng, box vật lý và hướng **của
   vật thể**. Không suy hướng bảng/nhãn từ `/Rotate` của trang.
2. Nếu hình chỉ có nét/văn bản vector hoặc gồm raster nền và chữ vector,
   dùng [`source_crop`](source-crop.md) để dựng nguyên vùng đo thành RGB PNG. Tệp không thay
   PDF gốc hoặc tự nhận dạng/dịch nhãn; xác nhận tất cả nét, nhãn, ký hiệu,
   số, dấu và đơn vị trên PNG. Tọa độ vùng phải nằm trên lưới
   điểm ảnh ở DPI đã chọn. Nếu không khớp thì dừng và đối chiếu lại phép đo,
   không xén hoặc phóng lại ảnh để hợp thức hóa.

```powershell
python -m booktranslate.source_crop source.pdf --expected SHA_PDF --page 8 --bbox 10 10 250 130 --dpi 360 --out private-crop
```

   Giữ nguyên byte `crop.png` khi nhập asset và để `crop-receipt.json` vào
   `{"schema":1,"figures":{"MODEL_UID":{...receipt...}}}` trong
   `plate-sources.json`. Nếu trên trang không có hình dùng `figures:{}`.
   Khi ghép, công cụ dựng lại qua PDFium từ **đúng PDF gốc** và đối chiếu
   từng crop với băm asset của bản kiểm. Việc crop không cấp quyền xóa nhãn:
   cần kiểm vùng xóa độc lập. Ảnh dính nét, nhãn 45°, lớp phủ phức tạp hoặc
   nền không tách được thì **ghi hold**, giữ hình nguyên trạng. Không hạ Tier 1
   vì bộ mask chưa hiểu vùng khử răng cưa của chữ vector. Với Tier 2 thật sự,
   cần bản gốc ≥300 DPI không sửa điểm ảnh và danh mục đủ nhãn (ID, chữ, vùng
   nguồn, chữ Việt, dấu và đơn vị), lý do giao thoa hoặc không tách được và
   cả hai phiếu duyệt. Bộ nhập GMHS hiện chưa có luồng key này cho hình có
   ứng viên nhãn; không xóa nhãn hoặc dùng bản chỉ có caption để đi qua.
   Bản crop chuẩn có thể giữ dải xám quanh glyph; giữ nguyên RGB, cần kỹ thuật
   che từng glyph trên vùng đo và bằng chứng bất biến ngoài vùng nếu muốn
   dịch trực tiếp. Không được ép trắng đen toàn ảnh.
3. Dùng [bản đo và hai bản kiểm bảng](table-proofs.md) trên **toàn bộ** batch
   và layout nói trên để tạo `table-geometry.json`, `table-review.json`
   đã được người thứ hai duyệt, `table-audit.json` và hai PDF vùng bảng.
   Ghi riêng ô trống nếu có, không tự biến ô gộp thành ô trống, không chèn
   dữ liệu hay dịch chú giải không có nguồn.
4. Tách bảng đo để tạo bản kiểm phần xung quanh. Chỉ bỏ đúng bảng nói trên,
   giữ tất cả vùng và đơn vị khác, nguồn đã đo và cả hai tệp thuật ngữ:

```powershell
python -m booktranslate.page_compose --partition-only --batch batch.json --layout layout.json --geometry table-geometry.json --out surrounding
```

   Nhập `surrounding-batch.json` và `surrounding-layout.json` vào dự án
   đối chiếu. Làm [quy trình hai bố cục](proof-bundle.md) và dùng các phiếu
   mặt nạ đã ghim nếu có nhãn xoay/đa dòng. Chỉ tạo **preview**, không lấy
   đầu ra này làm bản phát hành vì bản preview chưa có bảng.

## Ghép và kiểm lại hai PDF

Chọn `--reflow-top` (điểm nguyên từ mép trên), dưới **hết** chữ, đường kẻ và
vùng ảnh của phần xung quanh. Vùng trắng bên trong một hình không phải chỗ
trống. Đặt nguyên cỡ bảng, không thay độ phóng. Các đường dẫn ví dụ đều là cục bộ ngoài Git.

```powershell
$src = @(
 '--source-pdf','source.pdf','--batch','batch.json','--layout','layout.json',
 '--geometry','table-geometry.json','--base-plan','plan.json','--base-audit','preview/proofs/layout-audit.json',
 '--base-summary','preview/summary.json','--base-scope','scope.json',
 '--base-project','surrounding-job/project.json','--base-label-index','label-index.json',
 '--base-original','preview/proofs/original.pdf','--base-reflow','preview/proofs/reflow.pdf',
 '--table-audit','table-pair/table-audit.json','--table-review','table-review.json',
 '--table-original','table-pair/table-original.pdf','--table-reflow','table-pair/table-reflow.pdf',
 '--grid','grid.json','--rules','glossary_rules.json','--glossary','GLOSSARY.md',
 '--table-parts','parts.json','--font','DejaVuSerif.ttf',
 '--plate-sources','plate-sources.json','--reflow-top','260'
)
python -m booktranslate.page_compose @src --out reconcile
# Người thứ hai điền một bản sao từ reconcile/composition-scope.json rồi chuyển SHA riêng:
python -m booktranslate.page_compose @src --scope signed-composition-scope.json --expected SHA_SCOPE --out composed
```

Lệnh dựng lại hai PDF **phần xung quanh** qua cùng bộ dựng và dự án rồi
so byte PDF, bản kiểm và tóm tắt; cũng chạy lại hai bản vùng bảng và so byte.
Dùng cùng môi trường và phông TTF đã duyệt. Nếu dùng nguồn mặt nạ cũ, bỏ
`--base-label-index` và nhập `--base-masks`; nếu không có mặt nạ, bỏ cả hai.
Thêm `--base-italic`, `--base-bold`, `--base-bold-italic` nếu preview dùng
các phông đó. Không dùng bản v1 hoặc preview đã ký để thay đầu ra này.
Người kiểm đối chiếu từng vùng, crop PNG, băm, trang nguồn và thuật ngữ trên phiếu. Giữ nguyên trường `scope`; người chuẩn bị và người kiểm phải khác
nhau. Điền `checked_against_full_source` chỉ sau khi đối chiếu cả trang,
không chỉ bảng. Sau khi ghép, **mở và kiểm lại hai bản** ở 300 DPI với trang
gốc, gồm thứ tự đọc, kích thước chữ, nhãn, bảng, chú giải, dấu, đơn vị và
nội dung trước/sau bảng. Giữ băm và checklist riêng. Đọc lại tự động ở
144 DPI kiểm vùng chèn không có mực cũ, chữ và số trang không mất, điểm ảnh
trong vùng bảng khớp và bên ngoài không đổi. Điều này không thay kiểm trực
quan, nội dung, kiểm lâm sàng hoặc chuẩn bản in.

### Dừng và ghi vùng chưa được hỗ trợ

- Không đủ chỗ ở bản dàn lại: ghi trang PDF, trang in, ID bảng, số hàng, vùng
  cần thêm, gắn hai PDF vùng bảng riêng là **chưa ghép/chưa duyệt**. Đề nghị
  một trang dàn tiếp có liên kết rõ với trang nguồn, hoặc bảng chia đã đo
  (không chia ô gộp sang hai trang, lặp tiêu đề phải được ghi). Không đánh dấu
  chương xong; chưa có ghép tiếp trang tự động.
- Bảng nằm giữa các đoạn đọc, nhiều bảng phức tạp trên cùng trang, bảng kéo
  dài nhiều trang, hình không có crop chứng minh nguồn, ô/xuống dòng khác
  nguồn, màu và bố cục không đo được: dừng, xác minh và giữ dữ liệu gốc.
- Phiếu vùng từ một bộ dựng khác, kể cả lớp Tier 2 hay mặt nạ vector chưa
  tích hợp, không được ghép theo quy trình này.
- `needs_combined_visual_review` **chỉ** là bản kiểm ghép. Công cụ không ghi
  gói v1 hoặc xác nhận sách hoàn chỉnh. Giữ tài liệu tác quyền, bản đo và
  sản phẩm trong thư mục riêng, không đưa lên Git.

Cần pypdf, ReportLab, Pillow, PDFium và TTF cục bộ cho các bước dựng. CI
chỉ dùng thư viện chuẩn có thể bỏ qua kiểm PDF; không tính là pass dựng
hai bố cục.
