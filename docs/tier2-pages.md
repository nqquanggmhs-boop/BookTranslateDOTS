# Ghép khóa song ngữ Tier 2 vào hai bản kiểm toàn trang

Chỉ dành cho **một** hình có nhãn thật sự không thể tách an toàn, là đơn vị
cuối cùng trong thứ tự đọc của trang. Hình và chú thích không bị vẽ đè.
Khóa EN : VI là lớp chữ riêng, không phải phiên bản xóa nhãn gốc. Cả hai PDF
đều là **bản kiểm**; không tự duyệt chuyên môn hoặc phát hành.

## Dữ liệu cần có

1. Hoàn tất [kiểm vùng Tier 2](tier2-key.md) với nguồn, mã băm độc lập và
   bản kiểm hình của người thứ ba. Giữ cả hai PDF cạnh phiếu đã kiểm. Không
   bỏ ứng viên Tier 1 khỏi lô để đi qua đường này.
2. [Đo và đối chiếu toàn lô](proof-bundle.md) **cùng dự án**, kể cả đoạn
   văn, nguồn trích dẫn, bảng đơn giản và caption. Giữ cả số trang PDF và
   trang in tăng dần. Trong `plan.json`, gán đúng `policy` đã duyệt cho hình
   (không sửa `gmhs-visual.json`); giữ `bbox` và mọi khung văn bản. Kiểm tra
   độc lập bản kê, thuật ngữ, lý do giữ ảnh và thứ tự đọc toàn trang. Người
   chuẩn bị phải khớp với phiếu nguồn. Không lấy mã băm từ một tệp chưa duyệt.
3. Vùng khóa ở bố cục gốc phải được đo trên **PDF gốc**, đúng lưới điểm ảnh
   tại DPI đã chọn cho hình. Không dùng nền trắng bên trong ảnh, hình vẽ,
   bảng hoặc khung chữ. Không thay quy ước tọa độ (điểm từ góc trên trái).
   Dùng cùng TTF thường, cùng môi trường ReportLab, pypdf, Pillow và PDFium.

```sh
python -B -m booktranslate.tier2_pages paper/project.json \
  --source-pdf input.pdf --scope scope.json --expected "$SOURCE_PIN" \
  --key key.json --font normal.ttf \
  --review preview/checked.json --review-pin "$VISUAL_PIN" \
  --layout plan.json --coverage census.json --coverage-pin "$CENSUS_PIN" \
  --out combined
```

Ba mã SHA-256 ứng với phiếu phân loại nguồn, phiếu kiểm độc lập cả hai PDF
vùng hình, và phiếu đối chiếu toàn lô. Tên và mã băm giúp đối chiếu, không
xác thực danh tính. Chỉ dùng dữ liệu cục bộ ở ngoài Git. Không dùng dịch vụ
ngoài. Mỗi lần dựng cần thư mục mới.

## Đọc kết quả và dừng đúng lúc

- Công cụ dựng lại vùng hình và bản nền qua hai bộ dựng gốc; kiểm băm và
  từng byte đã duyệt của PDF vùng. Mọi nhãn được giữ đúng thứ tự và kiểm
  dấu, đơn vị, chú thích, thuật ngữ theo cổng Tier 2. Người kiểm nguồn vẫn
  chịu trách nhiệm về nhãn bị bỏ sót, nghĩa chuyên môn và vùng đo.
- Bản gốc đòi cả xác nhận chỗ trống, không giao với khung đã đo hoặc vật
  thể nguồn và nền trắng khi dựng lại tại DPI đã ghi. Bản dàn lại dành riêng
  chỗ bên dưới nội dung đã dựng, không đè chân trang hoặc co chữ để vừa.
  Khi ghép, chương trình đối chiếu mực khóa và phần còn lại ở 144 DPI,
  đọc lại chữ, thứ tự, ma trận và RGB đầy đủ của ảnh nhúng.
- Mở `original.pdf` và `reflow.pdf` cạnh PDF gốc; đối chiếu từng trang và
  kiểm lại ở 300 DPI. Dùng `tier2-pages-audit.json` để đối chiếu SHA-256,
  mã hình, trang PDF/trang in, nhãn, chứng cứ và tọa độ trên hai bản.
  `needs_combined_visual_review` **không** có nghĩa là đã duyệt nguyên trang.
  Không lấy bản nền thiếu khóa hoặc phiếu kiểm vùng thay cho kiểm trang.
- Không đủ chỗ, nguồn không được đối chiếu, nhiều hình, hình chen giữa
  các đoạn, trang chứa hình bị chia khi dàn lại, bảng xoay/ô gộp, chữ cần
  phông bổ sung hoặc lô vượt giới hạn 32 trang đầu ra mỗi bố cục: dừng,
  ghi lại trang/ID và vùng cần đo lại. Không tự nối phụ lục, không cắt
  nhãn, không tính trang đạt. Trường hợp cần phụ lục phải làm quy trình
  riêng và không gọi đó là bản giống bố cục gốc.

Kiểm thử tổng hợp: `python -B -m unittest tests.test_tier2_pages -v`.
Bài kiểm chỉ có thư viện chuẩn bỏ qua các ca PDF; không tính là đã dựng.
