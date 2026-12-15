# Trích vùng hình được đo từ PDF gốc

Bước đọc nguồn ngoại tuyến dành cho hình vector (gồm chữ vẽ trực tiếp trong PDF)
hoặc hình có raster nền và chữ vector. Đầu ra là PNG RGB nén **không mất dữ
liệu sau khi raster hóa** theo phép dựng đã chọn, không phải bản vector. Không
sửa PDF, không xóa nhãn, không cần tài khoản hoặc dịch vụ ngoài.

1. Lấy SHA-256 PDF từ nguồn tin cậy và đối chiếu đúng sách, ấn bản, số trang
   **PDF** từ 1, không dùng số trang in thay thế.
2. Đo bốn tọa độ (trái, trên, phải, dưới) bằng điểm từ góc trên trái của trang PDF.
   Chọn DPI nguyên 300–600 sao cho các biên chạm lưới pixel tại DPI đã chọn.
   Chỉ hỗ trợ trang thẳng, cropbox/media box trùng nhau, không có annotation
   hoặc đơn vị PDF tùy chỉnh; nếu khác thì giữ nguyên nguồn và kiểm thủ công.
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

Trạng thái `needs_source_crop_review` không phải xác nhận giữ đủ thông tin.
Mở bản gốc và PNG cạnh nhau, kiểm vùng, nhãn, biểu tượng, màu, bảng, đường kẻ
và số/dấu/đơn vị. Không chọn vùng nhỏ hơn để bỏ phần khó; không ép trắng đen
toàn hình hoặc coi dải xám quanh chữ vector là được phép xóa. Lỗi trả mã khác 0
và không ghi thư mục đầu ra; lần thử lại dùng thư mục mới. Không đưa hình,
tài liệu có bản quyền hay bằng chứng vào Git.

Mẫu kiểm chỉ dùng giấy mô phỏng có chữ vector xoay, vector màu và bitmap độc
lập: `python -B -m unittest tests.test_source_crop -v`. Môi trường không cài
thư viện tùy chọn chỉ chạy bài kiểm SHA, không xác nhận đã dựng PNG.
