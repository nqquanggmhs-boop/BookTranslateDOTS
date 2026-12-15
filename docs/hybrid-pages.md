# Hai hình khác cách Việt hóa trên cùng một trang

Đây là đường **dựng bản kiểm**, không phải phát hành. Lô phải có đúng hai
hình trên cùng trang: hình đầu là Tier 1 với lớp chữ tách an toàn, hình sau
là Tier 2 có chứng cứ không tách được, đứng cuối thứ tự đọc của trang đó.
Các trang khác trong lô không được có thêm hình. Không xóa nhãn hoặc đổi
phân loại để vừa phạm vi này.

1. [Kiểm kê toàn lô](proof-bundle.md), gồm cả trang PDF và trang in, nội
   dung, bố cục đo được và bảng thuật ngữ. Cả hai hình dùng cùng một tệp
   nguồn, bộ chữ và người lập. Đo theo pt từ góc trên trái. Không làm tròn
   số đo để lách kiểm tra căn lưới điểm ảnh.
2. [Kiểm Tier 1](vector-proofs.md) với PDF nguồn ghim SHA-256, phiếu từng
   nhãn, năm ảnh bằng chứng, biên nhận và chỉ mục riêng. Thay chữ ngay trên
   ảnh của bản kiểm, không sửa PDF nguồn. Không dùng bản nền thiếu khóa
   Tier 2 làm kết quả cuối.
3. [Kiểm vùng Tier 2](tier2-key.md) gồm lý do phân loại, mọi nhãn gốc kèm
   bản dịch theo thứ tự, vị trí khóa được đo và hai bản vùng đã xem độc lập.
   Hình vẫn giữ nhãn gốc. Chép đúng chính sách đã duyệt sang bản đo chung.
   [Kiểm chỗ đặt khóa](tier2-pages.md) trên toàn trang, gồm cả vật thể trắng.
4. Nhận bốn SHA-256 độc lập cho phiếu nguồn, kiểm vùng, kiểm kê và chỉ mục.
   Bản dịch, PDF, phông, số đo và phiếu thực luôn nằm ngoài Git. Không điền
   hộ quyết định duyệt. Băm không chứng minh danh tính người kiểm.

```sh
python -B -m booktranslate.hybrid_pages job/project.json \
  --source-pdf source.pdf --scope tier2-source.json --expected "$SOURCE_REVIEW_PIN" \
  --key key.json --font normal.ttf --review region/checked.json --review-pin "$REGION_PIN" \
  --layout plan.json --coverage census.json --coverage-pin "$CENSUS_PIN" \
  --label-reviews labels/index.json --label-pin "$INDEX_PIN" --out new-pair
```

Công cụ tái dựng vùng và bản nền. SHA-256 PDF nằm trong phiếu nguồn Tier 2
đã ghim và phải khớp với nguồn Tier 1. Mỗi PDF cần có đủ hai ảnh theo đúng
vị trí, đúng RGB nhúng và đúng thứ tự nhãn. Bản theo bố cục gốc chỉ thêm
khóa vào vùng đã kiểm trống; bản dàn lại thêm sau hình và chú thích, ngoài
chân trang. Kiểm ảnh trang trước/sau ghép ở 144 dpi không thay cho đối chiếu
bản in ở độ phân giải cao.

Đọc `hybrid-pages-audit.json`: `scope.base.vector_proofs` ghi vết lớp chữ,
`scope.region` ghi nhãn Tier 2 và phiếu kiểm; `scope.segments` là vị trí nội
dung nền; `scope.placements` cho cả hai ảnh và khóa của từng bố cục. Đối
chiếu SHA-256 trong `outputs` với `original.pdf` và `reflow.pdf`. Trạng thái
`needs_combined_visual_review` yêu cầu duyệt lại cả hai trang hoàn chỉnh,
nội dung, hình, thuật ngữ và ý nghĩa chuyên môn. Không xuất v1.

Không đủ chỗ, chữ không tách được, thiếu nhãn, còn đơn vị chưa xác minh,
hình chen giữa, trang bị tách hoặc cần bảng phức tạp: dừng và ghi vị trí.
Không chèn đè hay dời nội dung để lấy chỗ. Phụ lục liên kết cần quy trình
duyệt riêng, không phải bản giống hệt bố cục gốc.

Kiểm thử: `python -B -m unittest tests.test_hybrid_pages -v`. Cài ngoại
tuyến PDFium, Pillow, pypdf, ReportLab và TTF tiếng Việt để chạy phần PDF.
Bài kiểm chỉ có thư viện chuẩn không chứng minh đã dựng hai bản.
