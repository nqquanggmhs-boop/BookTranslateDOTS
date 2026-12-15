# Dịch lại một chương từ nguồn tiếng Anh

Cổng tùy chọn, chạy ngoại tuyến. Không thay đổi `checkpoint`, `resume`, `release`
hay biên nhận v1. Không dùng tệp dịch, quyết định duyệt hoặc checkpoint đời cũ
để bắt đầu lượt này. Lưu bản cũ nguyên vẹn ở thư mục riêng để so sánh sau.

## Phạm vi

Một chương GMHS có hình hoặc bảng, trang PDF liên tục và số trang in đã
xác minh, dùng bản thử [proof_bundle](proof-bundle.md) với hai PDF:
`proofs/original.pdf` (bản dịch theo từng trang) và `proofs/reflow.pdf`.
Đây không phải bản sao tuyệt đối của trang nguồn. Chưa nhận đường dựng
bảng xoay, bảng dạng hình, vector, nhãn rời, trang lai khác bộ dựng, nhiều lô
hoặc trang thiếu số in. Chỉ nhận hình Tier 1 có nhãn tại chỗ, không nhận hình
giữ nguyên kèm bảng nhãn kể cả trên cùng trang. Nếu gặp các trường hợp này, dừng và giữ lại bằng chứng riêng.
Không lấy trang chú giải rời, bản tiếng Anh hoặc biên nhận một vùng để
thay cho bản dịch nguyên trang. Không kiểm liên kết hay mục lục toàn sách.

## 1. Khóa lần dịch mới trước khi điền tiếng Việt

Dùng bản sao đáng tin cậy, ngoại tuyến, ngoài Git. Chuẩn bị PDF tiếng Anh
nguyên vẹn, lô **chỉ tiếng Anh** đã đo từ PDF và bản đồ trang. Nhập bằng
[import_gmhs](gmhs-visual.md), đặt cả `GLOSSARY.md` và `glossary_rules.json`
trong thư mục dự án mới. Giữ đủ nhóm luật và đặt `expected_rule_groups`
nếu biết số chính xác. Không trộn học liệu vào lô. Cần các gói PDF và TTF
như [proof_bundle](proof-bundle.md). Chỉ mở nguồn tin cậy.

Ví dụ PowerShell, tại checkout sạch đã kiểm duyệt. Lệnh `engine` băm mã
Python trong gói, không xác thực máy hay tự truy cập Git. Đối chiếu riêng
với người quản lý bản dựng; nhập mã commit 40 ký tự đã xác minh và băm
SHA-256 chữ thường nhận độc lập. Không lấy băm từ tệp nghi có thay đổi.

```powershell
python -B -m booktranslate.chapter_gate engine
$engine = Read-Host "SHA-256 ma goi da duyet"
$commit = Read-Host "Git SHA da xac minh"
$src = Read-Host "SHA-256 PDF nguon"
$common = @('job/project.json','--source-pdf','english.pdf','--pdf-pin',$src,
  '--batch','batch-en.json','--source-layout','source-map.json',
  '--commit',$commit,'--engine-pin',$engine,'--first','8','--last','9')
python -B -m booktranslate.chapter_gate begin @common --out fresh
```

Thay 8 và 9 bằng trang PDF đầu và cuối (đếm từ 1), tra độc lập từ mục lục.
Tệp dịch phải đúng gói mới trống; xóa các ô của lô cũ là chưa đủ. Lệnh
nhập thử lại lô và yêu cầu gói đó cũng trống. Lưu `run_sha256` của
`fresh/generation.json` ở sổ kiểm riêng, **một mã hiện hành cho mỗi chương**.
Mọi lần `begin` tạo mã khác, kể cả khi tệp không thay đổi. Ghim riêng
kiểm kê chương và danh tính tác giả. Không dùng chung thư mục có người khác
đang ghi. Các số và hash chỉ ràng buộc dữ liệu, không chứng minh bản dịch
đã được làm mới, nguồn đúng nghĩa hay người duyệt là ai.

Dịch từ EN. Chỉ dùng checkpoint cùng lượt nếu khôi phục; giữ nguyên mã
vòng duyệt do `resume` tạo. Đối chiếu từng đoạn với PDF. Chạy `check`;
không ghi đè lỗi hoặc tự xác nhận cảnh báo. Đối chiếu nguồn, đo vùng,
kiểm mặt nạ theo [bước 2–3](proof-bundle.md), dựng đúng thư mục thử
`preview` **chưa ký**. Đặt bản sao phiếu và bằng chứng ngoài thư mục thử.

## 2. Bốn vai trên cùng một cặp tệp

```powershell
$run = Read-Host "run_sha256 cua luot hien hanh"
$scope = Read-Host "SHA-256 phieu kiem ke da doi chieu"
$proof = $common + @('--run','fresh/generation.json','--run-pin',$run,
  '--coverage','scope.json','--expected',$scope,'--layout','plan.json',
  '--font','Regular.ttf','--mask-reviews','ink.json','--preview','preview')
python -B -m booktranslate.chapter_gate review @proof --out forms
```

Bỏ `--mask-reviews` và tên tệp nếu không có mặt nạ. Giữ đúng các phông
đã dùng để dựng hai PDF. Lệnh tạo bốn phiếu trống. Từng người đối chiếu
tài liệu và điền riêng `reviewer` và từng mục `checks`, không ký thay:

- `producer`: người dịch của lô, xác nhận dịch lại từ EN, không tái sử dụng.
- `source`: người kiểm nguồn độc lập; đối chiếu với PDF, đủ trang, đối tượng,
  thứ tự đọc, tài liệu tham khảo và cả hai tệp thuật ngữ. Hai tên đầu
  phải đúng với `prepared_by` và `reviewer` của phiếu kiểm kê.
- `content`: kiểm nghĩa, số liệu, đơn vị, dấu, nhãn và trích dẫn.
- `appearance`: so cả hai bố cục với nguồn từ 300 DPI, kiểm vùng cắt và tràn.

Tên phải khác nhau. Dùng bí danh riêng tư đã xác minh ngoài ứng dụng. Đọc
báo cáo QA và từng cảnh báo, kiểm cả hai PDF. Nếu chưa giải quyết, ghi vào
`unresolved` và dừng; không chuyển phiếu cũ sang lượt mới. Ví dụ sau khi
nhận bốn phiếu và bốn băm độc lập:

```powershell
$proof += @('--producer','producer.json','--producer-pin',(Read-Host 'SHA producer'),
  '--source','source.json','--source-pin',(Read-Host 'SHA source'),
  '--content','content.json','--content-pin',(Read-Host 'SHA content'),
  '--appearance','appearance.json','--appearance-pin',(Read-Host 'SHA appearance'))
python -B -m booktranslate.chapter_gate review @proof --out evidence
```

Mã 2: dừng, không có bằng chứng mới. Mã 0 với `technical_evidence_only`:
lưu riêng băm biên nhận, toàn bộ đầu vào, phiếu, biên bản và hai PDF.
`chapter-receipt.json` không chứa nội dung sách. Nó không thay thế duyệt y khoa,
xác thực danh tính, cấp phép tải lên, xuất bản hoặc chứng nhận toàn sách.
Nếu thay nguồn, glossary hoặc mã, khởi tạo lượt mới; sửa nháp thì kiểm lại,
dựng lại và lấy phiếu mới. Không chuyển phiếu dựa trên tên chương.

Kiểm bằng `python -B -m unittest tests.test_chapter_gate -v`; danh tính và
quyết định trong bộ thử chỉ là dữ liệu mô phỏng giấy.
