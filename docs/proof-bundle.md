# Đối chiếu từ lô nhập đến hai PDF và gói đọc v1

Quy trình **ngoại tuyến** cho lô GMHS có hình hoặc bảng và đã đo bố cục. Mỗi bước dừng nếu thiếu dữ liệu. Không phải công cụ dịch tự động, không xác minh danh tính, không thay thế duyệt chuyên môn. Bản HTML v1 vẫn giữ ảnh nguồn; hai bản dịch nhãn trực tiếp nằm ở PDF đối chiếu. Giữ tài liệu, bằng chứng, font và mọi thư mục chạy bên ngoài Git.

## 1. Nhập, lưu tiến độ và sửa nháp

- Xem [nhập GMHS](gmhs-visual.md) và [định dạng](format.md). Đối chiếu số trang in với chỉ số trang PDF, dùng đúng phiên bản nguồn. Giữ một bản cục bộ ổn định của **cả** `glossary_rules.json` và `GLOSSARY.md` (xuất văn bản một lần nếu là tài liệu trực tuyến) cạnh `project.json`. Quy tắc JSON kiểm tự động, tệp thuật ngữ được ghim bằng SHA-256 để người kiểm đối chiếu nghĩa; không tự hiểu nội dung Markdown.
- Điền trường `vi` của từng đoạn trong `translations.json`, không sửa nguồn. Lưu SHA checkpoint riêng. Chỉ dùng `resume` khi bản dịch bị thiếu hoặc trùng khít; không xóa nháp để thử. Khôi phục làm mất hiệu lực duyệt cũ.

```sh
python -m booktranslate.import_gmhs batch.json --layout layout_manifest.json --assets assets --book demo --chapter C01 --title "Mẫu" --out job
# Đặt hai tệp thuật ngữ vào job trước checkpoint.
python -m booktranslate progress job/project.json
python -m booktranslate checkpoint job/project.json --out saved
# Nếu cần: python -m booktranslate resume job/project.json --from saved --expected SHA_SAVED
# Hoàn tất bản dịch rồi kiểm:
python -m booktranslate check job/project.json --out check1
```

## 2. Đếm nguồn và kiểm vùng xóa độc lập

Chuẩn bị `plan.json` từ [các vùng đã đo](render-proofs.md). Không tự chia ô hoặc bỏ nhãn. Dùng cả mã băm của kế hoạch và số trang được kê; tệp dự kiến không chứng minh trang gốc chưa kê đã được xử lý.

```sh
python -m booktranslate.proof_bundle job/project.json --layout plan.json --census-only --out census
python -m booktranslate.render_proofs job/project.json --layout plan.json --inspect-masks --out masks
```

- Người kiểm thứ hai đối chiếu **từng trang nguồn**, kể cả trang không có hình: đối chiếu các băm của lô/bản đồ/tệp thuật ngữ, kiểm ID, loại, số phần nối, hình và tọa độ nhãn, các ô bảng và chỉ dẫn ngay trong ảnh. Nếu thiếu, sửa lô/bản đồ trước, nhập lại và kiểm lại. Không sửa `inventory`. Trên bản sao `scope.json` của `census/candidate.json`, điền `prepared_by`, `reviewer` khác nhau; chỉ khi đạt mới đặt `checked_against_source` và `checked_glossary` thành `true`.
- Kiểm [mặt nạ Tier 1](render-proofs.md) rồi lưu phiếu riêng `ink.json`. Nếu không có Tier 1, bỏ lệnh kiểm mặt nạ và tùy chọn `--mask-reviews` ở cả hai bước sau. Dùng cùng định danh người chuẩn bị trên cả ba phiếu, không tự duyệt. Lấy các mã SHA-256 tin cậy từ người kiểm (dạng chữ thường; ví dụ `Get-FileHash` trên Windows). Không tự điền hoặc ghim các phiếu chưa đối chiếu.

### Trường hợp chữ trên hình tách được từ PDF nguồn

Dùng [đối chiếu nhãn từ đối tượng chữ](vector-proofs.md) thay cho bước kiểm
mặt nạ bên trên. Nhánh này chỉ dựng hai bản chờ duyệt, không áp dụng bước 4.

### Trường hợp nhãn xoay hoặc nhiều dòng

Nếu có nhãn xoay 90°/270° hoặc xuống dòng, giữ nguyên bước đếm và duyệt `scope.json` nhưng **thay** `--inspect-masks` bằng quy trình [đối chiếu từng nhãn](label-masks.md) cho **tất cả** hình Tier 1 trong lô, kể cả hình chỉ có chữ ngang. Không đổi tầng để bỏ qua lỗi.

Ví dụ cho hình `model`: thay bằng ID chú thích thực ở cả lệnh và tên thư mục. Đối chiếu hai PNG, người kiểm độc lập điền từng nhãn trên **bản sao** `labels/model/review.json` từ `labels/model/preview/review.json`. Người chuẩn bị phải trùng với `scope.json`.

```sh
python -m booktranslate.label_masks job/project.json --figure model --font Regular.ttf --out labels/model/preview
# Dừng để kiểm độc lập và lưu phiếu riêng trước khi chạy tiếp.
python -m booktranslate.label_masks job/project.json --figure model --font Regular.ttf --preview labels/model/preview --review labels/model/review.json --out labels/model/checked
```

Lập `labels/index.json`. Thay tên minh họa bằng SHA-256 chữ thường của **tệp nguyên byte**: `scope.json`, `plan.json` và `labels/<id>/checked/mask-receipt.json` cho từng hình Tier 1.

```json
{
  "schema": 1,
  "coverage_sha256": "SHA_SCOPE",
  "layout_sha256": "SHA_PLAN",
  "receipts": {"model": "SHA_RECEIPT_MODEL"}
}
```

Nhận mã băm độc lập `SHA_INDEX` của `labels/index.json`. Ở **cả bước 3 và 4**, thay `--mask-reviews ink.json` bằng `--label-reviews labels/index.json --label-pin SHA_INDEX`. Giữ nguyên các thư mục, chỉ mục và mã băm để kiểm lại.

Lệnh tái tạo ảnh từ dự án, font và bản dịch hiện hành, đối chiếu với từng phiếu trước khi nhúng. Hai PDF phải chứa đúng điểm ảnh đã duyệt, không đổi phần ngoài vùng chữ, không in đè nhãn lần hai. Nhãn trong ảnh không phải lớp chữ tìm kiếm được. Hình Tier 1 rộng hơn 507 pt sẽ dừng vì bản dàn lại sẽ phải thu nhỏ chữ. Kiểm riêng cả hai trang đã dựng; công cụ không nhận diện được nhãn thiếu trong danh mục hay tự xác nhận ý nghĩa. Chỉ mục được chép vào `proofs/label-reviews.json`; `bundle_scope.label_reviews_sha256` ràng buộc cả hai phiếu với chỉ mục đó. Đây không phải chữ ký số hay duyệt chuyên môn.

### Kiểm đủ chương trước khi dựng hai bản xem thử

Lệnh dưới đây chỉ dành cho **một lô chứa trọn một chương tiêu chuẩn**. Một lô có thể tự khớp với `candidate.json` ngay cả khi đã bỏ sót cả trang trước lúc nhập. Vì vậy, xác định riêng mã chương, số trang PDF đầu và cuối từ phân công, không suy ra từ lô. Dùng đúng bản đồ **toàn chương** đã nhập cùng lô và đúng PDF nguồn (tối đa 256 MiB, dùng chỉ số trang của tệp, không cắt và đánh lại số).

Người đối chiếu lập `request.json` từ bản gốc, không chép danh sách ID từ đầu ra. Ví dụ trên mẫu giấy, thay hai chuỗi viết hoa bằng SHA-256 thực của từng tệp. Nhận SHA-256 của cả phiếu yêu cầu từ người đối chiếu qua kênh riêng. Băm ràng buộc các tệp, không xác minh danh tính hoặc thay cho người duyệt.

```json
{
  "schema": 1, "chapter": "paper",
  "coverage_sha256": "SHA_SCOPE", "source_pdf_sha256": "SHA_PDF",
  "pages": [
    {"source_page": 8, "printed": 3, "route": "standard",
     "ids": ["head", "card", "card-label-1"]},
    {"source_page": 9, "printed": 4, "route": "standard",
     "ids": ["size_rows-r1c1", "size_rows-r1c2", "size_rows-r2c1", "size_rows-r2c2"]}
  ]
}
```

```sh
python -m booktranslate.chapter_preflight job/project.json --chapter paper --first 8 --last 9 --source-pdf paper.pdf --source-map layout_manifest.json --request request.json --request-pin SHA_REQUEST --coverage scope.json --expected SHA_SCOPE --layout plan.json --font local.ttf --mask-reviews ink.json --out chapter-preview
```

- Mỗi trang cần đúng số in, thứ tự vùng, nhãn và ô. Bản đồ chỉ gồm `chapter_slug` và `pages` với các vùng đã hỗ trợ. Không tự bỏ trường lạ. Lệnh kiểm chữ nguồn ngang, một cụm `Tj` mỗi mục không phải nhãn, giữ ranh giới từ và kiểm điểm bắt đầu trong hộp đầu tiên. Ảnh RGB nội tuyến Tier 1 phải khớp vị trí và từng điểm ảnh. Vẫn phải kiểm toàn bộ nét chữ, độ tương phản, nội dung bên trong ảnh, nhãn chưa nhận diện và cả hai bản dàn bằng mắt.
- Thiếu trang, lẫn luồng xử lý, hình Tier 2, bảng xoay/gộp, lệnh vẽ chưa hỗ trợ, liên kết, số trang in chưa rõ hoặc sai băm: **HOLD**, mã 2, không công bố thư mục đích. Không thu hẹp phạm vi hay đổi `route` để vượt kiểm tra. Giữ nguyên nguồn và chuyển phần vướng sang kiểm riêng; không coi kết quả từng phần là đã kiểm cả chương.
- Nếu qua kiểm kỹ thuật, đối chiếu `chapter.json` với `preview/summary.json` và hai tệp `preview/proofs/original.pdf`, `preview/proofs/reflow.pdf`. Trạng thái chỉ là `needs_independent_reviews`. Lệnh không ký duyệt, không ghép trang đặc biệt, không xuất v1. `proof_bundle` thông thường ở bước 3 không tự áp dụng kiểm đủ chương này.

## 3. Xem hai bản và đánh giá riêng

```sh
python -m booktranslate.proof_bundle job/project.json --layout plan.json --coverage scope.json --expected SHA_SCOPE --font Regular.ttf --mask-reviews ink.json --out preview
```

`needs_independent_reviews`: chỉ có bản thử, chưa có gói đọc. Đối chiếu `proofs/original.pdf`, `proofs/reflow.pdf` và `proofs/layout-audit.json` với bản nguồn. Người kiểm hình hoàn tất [phiếu hình](visual.md) từ `visual/visual-review.json` thành `signed-visual.json`. Một người kiểm biên tập **khác người chuẩn bị và người kiểm hình** đối chiếu `editorial/proof.html`, cảnh báo, tài liệu và thuật ngữ; lưu bản điền riêng từ `editorial/review.json` thành `signed-book.json`. Không ghi duyệt chuyên môn khi chỉ kiểm kỹ thuật.

Cả hai phiếu phải giữ nguyên `bundle_scope` (SHA của phạm vi đã đối chiếu, `GLOSSARY.md`, hai PDF và bản kiểm bố cục). Nếu bất kỳ mã nào thay đổi, tạo bản thử mới và yêu cầu cả hai người kiểm lại. Không chuyển chữ ký cũ sang phiếu mới.

## 4. Kiểm lại đúng dữ liệu và nhận gói cục bộ

```sh
python -m booktranslate.proof_bundle job/project.json --layout plan.json --coverage scope.json --expected SHA_SCOPE --font Regular.ttf --mask-reviews ink.json --editorial signed-book.json --editorial-pin SHA_BOOK --review signed-visual.json --visual-pin SHA_VISUAL --out inspected
python -m booktranslate verify inspected/v1 --expected SHA_RECEIPT
```

Hai băm `visual_sha256` và `editorial_sha256` trong `summary.json` chỉ đúng hai phiếu đã ghim. Để tương thích, sau khi kiểm phạm vi, lệnh tách phần lõi theo định dạng cũ vào `visual-core.json` (băm trong `visual/visual-evidence.json`) và `v1/review.json`. Bản thân biên nhận v1 không chứng minh đã duyệt phạm vi; giữ riêng cả phiếu đã ghim và băm của `summary.json`.

Với bản dàn lại, lệnh ghi nhớ trang và khung dành cho từng hình trước khi vẽ. Khi mở lại PDF, nếu hình lệch khung dù vẫn nằm trong lề, lệnh dừng và không lưu bản nào.

Lệnh dựng lại hai PDF rồi kiểm lại băm, ánh xạ, thứ tự chữ có thể trích xuất, số trang thực, vị trí ảnh, kích thước và điểm ảnh trước khi ghi kết quả. `local_reviews_recorded` ghi nhận đối chiếu **trên máy**; lấy `SHA_RECEIPT` từ `v1_receipt_sha256` trong `summary.json` và giữ độc lập. PDF vẫn mang dấu bản đối chiếu, không phải gói phát hành. Lỗi trả mã khác 0; chọn thư mục mới khi chạy lại. Thay đổi bản dịch, chú giải, vùng đo hay tài nguyên thì phải tạo lại bằng chứng.

## Giới hạn và kiểm thử

Dùng Python 3.12, font TTF cục bộ có quyền nhúng đủ ký tự (thêm `--bold`, `--italic`, `--bold-italic` khi cần). Thử đầu cuối với ReportLab 4.4.10, Pillow 13.0.0, pypdf 6.21.4 và DejaVu Serif. Không tự tải gói hoặc font. Đặt biến `MEDLOOM_TEST_FONT` tới TTF để chạy thử trên Windows. Môi trường chỉ có thư viện chuẩn **bỏ qua** thử PDF thật, không được tính là đã kiểm đầu cuối.

```sh
python -B -m unittest tests.test_chapter_preflight tests.test_proof_bundle tests.test_mask_proofs -v
python -B -S -m unittest tests.test_chapter_preflight tests.test_proof_bundle tests.test_mask_proofs -v
```

Mẫu giấy kiểm khôi phục nháp, mặt nạ, hai trang có chữ ngắt cột, nhãn và ô bảng. Chỉ bộ thử mới giả lập quyết định trên dữ liệu trung tính. Đối chiếu chữ chuẩn hóa Unicode và bỏ khoảng trắng, không chứng minh chữ có đủ độ tương phản hay không bị che. Chưa hỗ trợ lô không có đối tượng thị giác, một đoạn chia nhiều trang đích, bảng gộp/xoay, mặt nạ nhiều dải hoặc nền không phẳng cho nhãn xoay, hoặc công cụ kết xuất khác. Gặp trường hợp chưa hỗ trợ thì dừng và giữ nguyên bản gốc. Xem #20 và #26 trước khi áp dụng trên toàn tài liệu.
