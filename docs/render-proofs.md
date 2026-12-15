# Dựng hai bản PDF đối chiếu từ một dự án đã dịch

Đây là **bản thử để kiểm**, không thay thế `check`, duyệt độc lập,
`release` hay quyết định chuyên môn. Mô-đun không dịch, không tự nhận diện
nhãn và không lấy ảnh từ mạng. Không đưa tài liệu, font, ảnh hay thư mục
kết quả của dự án thật vào kho. Lệnh chỉ đọc thư mục dự án riêng, tin cậy
và ổn định; chọn thư mục kết quả mới cho mỗi lần chạy.

## Chạy tại máy

Cần môi trường Python 3.12 với **ReportLab** và **Pillow** cài riêng.
Kiểm thử cục bộ dùng ReportLab 4.4.10, Pillow 13.0.0, pypdf 6.21.4
(đọc lại khi kiểm thử) và DejaVu Serif. Không kèm mã phụ thuộc hoặc font.
Dùng các tệp TTF cục bộ có quyền nhúng và có đủ ký tự tiếng Việt, dấu và
ký hiệu; bổ sung `--italic`, `--bold`, `--bold-italic` nếu có thẻ tương ứng.
Các lệnh v1 hiện hữu không cần bộ dựng này.

```sh
python -m booktranslate check private/project.json --out work/check-1
python -m booktranslate.render_proofs private/project.json --layout private/layout.json --inspect-masks --out work/masks-1
# Sau khi người duyệt đối chiếu và hoàn tất mask-reviews.json:
python -m booktranslate.render_proofs private/project.json --layout private/layout.json --font fonts/Regular.ttf --italic fonts/Italic.ttf --mask-reviews work/masks-1/mask-reviews.json --out work/proofs-1
```

- `original.pdf`: mỗi cặp chương/trang **đã nhập** có đúng một trang PDF,
  kích thước theo kế hoạch, đặt chữ/ô bảng/hình tại các vùng đã đo. Các phần
  ngắt cột cùng trang có hộp riêng theo thứ tự `||SPLIT||`.
  Đây là tái tạo theo tọa độ trên trang sạch, **không** lấy PDF gốc làm
  lớp nền, không sao chép chữ ẩn hoặc cố tái tạo mọi chi tiết trang trí.
- `reflow.pdf`: một cột, nối các phần ngắt của cùng đoạn, bảng theo hàng,
  hình đi liền chú thích và bảng nhãn nếu có. Bắt đầu trang mới khi chuyển
  trang nguồn; nội dung dài có thể thêm trang. Dữ liệu cho cả hai bản được
  lấy từ cùng một lần đánh giá dự án, không đọc chữ dịch từ kế hoạch.
- `layout-audit.json`: dấu vân tay bản dịch, SHA-256 của hai PDF, font,
  kế hoạch và ảnh nguồn; danh sách trang nguồn; mỗi UID có danh sách số
  trang đầu ra, bắt đầu từ 1. `flagged` là các UID đã co chữ dưới 78%
  cỡ đề nghị. **Không có cờ không có nghĩa đã đạt QA.** Luôn cần so hình,
  ô bảng, ngắt cột, trích dẫn, ký hiệu, dấu và đơn vị với trang gốc.

## Kiểm riêng vùng nhãn Tier 1

Nếu lô có hình Tier 1, `--inspect-masks` chỉ xuất ảnh trước/sau và biểu
mẫu **chưa xác nhận**, không tạo PDF. Ảnh trước giữ đúng byte nguồn.
Người lập và người kiểm độc lập điền tên riêng vào `prepared_by`,
`reviewer`. Người kiểm **phóng to và đối chiếu** ảnh trước/sau: mỗi
pixel đổi chỉ được là mực chữ cần bỏ hoặc khử răng cưa quanh chữ.
Không được mất nét, chấm, đường chỉ, biểu tượng, nền có ý nghĩa hay chữ
còn sót. Nếu không chắc, giữ `label_ink_only: false`, chỉnh lại vùng
hoặc xử lý thủ công và xin kiểm mới; không đổi tầng để vượt kiểm.
Chỉ sau khi đối chiếu, đặt `label_ink_only: true` cho đúng hình.

Khi dựng PDF, lệnh kiểm lại dấu vân tay bản dịch, mã băm kế hoạch,
nguồn, pixel đã làm sạch và số pixel đổi; mọi thay đổi làm biên nhận cũ
mất hiệu lực. Không ghi đè ảnh gốc. Biên nhận được sao chép vào bộ thử,
mã băm gắn vào metadata của cả hai PDF. Tên là xác nhận cục bộ, không
phải chữ ký mật mã. Kiểm vùng nhãn **không** thay thế kiểm bản PDF có
chữ dịch hoặc thẩm định chuyên môn. Nếu lô chỉ có Tier 2 hoặc không có
hình, bỏ cả bước `--inspect-masks` và tham số `--mask-reviews`.
Ảnh nhúng giữ pixel và kích thước bằng luồng ảnh riêng; không gộp ảnh
chỉ vì dãy byte RGB tình cờ giống nhau.

## Kế hoạch đã đo

Ví dụ tối giản cho một trang có ba đoạn `t` (tiêu đề), `c` (chú thích
gắn ảnh) và `l` (nhãn nằm trong ảnh). Thay dấu vân tay bằng giá trị
`fingerprint` trong `qa.json` **sau khi** kiểm khớp tọa độ với bản đang dịch,
không sao chép một giá trị cũ hoặc đổi băm để bỏ qua kiểm tra.

```json
{
  "schema": 1,
  "fingerprint": "<fingerprint của lần check>",
  "pages": [{
    "chapter": "paper", "page": 8, "size": [510, 690],
    "boxes": {
      "t": [[40, 40, 460, 78]],
      "c": [[40, 304, 460, 340]]
    },
    "figures": {
      "c": {"bbox": [40, 200, 280, 296], "policy": "tier1"}
    }
  }]
}
```

Mỗi trang theo đúng thứ tự nguồn. `size` là rộng, cao. Tất cả tọa độ dùng
pt PDF, gốc trên trái, thứ tự x0, y0, x1, y1; **không** dùng pixel hoặc
tọa độ chuẩn hóa. `boxes` ánh xạ mỗi UID văn bản sang danh sách hộp:
một hộp mỗi phần ngắt; ô bảng có một hộp riêng. `figures` ánh xạ UID
chú thích sang vùng **ảnh**, tách khỏi vùng chữ chú thích. Ảnh RGB hoặc
xám PNG/JPEG có kích thước đúng tỷ lệ và ít nhất 300 dpi tại vị trí in
(sai số làm tròn một pixel). Mỗi hình có một chú thích riêng trên cùng
trang. Nhãn gắn cùng `asset`, kèm `bbox` nguồn theo hệ tọa độ trên.

- `tier1`: mọi nhãn đã kê được đặt trực tiếp ở cả hai PDF. Mặc định chỉ
  làm sạch đúng vùng nhãn rồi đặt lại chữ. Có thể thêm
  `"redactions":{"l":[[80,235,99,253]]}` vào hình để giới hạn thành dải
  hẹp đo thủ công **bên trong** hộp chữ. Chỉ hỗ trợ nền xám/trắng sáng phẳng,
  viền cùng màu nền, chữ triệt sắc tối hơn. Chặn pixel có màu, nền không
  đồng nhất ở viền hoặc vùng không có mực tối. Không đoán khi ô không còn chỗ hoặc ký tự
  thiếu. Viền sạch không loại trừ nét nằm lọt hẳn trong dải: bắt buộc
  phóng to từng hình đối chiếu trước/sau, không dùng hộp lớn để lách lỗi.
- `inseparable_photo`, `chemical_structure`, `overlapping_graph`: không
  xóa chữ trên hình. Khi có nhãn, phải bổ sung ô `boxes` riêng cho từng
  nhãn để hiện cả chữ gốc và bản dịch bên cạnh/ở dưới. Phân loại cần được
  rà và ghi lý do riêng, không đổi nhóm chỉ để vượt qua lỗi dựng.

Thiếu vùng, tràn, sai thứ tự ô, thiếu font hoặc phát hiện lỗi QA: sửa
nguồn hay kế hoạch, kiểm lại và tạo bộ mới. Một đợt chỉ hỗ trợ bảng chữ
nhật, liên tục từng hàng, một trang; không ô gộp hoặc trống, không xoay,
không chuyển một đoạn qua hai trang nguồn, không nền chuyển sắc hoặc
bản đồ nhãn tự động. Đoạn hoặc cụm hình quá dài cho trang dàn lại cần
chia tại nguồn có kiểm soát. Không dùng trực tiếp tài liệu bố cục GMHS/Luka
thay thế kế hoạch đã đối chiếu. Với nguồn `gmhs-visual`, giữ nguyên các vùng và phân tầng đã biết trong `gmhs-visual.json`; chỉ bổ sung vùng còn thiếu và quyết định Tier 2 khi ảnh chưa phân loại. Kiểu chữ và kích cỡ được tính theo cỡ thử của MedLoom, không tự chép thuộc tính cũ. Không mô phỏng hướng dọc, nền đặc biệt hoặc kiểu nhãn phức tạp. Chưa bao gồm nhận dạng trang thiếu, xác
minh từng nét ảnh, liên kết trích dẫn, mục lục toàn sách hoặc EPUB.

## Thử với mô hình giấy

```sh
python -B -m unittest tests.test_render_proofs -v
python -B -S -m unittest tests.test_render_proofs -v
```

Có thể đặt `MEDLOOM_TEST_FONT` trỏ tới DejaVu Serif TTF. Nhóm PDF sẽ bỏ qua
nếu không có font hoặc thiếu các gói tùy chọn. Khi đã có font và gói kiểm
thử, có thể tạo dự án hoàn toàn giả lập bằng lệnh sau và thay đường dẫn
font trong ví dụ CLI trên. Ví dụ này không dùng chữ nghiêng.

```sh
python -c "from tests.test_render_proofs import sample; from pathlib import Path; from booktranslate.storage import encode; d=Path('work/paper'); d.mkdir(parents=True); p,v=sample(d); (d/'layout.json').write_bytes(encode(v))"
python -m booktranslate.render_proofs work/paper/project.json --layout work/paper/layout.json --inspect-masks --out work/paper-masks
# So ảnh trước/sau và hoàn tất biểu mẫu kiểm độc lập, rồi:
python -m booktranslate.render_proofs work/paper/project.json --layout work/paper/layout.json --font fonts/Regular.ttf --mask-reviews work/paper-masks/mask-reviews.json --out work/paper-proofs
```
