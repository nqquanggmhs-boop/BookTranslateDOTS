# Hợp đồng dữ liệu v1

## Luồng duy nhất

```text
Luka Markdown / GMHS batch / PDF text → init ┐
                                             ├─ project.json + source.json
Luka figure manifest + ảnh PNG / nhập tay ───┘
  → prepare → translations.json → check ← glossary_rules.json + drafts.json (tuỳ chọn)
  → proof.html + qa.json + review.json (chưa duyệt)
  → release sau khi duyệt → reader.html + book.json + study/* + receipt.json → verify
```

`init` đã thực hiện bước tạo gói ban đầu, không cần chuẩn bị lại nếu chưa sửa nguồn. Đầu vào là UTF-8; JSON không chấp nhận khóa trùng, NaN hay Infinity. Các thành phần của dự án được đặt cạnh manifest, dùng tên ASCII đơn giản, không dùng đường dẫn tuyệt đối, URL, liên kết hoặc ổ mạng. Chỉ làm việc trên thư mục cục bộ riêng, ổn định, không cho quy trình khác sửa đồng thời. Tệp xuất kèm bản gốc, hình và quyết định duyệt; coi là tài liệu riêng tư.

## 1. Manifest, chương và hình

Ví dụ tối thiểu cho dự án biên soạn trực tiếp:

```json
{
  "schema": 1,
  "book": "sample",
  "title": "Sách mẫu",
  "source": "source.json",
  "rules": "glossary_rules.json",
  "translations": "translations.json"
}
```

`source.json`:

```json
{
  "schema": 1,
  "chapters": [{
    "id": "ch01",
    "title": "Đọc bảng",
    "segments": [
      {"id": "s1", "page": 1, "kind": "heading", "text": "Reading a table"},
      {"id": "s2", "page": 1, "kind": "table_cell", "table": "t1", "row": 1, "col": 1, "text": "12.5 cm"}
    ]
  }]
}
```

- ID có 1–64 ký tự ASCII: chữ, số, gạch nối, gạch dưới; ký tự đầu là chữ hoặc số. ID đoạn không trùng trong toàn bộ sách. Trang, hàng, cột bắt đầu từ 1; trang trong chương không giảm. Mỗi vị trí bảng chỉ có một ô. Bảng chữ nhật liên tiếp trong một trang có lưới HTML; ô rời giữ nhãn hàng và cột.
- Các loại: `heading`, `paragraph`, `caption`, `label`, `table_cell`, `reference`. Giữ nguyên tiếng Anh ở `reference`, không dùng mục này làm chứng cứ học liệu. `split_count` từ 1 đến 16 quy định số dấu `||SPLIT||` trong `vi`; không khai báo thì không được có dấu. Mỗi phần phải có chữ. Giữ thứ tự và cân bằng thẻ `em/strong/sub/sup/i/b` không có thuộc tính; HTML khác chỉ hiển thị như văn bản.
- `caption` hoặc `label` có thể trỏ `"asset": "assets/a.png"`; hỗ trợ PNG/JPEG, kiểm tra chữ ký cơ bản, **không** giải mã toàn ảnh, xóa metadata hay dịch chữ nằm trong ảnh. `bbox` tùy chọn là `[x0,y0,x1,y1]`. Không tự suy đoán hệ tọa độ do người dùng cung cấp.
- Để dùng hình Luka: sao chép **manifest đầy đủ trên đĩa**, không lấy bản stdout rút gọn. Đặt manifest bên cạnh PNG dưới `assets/`, khai báo `"luka_manifest":"assets/manifest.json"` ở gốc source và ghi đoạn `{"id":"cap1","kind":"caption","page":1,"figure":"fig_p1_1.png"}`. Chỉ staging hình được tham chiếu. Dùng caption đầy đủ, không thay bằng context. Nếu thiếu hoặc bị cắt, thêm `text` đã kiểm tra. Bản ghi giữ `bbox_space: normalized` cho box Luka. Không mở tệp từ trường pdf của manifest.
- Giới hạn mỗi đợt: tệp source và manifest hình 16 MiB, tối đa 30.000 đoạn; 2.048 ảnh, 16 MiB/ảnh và 128 MiB tổng. Nên chia từng chương/đợt nhỏ và đối chiếu tất cả trang. Số trang trong báo cáo đếm cặp (chương, trang có đoạn), không phải tổng số trang in toàn sách.

## 2. Bộ chuyển đổi nguồn cũ

- **Luka Markdown:** mỗi khối `<!-- p:7 -->Text<!-- /p:7 -->` thành một đoạn. Trang kế tiếp phải liên tục. Không chấp nhận nội dung thừa ngoài khối. Markdown được giữ như văn bản, không tải URL, không tự tách nhãn hoặc hình.
- **GMHS có nhãn trục hoặc bảng đồ họa:** dùng [bộ nhập kèm bản đồ trang](gmhs-visual.md) để giữ hình, tọa độ và nháp của từng nhãn. Đầu vào chỉ có lô, không có bản đồ, chưa đủ.
- **GMHS văn bản (init):** một tệp `batch_*_en.json` hoặc `batch_*_vi.json` mỗi lần, dùng `pages_1based`, `units[].uid/page/kind/en/vi`. `table_rows` tách `rows_en/rows_vi` thành ô có ID `uid-rNcM`. `figure_caption.image` dùng `assets/...`; truyền `--assets` trỏ đúng thư mục ảnh gốc. `split_needed` và `split_target_uids` chuyển thành số dấu ngắt bắt buộc, không tái dựng cột. Bảng đồ họa, ô rỗng/gộp, nhãn trục phức tạp, loại không biết, trang không có unit riêng phải rà và chuẩn hóa thủ công. Các gợi ý dàn trang của bộ cũ không được tái tạo hoặc dùng để chứng minh tính đầy đủ.
- **PDF:** dùng `pypdf` riêng cho trang có lớp chữ, phạm vi 1-based tính cả hai đầu, tối đa 512 trang/lần, tối đa 256 MiB. Một đoạn cho mỗi trang, không tự đọc cột, phục hồi bảng, OCR hay lấy ảnh. Luôn đối chiếu với bản PDF gốc. Không dùng trình phân tích tài liệu cho tệp không đáng tin cậy. Trường `origin.input_sha256` ràng buộc lần nhập, không tự mở lại tài liệu gốc khi xuất.

### Khi phần chữ của trang PDF chỉ còn số trang

Với nguồn có `origin.format = "pdf"`, nếu toàn bộ trang chỉ có một đoạn `paragraph` trông như số trang (ví dụ `Page 2`, `3 / 12`, `4`, `— 5 —`, `Trang 6`), `init` thêm trường `pdf_page_marker_only` vào kết quả CLI, liệt kê **vị trí trang trong PDF**, bắt đầu từ 1. Không ghi nội dung trang vào thông báo. Không thay đổi schema v1.

`check` và `release` kiểm tra lại trên nguồn đã nhập, không cần mở PDF hoặc cài pypdf. So từng trang bị đánh dấu với bản gốc: nếu mất nội dung, sửa lại nguồn có đối chiếu, chạy `prepare` rồi kiểm và duyệt lại. Nếu trang thực sự chỉ có số trang, xác nhận cảnh báo bằng đúng ID phát hiện; khi thiếu xác nhận, lệnh xuất bị chặn. Không dùng dấu vân tay để chứng minh đã lấy đủ chữ.

Đây là dấu hiệu hẹp dựa vào văn bản, không dò ảnh hoặc OCR. Trang có logo nhưng đủ chữ không bị đánh dấu chỉ vì có hình. Trang chỉ còn tiêu đề, vài từ khác hoặc số La Mã vẫn có thể bị bỏ sót. Trang trắng hay không có lớp chữ hữu dụng vẫn dừng nhập như trước.

## 3. Dịch, thuật ngữ và QA

```sh
python -m booktranslate prepare ../local-book/project.json --out ../packet-02
```

Từng gói có `segments.json` để xem bối cảnh, tài nguyên cục bộ và tệp phản hồi theo tên `translations` của manifest. Gói không mang theo toàn bộ glossary hay học liệu. Giữ gói riêng tư. Điền trường `vi` rồi đặt đúng tệp phản hồi bên cạnh manifest; không thay tiêu đề hoặc xóa đoạn. Không tự ghép nếu hash nguồn, thứ tự, uid hoặc en khác. Gói mới để trống bản dịch, trừ reference. Không có máy dịch mặc định.

Quy tắc tối thiểu: `{"traps":[{"hard_forbidden":["cụm thử bị chặn"],"context_warn":["cụm thử cần kiểm tra"]}]}`. Có thể đặt `"expected_rule_groups":36` trên manifest nếu dùng đúng bộ 36 nhóm; thay số cho phiên bản khác. Nếu không khai báo, không thể nhận ra tệp bị thiếu nhóm nhưng vẫn đúng cấu trúc.

- `hard_forbidden` và `context_warn` nhận danh sách cụm từ, không phải regex. `forbidden` cũ là danh sách hoặc chuỗi phân cách bằng dấu phẩy, chấm phẩy, gạch chéo; nếu thuật ngữ chứa dấu gạch chéo, dùng danh sách literal. Bẫy cấm ưu tiên hơn cảnh báo trùng. Trường mô tả như `required`, `core_terms`, `roots`, `style_rules`, `inn_and_abbreviations` **không** tự suy diễn thành luật dịch. Không thay thế từ điển đầy đủ.
- Mỗi đoạn và ô bảng so khớp biểu thức số, đơn vị, số lần xuất hiện và một số dấu so sánh. Đổi sai đơn vị không được tự quy đổi. Thứ tự thay đổi, cách viết mơ hồ hoặc đơn vị chưa biết có thể sinh cảnh báo. Đây là bộ phát hiện rủi ro hữu hạn, không chứng minh các lượng đã gắn đúng chủ thể. Phải kiểm tra chữ, phủ định, nhãn, ngữ cảnh, số liệu, tỷ lệ và định dạng bằng mắt.
- Mọi lỗi phải sửa trước khi xuất. Người duyệt phải ghi chính xác ID của từng cảnh báo đã xét. Giữ nguyên manifest và tệp đang đối chiếu. Bất kỳ thay đổi nội dung có ảnh hưởng nào đều cần kiểm lại; đổi xuống dòng trong tệp nguồn, glossary, bản dịch hay học liệu có thể làm phê duyệt cũ mất hiệu lực.

Khi so sánh đơn vị ghép trong bản dịch và trên hình, `cm∕s`, `cm⁄s`, `cm/s`, `cm PER s` và `cm TRÊN s` tương đương. Chỉ từ nối `per` và `trên` không phân biệt hoa thường; ký hiệu đơn vị vẫn phân biệt hoa thường. `6 cm∕s` không thể rút thành `6 cm`. Phép so sánh này không viết lại văn bản, không thay cho kiểm chứng hình và không đổi quy tắc trích dẫn học liệu.

### Giới hạn đứng ngay trước số

Ví dụ, **not greater than 30 cm** nghĩa là **không lớn hơn 30 cm** (≤ 30 cm). Nếu chỉ ghi **lớn hơn 30 cm** hoặc **30 cm**, lệnh `check` báo `numeric_mismatch` và `release` từ chối xuất. Bảng sau nêu các cụm giới hạn trên và dưới mà hệ thống nhận diện; không phân biệt hoa/thường hay số khoảng trắng giữa các từ.

| Quan hệ | Tiếng Anh | Tiếng Việt |
|---|---|---|
| ≤ | `at most`, `up to`, `no` hoặc `not` + `more / greater / higher` + `than` | `tối đa`, `nhiều nhất`, `không quá`, `không vượt quá`, `không lớn hơn`, `không cao hơn`, `không nhiều hơn` |
| ≥ | `at least`, `no` hoặc `not` + `less / fewer / lower / smaller` + `than` | `ít nhất`, `tối thiểu`, `không dưới`, `không ít hơn`, `không thấp hơn`, `không nhỏ hơn` |

Khi trích nội dung **có chữ số** làm chứng cứ, đáp án đúng của MCQ hoặc phần ẩn của cloze, cần giữ cả cụm giới hạn. Không tách `lớn hơn 30 cm` khỏi `không lớn hơn 30 cm`. Văn bản trích vẫn phải khớp nguyên văn.

Đây là danh sách cụm từ cố định, không phải bộ phân tích phủ định. Người duyệt vẫn cần so câu gốc, nhất là với dạng động từ như `do not exceed`, phần trích không có chữ số, chữ có dấu tách rời hoặc thẻ định dạng xen giữa cụm.

### Chỉ số trên và dưới trong bản dịch

Với `<sup>` hoặc `<sub>` chứa số, giữ cơ số, dấu và từng chữ số trong đúng vùng. Ví dụ `10<sup>3</sup> cm` không được biến thành `10<sup></sup>3 cm` hoặc `1<sup>03</sup> cm`. Dấu sau chữ số cũng thuộc chỉ số: `X<sup>2+</sup>` không được biến thành `X<sup>2</sup>+`. Không đặt `||SPLIT||` giữa cơ số và chỉ số, hay trong chỉ số. Khi phát hiện thay đổi này, `check` báo lỗi `numeric_script` và `release` không xuất. Đổi dấu thập phân từ chấm sang phẩy hoặc dùng dấu trừ Unicode tương đương vẫn được phép. Kiểm tra không viết lại thẻ hoặc dữ liệu gốc.

Trong `paragraph`, `Paper.<sup>7</sup>` → `Bài báo<sup>7</sup>` có thể là cùng số trích dẫn. `check` không đọc dấu chấm thành dấu thập phân **chỉ khi toàn đoạn** thỏa các điều kiện dưới đây:

- Mọi chỉ số là số nguyên dương trùng từng chữ số, gồm 1–4 chữ số, không có số 0 đầu. Không có số nào khác, chỉ số lồng, dấu toán học, mã, đơn vị hay từ chỉ số lượng đã nhận diện.
- Trước mỗi chỉ số là một cặp cụm rõ ràng: `et al.` → `và cộng sự`, `study.` → `nghiên cứu` hoặc `paper.` → `bài báo`. Sau đó là cuối đoạn hoặc cặp `found` → `ghi nhận`, `reported` → `báo cáo`, `showed` → `cho thấy`. Phần văn bản còn lại, kể cả tên tác giả, phải khớp sau chuẩn hóa Unicode NFC.
- Cảnh báo `citation_boundary` bắt buộc kiểm tra từng vị trí và dấu câu với bản gốc. Đây không phải xác nhận đó là trích dẫn. Đối chiếu bẫy thuật ngữ cả khi tách số và khi không tách.

Nếu không đủ điều kiện, giữ phép kiểm cũ, kể cả lỗi `numeric_mismatch`. Không tự sửa dữ liệu hay bỏ qua lỗi để xuất.

Đổi thứ tự các lượng không gắn với chỉ số trong cùng vùng vẫn có thể báo `number_order`. Số liền nhau, chẳng hạn cơ số và số mũ, có thể báo `numeric_ambiguous` dù các chỉ số khớp; hãy đối chiếu công thức trước khi xác nhận. Đây không phải bộ giải toán, không xác định được biến hoặc nhãn đúng theo ngữ cảnh. Kiểm tra trên áp dụng cho bản dịch. Phần 4 mô tả quy tắc riêng khi trích dẫn học liệu.

## 4. Học liệu và truy nguồn

Ví dụ [drafts.json](../examples/demo/drafts.json). Mỗi mục cần ID duy nhất, loại, ID đoạn và bằng chứng nguyên văn từ `translation` (dấu ngắt thay bằng khoảng trắng). MCQ có trường `stem`, 4 lựa chọn phân biệt, lý do riêng `rationale` và đáp án `answer` từ 1 đến 4; lựa chọn đúng phải trích từ bằng chứng. Flashcard có `front`; mặt sau lấy thẳng từ bằng chứng. Cloze có `hide` xuất hiện một lần, sinh một khoảng trống `{{c1::...}}`. Quy tắc thuật ngữ chạy trên cả học liệu.

**So trùng trong một lô.** Mỗi MCQ phải có bốn lựa chọn khác nhau. Trong cùng loại học liệu, không lặp lời dẫn MCQ, mặt trước flashcard hoặc câu cloze đã đánh dấu phần ẩn. Khóa so sánh gộp khoảng trắng, bỏ thẻ nhấn mạnh cân bằng (`em`, `strong`, `i`, `b`) và dùng [quy tắc so Unicode không phân biệt hoa/thường (D145)](https://www.unicode.org/versions/Unicode17.0.0/core-spec/chapter-3/): tách chuẩn NFD trước khi so hoa/thường, rồi ghép NFC. Vì vậy, `bên trái` và `BÊN  TRÁI` vẫn trùng khi dấu viết tách rời. Riêng dấu nối cụm tự vị (CGJ) và bộ chọn biến thể chỉ bị bỏ khỏi khóa nếu gắn với chữ Latin hoặc không có ký tự nền. Dấu tiếng Việt có nghĩa, ký hiệu toán, thẻ `sup`/`sub` và bộ chọn biến thể trên emoji/chữ biểu ý vẫn được giữ.

Nếu phát hiện trùng hoặc lựa chọn/lời dẫn chỉ còn thẻ, khoảng trắng và các dấu vô hình kể trên, `check` và `release` dừng với mã 2, không tạo thư mục đầu ra. Đây không phải so nghĩa. Không tự sửa chữ, sắp xếp lại phương án, đổi lời giải, ID, trích dẫn hay mã băm.

Khi bằng chứng, đáp án đúng hoặc phần ẩn **có chữ số**, bộ kiểm tra đối chiếu hai bước. Trước tiên, nội dung phải xuất hiện nguyên văn trong bản dịch. Sau đó công cụ xét biên của chính lần xuất hiện đó, có tính đến các thẻ nội dòng được hỗ trợ, dấu tiếng Việt tách rời (kể cả thẻ chen giữa chữ và dấu), phân số đơn giản với `/`, `⁄` hoặc `∕`, chỉ số và số mũ. Số viết không có số 0 đầu vẫn phải giữ dấu: không được trích `,<i>8</i> cm` từ `−,<i>8</i> cm`. Cũng không được trích `3,` từ `3,<b>8</b> cm`, `2 cm` từ `1⁄2 cm`, `30 cm` từ `<b>20</b> đến 30 cm`, chỉ cơ số `10` từ `10<sup>3</sup> cm` hoặc `2` từ `<sup>2+</sup>`. Nếu còn `30 cm` độc lập ở chỗ khác trong cùng đoạn thì vẫn có thể trích riêng lần đó. Một đơn vị ghép phải giữ cả mẫu số dù dùng `/`, `⁄` hay `∕`: `6 cm` không trích được từ `6 cm∕s`, còn `6 cm∕s` trích được nguyên văn. Không thay dấu chia trong đoạn trích. Với mẫu số không nhận diện được, bộ dò vẫn chặn cắt ngay trước dấu chia, nhưng không phân tích đầy đủ mọi cách viết đơn vị; cần soát tay.

Phép so trùng không áp dụng cho trích dẫn. Khi xét biên, công cụ cũng chỉ chuẩn hóa tạm thời. Không tự đổi Unicode của dữ liệu, thêm/bỏ thẻ để tạo căn cứ, thay SHA hay suy luận công thức tùy ý. Hai cách viết nhìn giống hệt nhưng không khớp chuỗi gốc vẫn không phải trích dẫn nguyên văn. Cần đối chiếu ngữ cảnh, đặc biệt với công thức phức tạp, hỗn số dùng ký hiệu đơn như `1 ½`, tỷ số như `1 : 2` và phần trích không có chữ số. Với chuỗi như `3, 4, 5`, nên trích cả dãy nếu ranh giới ngay sau một dấu phẩy giữa hai số bị từ chối. Kiểm tra này không buộc giữ đơn vị trong mọi câu hỏi về một trị số đơn lẻ, cũng không chứng minh vị trí trích phù hợp về ngữ nghĩa.

Hệ thống không phán định đáp án đúng về chuyên môn, độ hợp lý của nhiễu hay diễn giải. Kiểm tra lý do từng phương án với nguồn. Mỗi mục xuất có sách, chương, trang, ID đoạn, băm của nguồn và trường `vi` nguyên trạng cùng tọa độ tài nguyên nếu có. Định dạng JSON riêng, không phải gói Anki, chuẩn NBME đã chứng nhận hay gói nạp trực tiếp vào ứng dụng.

## 5. Toàn vẹn

`check` trả 0 nếu đã sẵn sàng để duyệt, 1 nếu có lỗi QA kèm báo cáo, 2 khi đầu vào hoặc thao tác không hợp lệ. `release` trả 2 khi bị chặn, không tạo bản phát hành dở dang. Xuất vào thư mục mới, giữ riêng các bản cũ. `verify` so bản kê với tên và hash của tệp; đối thủ có thể sửa cả tệp lẫn biên nhận nếu cùng có quyền ghi. Lưu `receipt_sha256` ở chỗ độc lập và truyền `--expected` nếu cần phát hiện trường hợp này. Việc xác minh không thay thế duyệt y khoa hay chữ ký số.
