# Trích vùng hình được đo từ PDF gốc

Bước đọc nguồn ngoại tuyến dành cho hình vector (gồm chữ vẽ trực tiếp trong PDF)
hoặc hình có raster nền và chữ vector. Đầu ra là PNG RGB nén **không mất dữ
liệu sau khi raster hóa** theo phép dựng đã chọn, không phải bản vector. Không
sửa PDF, không xóa nhãn, không cần tài khoản hoặc dịch vụ ngoài.

1. Lấy SHA-256 PDF từ nguồn tin cậy và đối chiếu đúng sách, ấn bản, số trang
   **PDF** từ 1, không dùng số trang in thay thế.
2. Đo bốn tọa độ (trái, trên, phải, dưới) bằng điểm từ góc trên trái của trang PDF.
   Chọn DPI nguyên 300–600 sao cho các biên chạm lưới pixel tại DPI đã chọn.
   Chỉ hỗ trợ trang thẳng, cropbox/media box trùng nhau, đơn vị PDF chuẩn.
   Mặc định từ chối trang có chú thích PDF; ngoại lệ hẹp ở dưới.
3. Chạy với Python 3.12 và gói cục bộ Pillow, pypdf, pypdfium2; không tải
   font/gói từ tài liệu. Ví dụ trung tính:

```sh
python -m booktranslate.source_crop source.pdf --expected SHA_PDF --page 2 --bbox 10 10 250 130 --dpi 360 --out crop-review
```

`crop.png` và `crop-receipt.json` lưu SHA nguồn và PNG, SHA điểm ảnh RGB,
trang, kích thước trang và crop, DPI và phiên bản PDFium. Hai lần chạy cùng
nguồn, đo, DPI và môi trường PDFium trên cùng đường dẫn dựng cho cùng điểm
ảnh và băm; khác phiên bản, hệ thống hoặc đường dẫn dựng khác (ví dụ dựng cả
trang xong mới xén) có thể thay độ khử răng cưa. Không yêu cầu hai đường dựng
khác nhau có cùng byte. Nếu băm thay đổi, kiểm một bộ bằng chứng mới.

## Trang có liên kết nằm ngoài hình

Sau khi kiểm nguồn, có thể thêm `--allow-outside-links` vào lệnh trên. Công cụ
chỉ nhận tối đa 512 chú thích dạng `/Link` hình chữ nhật đơn giản. Cả pypdf
và PDFium phải xác nhận cùng số lượng, loại và vị trí. Viền tối đa 1 pt,
khoảng cách đến hình phải **lớn hơn 2 pt**. Chỉ nhận liên kết có đích nội bộ
đơn giản (`/Dest` hoặc `/GoTo`) hoặc URI HTTP(S) duy nhất. Không nhận action
bổ sung, action nối chuỗi, dạng đích không rõ, hay viền ngoài kiểu nét liền.
Nếu có hình dạng khác, khung
đảo chiều, phạm vi hiển thị chưa rõ, `/AP`, `/QuadPoints`, hoặc bất kỳ
liên kết nào quá gần, dừng để kiểm thủ công. Không sửa PDF hay xóa liên kết
để chạy lại.

PDFium dựng từ nguyên bộ byte nguồn với lớp chú thích bật. Trong biên nhận,
`outside_links` ghi SHA-256 PDF, trang vật lý, từng `rects_pdf_pt` và
`pdfium_rects_pdf_pt` tính từ góc dưới trái. `boxes_pt` lấy bao ngoài của cả
hai đầu đọc sau khi đổi về gốc trên trái, tránh sai số làm tròn sát vùng. So khớp
`outside_links_sha256` khi kiểm; không mở hoặc ghi đích liên kết.

Chỉ dùng kết quả cho **vùng hình**. [Khóa Tier 2](tier2-key.md) sẽ dựng lại
từ nguồn sau khi kiểm độc lập, đối chiếu cả biên nhận, và chặn nếu liên kết
chạm vùng bảo vệ của khóa hoặc chú thích hình. Không có chỗ đặt khóa thì
dừng. [Ghép toàn trang](tier2-pages.md) vẫn từ chối trang liên kết vì chưa
bảo toàn được điều hướng. Không coi PNG hay bản kiểm vùng là bản sao 1:1.

Trạng thái `needs_source_crop_review` không phải xác nhận giữ đủ thông tin.
Mở bản gốc và PNG cạnh nhau, kiểm vùng, nhãn, biểu tượng, màu, bảng, đường kẻ
và số/dấu/đơn vị. Không chọn vùng nhỏ hơn để bỏ phần khó; không ép trắng đen
toàn hình hoặc coi dải xám quanh chữ vector là được phép xóa. Lỗi trả mã khác 0
và không ghi thư mục đầu ra; lần thử lại dùng thư mục mới. Không đưa hình,
tài liệu có bản quyền hay bằng chứng vào Git.

Mẫu kiểm chỉ dùng giấy mô phỏng có chữ vector xoay, vector màu và bitmap độc
lập: `python -B -m unittest tests.test_source_crop -v`. Môi trường không cài
thư viện tùy chọn chỉ chạy bài kiểm SHA, không xác nhận đã dựng PNG.
