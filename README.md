# MedLoom

**MedLoom** là bộ công cụ dịch sách và biên soạn học liệu y khoa Anh–Việt. Mỗi câu trắc nghiệm, thẻ ôn tập hoặc thẻ điền khuyết đều gắn với đoạn sách dùng để biên soạn, để người duyệt đối chiếu bản dịch và học liệu cùng lúc.

Tên dự án là **MedLoom**. Địa chỉ [BookTranslateDOTS](https://github.com/nqquanggmhs-boop/BookTranslateDOTS) và lệnh `python -m booktranslate` giữ nguyên.

**Một bản dịch, hai đầu ra:** bản đọc HTML ngoại tuyến và học liệu có thể truy ngược tới từng đoạn. Công cụ nhận Markdown chia trang hoặc manifest hình của Luka-Loop, lô JSON của GMHS, hoặc một khoảng trang PDF có lớp chữ. Mọi đầu vào đi qua cùng một quy trình kiểm tra và duyệt.

Bản 0.1 **không tự gọi AI, không gửi sách đi đâu và không tự sinh câu hỏi y khoa**. Người dịch hoặc công cụ cục bộ điền bản dịch; người biên soạn nhập học liệu nháp. Chưa phải công cụ kiểm chứng nội dung lâm sàng.

**PDF có hình và bảng:** `check` và `release` v1 không xác nhận chữ đã dịch trên hình. [Kiểm riêng hai bản PDF và đối chiếu từng nhãn, ô bảng](docs/visual.md) bằng lệnh `visual`. Không dùng phiếu này thay cho việc kiểm tra trực quan.

## Chạy thử ngay

Tại thư mục gốc của nhánh này, dùng Python 3.11+ (đã thử 3.12). Không cần cài thư viện cho ví dụ. Trên Windows có thể thay `python` bằng `py -3.12`.

```sh
python -m booktranslate check examples/demo/project.json --out work/proof
python -m booktranslate release examples/demo/project.json --review examples/demo/review.json --out work/release
python -m booktranslate verify work/release
```

1. Mở **`work/proof/proof.html`**. Danh sách đối chiếu xếp **Lỗi chặn → Cảnh báo → Học liệu**. Dùng Tab và Enter để tới đúng mục (ví dụ `F00001`), chọn **Về danh sách** để trở lại đúng dòng. Mỗi học liệu có liên kết tới đoạn gốc. Mở liên kết không xác nhận cảnh báo hay duyệt nội dung.
2. Mở **`work/release/reader.html`** để đọc bản tiếng Việt có bảng. Ba tệp trong `study/` lần lượt chứa MCQ, flashcard và cloze, mỗi loại một mẫu.
3. Lệnh cuối kiểm lại danh sách và SHA-256 các tệp. Để đối chiếu với biên nhận đã lưu riêng, thêm `--expected <receipt_sha256>`.

Ví dụ là **mô hình giấy giả lập**: 2 chương, 4 trang có đoạn, 11 phân đoạn. Quyết định `DEMO_ONLY` chỉ khớp bộ mẫu, không phải chứng nhận chuyên môn. Mỗi lần chạy chọn **thư mục đích mới**; lệnh từ chối ghi đè.

## Lập kế hoạch học liệu từ bản đã duyệt

Sau khi chạy ví dụ trên, thay `SHA_DA_LUU` bằng `receipt_sha256` đã lưu riêng lúc `release`:

```sh
python -m booktranslate plan examples/demo/project.json --release work/release --expected SHA_DA_LUU --request examples/demo/request.json --out work/plan
```

Mở `work/plan/plan.json`: ví dụ giao **1 câu trắc nghiệm, 3 thẻ ôn và 2 thẻ điền khuyết** từ 4 đoạn. Đây là số lượng cần soạn, không phải học liệu đã tạo hoặc đã duyệt.

Với sách của mình, dùng [mẫu yêu cầu](examples/demo/request.json) ngoài Git. Lấy `fingerprint` và ID đoạn từ `book.json` đã duyệt. Với mỗi ID trong `targets`, ghi số lượng cho từng loại cần soạn (`mcq`, `flashcard`, `cloze`), số nguyên từ 1 đến 1.000.000. Bỏ loại không cần. Không có tỷ lệ mặc định. Chọn đoạn đủ căn cứ; mã lạ, khóa lặp hoặc mục `reference` làm dừng cả lệnh.

Giữ nguyên cả dự án và thư mục đã xuất. Lệnh kiểm biên nhận, chạy lại QA và kiểm quyết định duyệt. Dự án phải tái tạo đúng bản đã xuất, kể cả hình và HTML. Nếu khác, kiểm tra phiên bản công cụ và dữ liệu thay vì tự thay mã đã lưu. Chọn đích mới bên ngoài thư mục bản đã duyệt.

Kế hoạch lưu số lượng theo thứ tự nguồn, chương, trang, mã đoạn, tọa độ bảng/hình nếu có, SHA-256 của nguyên văn và trường `vi` trước khi bỏ dấu ngắt, mã băm bộ quy tắc và biên nhận. Lưu riêng `plan_sha256` để đối chiếu. Giữ kế hoạch riêng tư dù không chứa nguyên văn hay đáp án. Kế hoạch chưa ràng buộc `drafts.json`: khi thêm học liệu phải kiểm tra, phản biện và duyệt chuyên môn lại.

## Dùng nguồn của mình

Tạo dự án ở thư mục riêng, **ngoài checkout Git**. Chọn **một** đầu vào:

```sh
python -m booktranslate init chapter.md --format luka --book demo --chapter ch01 --title "Chương mẫu" --out ../local-book
python -m booktranslate init batch_01_vi.json --format gmhs --assets ./assets --book demo --chapter ch01 --title "Chương mẫu" --out ../local-gmhs
python -m booktranslate init input.pdf --format pdf --first 1 --last 3 --book demo --chapter ch01 --title "Chương mẫu" --out ../local-pdf
```

Chỉ lựa chọn PDF cần cài riêng `pypdf` (đã thử 6.21.4). Chỉ mở tài liệu đáng tin cậy. Trang trắng hoặc không trích được chữ sẽ dừng. **Không có OCR hoặc dàn trang PDF giống bản in.**

Nếu `init` trả về `"pdf_page_marker_only": [2]`, hãy mở trang thứ 2 của PDF: phần chữ lấy được có thể chỉ là số trang, còn thân bài nằm trong ảnh. Nếu thiếu nội dung, dừng dịch trang đó và bổ sung nguồn đã đối chiếu. Cảnh báo cũng xuất hiện trong `proof.html`; chỉ xác nhận khi đã xem bản gốc. Không có cảnh báo không có nghĩa là đã lấy đủ chữ.

| Bước | Thao tác |
|---|---|
| 1. Nguồn | Kiểm tra trang, đoạn, hình và ô bảng trong `source.json`. `init` tạo luôn `project.json` và `translations.json`. Khi nhập lô GMHS, nội dung `vi` sẵn có vẫn là bản nháp. |
| 2. Dịch | Đặt quy tắc riêng tại `glossary_rules.json` cạnh manifest. Điền đúng trường `vi` trong mỗi unit; giữ nguyên `uid`, `en`, hàm băm, thứ tự và thẻ. Nếu sửa nguồn, dùng `prepare` để tạo gói trống mới, đối chiếu rồi đưa từng bản dịch còn đúng vào gói mới. |
| 3. Học liệu | Tuỳ chọn: thêm `"study": "drafts.json"` vào manifest. Dùng mẫu [drafts.json](examples/demo/drafts.json) để ghi chứng cứ trích nguyên văn từ bản dịch. Không khai báo `study` nếu chỉ làm sách. |
| 4. Đối chiếu | Chạy `check`. Xem `proof.html` và `qa.json`. Sửa mọi lỗi, chạy lại với đích mới; đọc từng cảnh báo, kiểm tra cả ngữ nghĩa và ngữ cảnh. |
| 5. Duyệt và xuất | Người duyệt điền tên vào `reviewer` của `review.json` mới nhất, đổi `approve_book` thành `true`, chỉ bật `approve_study` khi có học liệu đã duyệt, ghi chính xác các ID cảnh báo đã xem vào `acknowledge`. Dùng `release`, sau đó `verify`. |

Ví dụ sau khi điền xong dự án Luka và duyệt thủ công:

```sh
python -m booktranslate check ../local-book/project.json --out ../proof-01
python -m booktranslate release ../local-book/project.json --review ../proof-01/review.json --out ../release-01
python -m booktranslate verify ../release-01
```

**Không dùng `review.json` cũ sau khi sửa nội dung.** Lệnh xuất chạy lại QA và kiểm dấu vân tay của nguồn, quy tắc, bản dịch, ảnh, học liệu và các phát hiện. Đổi một trong các thành phần này phải duyệt lại. Đây là xác nhận cục bộ, không phải chữ ký số hay xác thực danh tính.

## Lưu và tiếp tục bản dịch dở

Để biết đoạn tiếp theo cần dịch, chạy:

```sh
python -m booktranslate progress ../local-book/project.json
python -m booktranslate checkpoint ../local-book/project.json --out ../save-01
```

- `progress` chỉ đọc nguồn và gói dịch. Xem `total`, `filled`, `pending`, `next_uid` chung và từng chương, theo thứ tự nguồn. Chỉ `vi: ""` là chưa điền. Mục tham khảo điền sẵn tính vào `filled`. Hết ô trống (`needs_check`) **chưa** có nghĩa là dịch đúng hay đã duyệt. Dùng ID không chứa thông tin riêng vì kết quả hiển thị mã chương và đoạn.
- `checkpoint` cần thêm bộ quy tắc hợp lệ. Lệnh ghi vào **thư mục mới**, trả `checkpoint_sha256`. Giữ mã này tách khỏi thư mục lưu. Bên trong có `draft.json` chứa nguyên văn gói song ngữ và `checkpoint.json` chứa dấu vân tay. Giữ cả hai ngoài Git. Đây không phải bản sao đầy đủ của dự án: phải giữ riêng nguồn, hình, cấu hình, quy tắc và học liệu.
- Nếu bản dịch đang có vẫn tốt, cứ sửa tiếp các ô trống. **Không xoá bản hiện tại để thử khôi phục.** Chỉ khi tệp dịch đã mất, thay `SHA_DA_LUU` bằng mã đã lưu độc lập rồi chạy:

```sh
python -m booktranslate resume ../local-book/project.json --from ../save-01 --expected SHA_DA_LUU
python -m booktranslate progress ../local-book/project.json
```

`resume` không trộn hai bản. Tệp giống hệt → `unchanged`, không viết lại bản dịch. Tệp khác, đổi nguồn/hình, quy tắc, cấu hình, gói không đúng UID/thứ tự hoặc sai mã → dừng, không ghi đè. Bản khôi phục giữ nguyên từng byte. Sau `restored`, giữ cả tệp ẩn `.medloom-review-<tên tệp dịch>` cạnh dự án: nó mở một vòng duyệt mới, không lưu phê duyệt. Nếu tiến trình bị ngắt, chạy lại cùng lệnh với đúng mã: nếu đã tạo tệp dịch nhưng chưa dọn liên kết tạm, lệnh chỉ gỡ liên kết thuộc đúng vòng khôi phục và gói có nội dung trùng từng byte. Mọi liên kết cứng khác đều bị từ chối. Khi dịch đủ, chạy lại **`check` rồi duyệt chuyên môn**; quyết định trước khôi phục không còn hợp lệ, kể cả khi nội dung trùng khớp. Nội dung không đổi vẫn có dấu vân tay duyệt và biên nhận mới.

Chỉ chạy ở thư mục cục bộ riêng, không có người hay ứng dụng khác đang ghi. Cần hệ thống tệp hỗ trợ liên kết cứng khi khôi phục (ví dụ NTFS); không dùng ổ mạng. Không sửa/xóa mã vòng: đây là chốt tránh nhầm trên máy tin cậy, không chống người có quyền sửa tệp. Không tự dịch, kiểm chứng y khoa hay đồng bộ.

## Kiểm thử và phạm vi

```sh
python -B -m unittest discover -s tests -v
python -B -S -m unittest discover -s tests -v
```

Lượt `-S` chỉ dùng thư viện chuẩn và bỏ qua ca cần pypdf. Xem [hợp đồng dữ liệu](docs/format.md), [quy trình kiểm tra](docs/validation.md) và [nguồn gốc mã, giấy phép](THIRD_PARTY_NOTICES.md).

Không nhập lại vào ứng dụng học, xuất Anki, đồng bộ Drive/Git, tải hình từ URL hay dùng API có phí. JSON xuất là định dạng trao đổi riêng v1, **chưa** phải gói nhập QBank. Kho chỉ chứa mã, tài liệu và dữ liệu tổng hợp; đừng đưa sách, bản dịch, glossary, bộ đề, thông tin xác thực hoặc đầu ra riêng vào Git.
