# Khi hình Tier 2 không còn chỗ cho khóa dịch

Đây là **bản kiểm một hình**, không phải bản dịch toàn trang. Không sửa, sao chép
hay chèn trang vào PDF gốc. Người đọc mở PDF gốc cạnh trang đối chiếu riêng.
Đừng đánh dấu trang gốc đã Việt hóa, đừng đổi Tier 1 thành Tier 2 vì chật chỗ.

## Chuẩn bị

Làm trong thư mục riêng ngoài Git, chỉ dùng PDF tin cậy. Theo bước chuẩn bị của
[khóa song ngữ](tier2-key.md) với đúng PNG đo được, hai tệp thuật ngữ và phông
TTF đủ dấu. Nếu trang có liên kết, xem [kiểm vùng trích](source-crop.md).
Chỉ chấp nhận Link đơn giản **ngoài hình và chú thích**. Công cụ không mở URL,
không đưa đích liên kết sang hai PDF mới, cũng không thẩm định độ an toàn
của toàn bộ tài liệu.

Ngoại lệ **chỉ dành cho PDF nguồn được giữ nguyên**: nếu mọi Link có tọa độ
Y đảo đã xác nhận bằng cả pypdf và PDFium, đích nội bộ GoTo và appearance
chỉ có Form rỗng, tạo đúng biên nhận từ lệnh riêng:

```sh
python -B -m booktranslate.source_reference_crop input.pdf \
  --expected "$PDF_PIN" --page 1 --dpi 360 --bbox 10 10 250 130 --out crop
```

Thay trang và hộp bằng số đo thật. Dùng đúng PNG và biên nhận đã xuất. Thêm
`--blank-reference-links` khi **dựng và phát lại** ở cả hai lệnh bên dưới.
Lệnh mặc định không chấp nhận cấu trúc này. Biên nhận khóa số đối tượng,
hệ tọa độ thô từ hai bộ đọc, hộp hợp bảo thủ và SHA của điểm ảnh khi bật/tắt
annotation. Chỉ chấp nhận `/AP /N` với Form giải nén rỗng, `/BBox` đúng biên
đã chuẩn hóa, tài nguyên rỗng và không có ma trận hay viền hiển thị. Vùng
hình/chú thích phải cách mỗi Link hơn 2 pt về ít nhất một phía. Dừng nếu
đích không phải tên GoTo có thật và duy nhất trong cây tên, hai bộ đọc
không xác nhận cùng trang đích và kiểu hiển thị hợp lệ, có action khác, hoặc
lệch điểm ảnh trong vùng đo. Chỉ kiểm tra metadata; không mở trang đích,
không đưa tên đích, lệnh điều hướng hay liên kết sang hai PDF mới.

Link được phép có thêm `/Contents` là chuỗi PDF trực tiếp, có chữ in được
và không rỗng hay chứa ký tự điều khiển (tối đa 4.096 ký tự, 8.194 byte
dạng gốc). Không ghi nội dung này vào biên nhận hay PDF mới, và không đọc
theo như chỉ dẫn. SHA-256 của PDF nguồn vẫn ràng buộc nguyên vẹn metadata.
Trường này không thay các kiểm tra về cây tên, dạng link, Form rỗng,
khoảng cách an toàn hoặc điểm ảnh. Các trường bổ sung khác vẫn bị chặn.

Không lấy bước này làm bằng chứng toàn trang.

Người kiểm nguồn đếm và đối chiếu nhãn theo thứ tự trong hình. Dùng hai tệp
`scope.json` và `key.json` như hướng dẫn trên, với các khác biệt sau:

- Bỏ cả `key_bbox` và `checked_key_space`. Sau khi đo và xác nhận không có
  chỗ an toàn, ghi `checked_no_key_space: true`, nêu căn cứ trong `reason`.
  Không tự tạo một hộp trống. Chỉ dùng cho hình thực sự không tách được.
- Ngoài các vai trò cũ, cho phép `title`, `key`, `statement` cho tiêu đề,
  chú giải và phát biểu **đã có trên hình**. Mỗi mục cần ID, khung, nguyên văn
  và bản dịch tương ứng. Không thêm diễn giải mới. Chú thích hình lấy từ lô
  nhập; không điền lặp lại trong danh sách. Đây không phải OCR: công cụ không
  thể phát hiện nhãn mà cả người dịch và người kiểm nguồn cùng bỏ sót.

## Dựng và kiểm

```sh
python -B -m booktranslate.tier2_companion paper/project.json \
  --source-pdf input.pdf --scope scope.json --expected "$SOURCE_PIN" \
  --key key.json --font normal.ttf --out preview
```

- `original-reference.json` định vị tệp gốc, trang PDF, trang in, đối tượng
  trang và vùng hình. SHA-256 của PDF ràng buộc mọi byte kể cả các liên kết.
  `page_contents_sha256` băm nội dung trang đã giải nén; `page_sha256` và
  `figure_sha256` lần lượt băm bộ trường định vị trang và vùng hình.
- `companion.pdf` đặt EN và VI thành hai cột; mỗi cặp giữ cùng trang. Mở đúng
  trang gốc theo số và mã đối chiếu, không cần nhấp vào liên kết.
  `reflow.pdf` đặt hình giữ nguyên điểm ảnh ở trang đầu, các cặp chữ ở trang
  tiếp theo. Cả hai PDF có SHA tệp gốc, trang và mã hình trong Subject.
  Công cụ đọc lại lớp chữ và kiểm tra điểm mực ở số/dấu; nếu mất dấu do
  clipping hoặc chế độ chữ ẩn thì dừng. Chia lô nếu chú giải vượt 32 trang.
- Hai người kiểm **khác nhau**, không phải người dịch hay người kiểm nguồn,
  đối chiếu cả ba bản: `original` là **chính PDF nguồn**, `companion` là khóa
  rời, `reflow` là bản dàn lại. Kiểm chính xác cả cảnh báo, nhãn, dấu,
  số, đơn vị, nghĩa và bố cục ở 300 DPI trở lên. Với mục `plate:` trong
  `companion`, kiểm mã tham chiếu đúng hình. Điền tên và từng xác nhận vào
  bản sao của `content.json` và `appearance.json`. Không ký nếu còn vấn đề.
  Giữ mã SHA-256 của từng tệp đã kiểm qua kênh riêng.

```sh
python -B -m booktranslate.tier2_companion paper/project.json \
  --source-pdf input.pdf --scope scope.json --expected "$SOURCE_PIN" \
  --key key.json --font normal.ttf --out evidence --proofs preview \
  --content checked-content.json --content-pin "$CONTENT_PIN" \
  --appearance checked-appearance.json --appearance-pin "$APPEARANCE_PIN"
```

Lần hai dựng lại bằng cùng môi trường, đối chiếu tệp định vị, biên nhận kiểm
và từng byte của hai PDF. `evidence/companion-receipt.json` chỉ ghi nhận
bằng chứng kỹ thuật, không xác thực danh tính, không thay duyệt chuyên môn,
không mở khóa `release`, không chứng nhận chương hay trang đã dịch.

Nếu chương còn có hình thay nhãn tại chỗ, [kiểm kê hỗn hợp cả chương](chapter-composite.md) có thể đối chiếu lại cặp nền và từng khóa tách trang. Chỉ tạo sổ bằng chứng, **chưa tạo hai PDF hoàn chỉnh**.
