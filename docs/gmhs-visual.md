# Nhập hình, nhãn và bảng đồ họa từ GMHS

Nếu lô có nhãn trục hoặc bảng chứa hình, **dùng lệnh dưới đây thay cho `init --format gmhs`**. Cần cả lô dịch và bản đồ chương: ảnh của bảng đồ họa nằm trong bản đồ, không phải trong lô. Không sửa tệp gốc để qua kiểm tra.

```sh
python -m booktranslate.import_gmhs ../private/batch_01_vi.json --layout ../private/layout_manifest.json --assets ../private/assets --book demo --chapter c01 --title "Chương mẫu" --out ../work-c01-01
python -m booktranslate progress ../work-c01-01/project.json
```

Thực hiện ngoại tuyến, mỗi lần một lô, với thư mục đích mới bên ngoài Git. Có thể dùng lô tiếng Anh để nhận gói còn trống. Không gọi chương trình của bộ cũ, không mở `source_pdf` ghi trong bản đồ, không tải tài nguyên ngoài. Bản nhập luôn là **nháp**, kể cả khi mọi ô đã có tiếng Việt.

1. Đối chiếu từng trang với bản gốc. Trong `source.json`, chú thích hình giữ ID gốc; tiêu đề bảng đồ họa `<id>_title` trở thành `caption` gắn với đúng ảnh. Chú thích dưới bảng vẫn là đoạn riêng. Ô bảng văn bản giữ thứ tự hàng rồi cột, tính từ 1. Bảng đồ họa được giữ nguyên hình, **không suy diễn các ô** từ ảnh.
2. Mỗi nhãn nguồn có ID `<uid>-label-1`, `-2`… theo thứ tự của `tier1_axis_candidates`. Nhãn trục hình đọc từ `text_en`, nhãn đầu bảng từ `en`. Ghép với `tier1_axis_vi[].text_vi` theo đúng vùng chữ gốc: `redact_bbox` khi có, nếu không dùng `bbox`. Không ghép theo thứ tự danh sách dịch. Hộp đặt chữ tiếng Việt có thể khác vùng xóa. Tọa độ là [x0, y0, x1, y1] theo điểm PDF tính từ góc trên trái trang nguồn.
3. Nếu có nhãn gốc chưa dịch, điền `vi` tương ứng trong `translations.json`. Chỉ dùng bản dịch đang được kiểm tra, không dùng lại bản nháp cũ còn lưu trong metadata. Nếu hình **không có nhãn được phát hiện**, chưa thể kết luận rằng có thể giữ nguyên hình. Xem lại cả ảnh raster; khi sót nhãn, đối chiếu và bổ sung đúng danh mục nguồn ở bản sao của cả lô và bản đồ, rồi nhập vào thư mục mới.
4. Thêm `glossary_rules.json` vào dự án. [Kiểm số, dấu, đơn vị, thuật ngữ và duyệt bản dịch](format.md#3-dịch-thuật-ngữ-và-qa) như với dự án v1. `check` và `release` cũ không chứng minh hình đã Việt hóa hay hai PDF đã được dựng đúng.

## Đối chiếu và khôi phục

`gmhs-visual.json` giữ băm SHA-256 của lô, bản đồ và `source.json`, số trang in, kích thước, vùng hình, liên kết nhãn, dữ liệu trình bày gốc và dấu tách. Với `origin.format = "gmhs-visual"`, `origin.input_sha256` là băm của chính tệp này. Mất tệp hoặc thay tệp không khớp sẽ làm dừng nạp dự án, kể cả khi khôi phục bản nháp. Lưu tệp riêng cùng dự án, bản đồ gốc và ảnh. Checkpoint chỉ chứa bản nháp và biên nhận. Các băm phát hiện thay đổi trên máy tin cậy, không xác thực người duyệt hoặc bản quyền.

`pages` là **gợi ý vị trí**, không phải bản dàn trang có thể nghiệm thu. Chỉ một số vùng có tọa độ trực tiếp, như chú thích và tiêu đề. Không tự chia đều các hộp văn bản nhiều cột hoặc ô bảng. Phải đối chiếu và hoàn tất vùng bị thiếu, khoảng ngắt, hướng chữ, màu nền, khoảng đệm và mặt nạ trước khi dựng hình; không lấy hộp bao bảng thay cho hộp từng ô. Giữ danh sách nhãn đã phát hiện ở Tier 1; hình có `tier: null` cần phân loại thủ công.

Trên trang thuộc lô, nếu một vùng hoặc đơn vị có `graphic_bbox` khác `null` nhưng không gắn với chú thích hình hoặc thân bảng đồ họa, lệnh dừng trước khi tạo dự án (`unbound graphic_bbox`). Đối chiếu số trang và ID báo lỗi với ảnh gốc, kiểm tra lại liên kết trên bản sao rồi nhập lại. Không xóa tọa độ để bỏ qua lỗi. Hộp bố cục thông thường (`bbox`) không tự xác định một hình; các trang ngoài lô không thuộc lần kiểm tra này.

Lệnh từ chối dữ liệu không ghép được an toàn, gồm vùng nhãn đích chồng nhau (kể cả với nhãn chưa dịch), vùng nhãn ngoài hình, nhãn dịch không có ứng viên nguồn, dải xóa phụ không có chữ, nhãn HTML phức tạp, bảng xoay, ô rỗng hoặc gộp, hoặc hàng văn bản xuất hiện đồng thời với thân bảng đồ họa. Với các trường hợp này, giữ nguyên bản đầu vào, lập bản đồ đã đối chiếu riêng; không xóa nhãn, ô hay tọa độ chỉ để vượt kiểm tra. Lệnh không OCR, thay chữ trong ảnh hay đọc khối Markdown Luka.

Số trang in là số nguyên dương, hoặc `null` nếu chưa biết. Nhãn chỉ có đơn vị (ví dụ `°C` hoặc `mL/kg`) không bị bỏ qua; người duyệt vẫn phải đối chiếu từng nhãn, kể cả nhãn không có số.
