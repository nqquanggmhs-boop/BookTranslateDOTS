# Kiểm kỹ thuật trên đúng cặp PDF cuối

`python -B -m booktranslate.final_review` tạo hai phiếu **trống**, sau đó
đối chiếu hai phiếu đã kiểm với bản dựng lại. Chỉ dùng trong thư mục riêng
ngoài Git, trên một bộ đầu vào chỉ đọc. Không chỉnh sửa bản cũ. Dùng cùng
phiên bản công cụ PDF và cùng phông với lần dựng.

## Chọn đúng quy trình

Giữ nguyên đối số của lần dựng, kể cả phông, PDF nguồn, phiếu và SHA-256 đã
nhận độc lập. Thay `--out THƯ_MỤC_ĐÃ_DỰNG` bằng `--proofs THƯ_MỤC_ĐÃ_DỰNG`.
Không truyền đầu ra ghép theo đường kiểm vùng hoặc lấy bản nền làm bản cuối.

- `table`: [bảng đã ghép](full-page-proofs.md), dùng `composition-audit.json`.
  Nếu có hình, mỗi hình phải có crop đối chiếu và nhãn Tier 1 trên ảnh.
- `tier2`: [khóa song ngữ toàn trang](tier2-pages.md), dùng
  `tier2-pages-audit.json`. Kiểm cả hình nguyên vẹn lẫn từng dòng khóa.
- `vector`: [nhãn vector](vector-proofs.md), trỏ tới **thư mục cha** chứa
  `summary.json` và `proofs/`. Mỗi hình cần bằng chứng vector trên PDF nguồn.
- Với `tier2` và `vector`, thêm `--batch batch.json --source-layout layout.json`
  trỏ đến đúng hai tệp GMHS **trước khi nhập**. Giữ `--layout plan.json`
  cho bản đo đã đối chiếu. Cần đủ số trang PDF và trang in nguyên dương,
  tăng theo thứ tự. Không suy số trang thiếu, không tự chuyển quy trình.
  Trang ghép nhiều chế độ chưa hỗ trợ ở đây. Dừng nếu còn nhãn chưa xác minh.

## Hai người kiểm độc lập

Ví dụ PowerShell cho bảng, dùng mảng `$src` trong hướng dẫn ghép trang.
Dùng `python -B -m booktranslate.final_review tier2 --help` hoặc `vector --help`
để xem đúng tập đối số cho hai trường hợp còn lại.

```powershell
$pair = @('table') + $src + @('--scope','signed-composition-scope.json',
    '--expected',$scopePin,'--proofs','composed')
python -B -m booktranslate.final_review @pair --out forms
```

1. Dựng lại bằng đúng bộ dựng gốc trong thư mục tạm. Nếu SHA-256 của một
   byte đầu ra hoặc biên bản không khớp thì dừng. So trang nguồn, trang in,
   nhãn, ô trống, đơn vị, số và dấu. Cờ cảnh báo còn trong phạm vi để kiểm.
2. Hai người khác nhau, không phải người chuẩn bị, lần lượt nhận bản sao
   `forms/content.json` (dịch, thuật ngữ, dẫn nguồn, nhãn và bảng) và
   `forms/appearance.json` (đối chiếu ở 300 DPI, chữ, hướng, tràn/cắt và hình).
   Mỗi người mở **cả hai PDF cuối** cạnh nguồn. Đối chiếu từng trang và ID ở
   cả hai bố cục; kiểm dấu, số, lũy thừa, đơn vị, thứ tự và mọi cảnh báo.
   Điền tên tại `reviewer`, chỉ đặt từng mục `checks` thành `true` sau khi kiểm.
   Nếu có lỗi, ghi trong `unresolved` và dừng; sửa nguồn rồi dựng, kiểm lại.
   Không sửa `scope`, tự điền hàng loạt hoặc ký hộ. Nhận băm từng phiếu đã
   kiểm từ chính người kiểm qua kênh riêng, không tự tin vào tệp đến cùng.
3. Dùng lại đúng đối số, với hai phiếu và hai băm chữ thường:

```powershell
python -B -m booktranslate.final_review @pair --out evidence `
    --content checked-content.json --content-pin $contentPin `
    --appearance checked-appearance.json --appearance-pin $appearancePin
```

Chỉ khi cả hai phiếu khớp bản dựng lại mới có `technical-receipt.json`.
Đối chiếu `scope.outputs.original` và `scope.outputs.reflow` trước khi bàn
giao riêng từng lô. Không tự gửi tài liệu. Băm, tên và khai báo **không xác
thực danh tính**, không chứng minh đọc đủ nguồn hay đúng ý nghĩa lâm sàng.
Không tạo gói v1, không duyệt sách, không phát hành hoặc thay chuyên gia.
Bài kiểm `python -B -m unittest tests.test_final_review -v` dùng hình giấy
mô phỏng. Ca bị bỏ qua khi thiếu bộ dựng không phải là đã dựng đạt.
