# Nhúng nhãn đã kiểm vào hai PDF đối chiếu

Đây là tùy chọn của `booktranslate.proof_bundle` cho hình Tier 1 có chữ tách
được từ PDF nguồn. Kết quả là hai bản **chờ duyệt**, không phải bản phát hành
hay phê duyệt y khoa. Đối tượng chữ chỉ dùng để kiểm, không sửa PDF nguồn.
Trong hai PDF đích, chữ trên hình là điểm ảnh, không phải lớp chữ tìm kiếm.

## Chuẩn bị

1. Làm bước 1–2 trong [quy trình đối chiếu](proof-bundle.md). Đối chiếu
   `scope.json` độc lập, gồm cả số trang PDF, trang in và thuật ngữ. Giữ
   `GLOSSARY.md`, quy tắc, PDF, phông và mọi bản chạy bên ngoài Git.
2. Với từng hình có đối tượng chữ, dùng [kiểm lớp chữ](vector-labels.md),
   cùng một PDF nguồn đã xác minh cho toàn lô. Dùng đúng phông, cỡ đo và DPI.
   Ví dụ cho hình `model`, đặt bản xem trước ở `labels/model/preview`,
   phiếu đã kiểm ở `labels/model/review.json`, kết quả kiểm ở
   `labels/model/checked/mask-receipt.json`. Người lập trùng với
   `scope.json`; người kiểm khác người lập. Nhận SHA-256 của phiếu từ người
   kiểm qua kênh riêng. Không sử dụng phiếu mẫu hay tự điền kết quả kiểm.
3. Nếu còn hình Tier 1 chỉ có ảnh raster an toàn, vẫn theo [quy trình
   raster](label-masks.md) cho riêng các hình đó. Không đổi phương pháp để
   né lỗi. Hình không tách được không thuộc đường này. Dừng khi có phần
   hình chưa định danh, nhãn chạm nét đồ thị hoặc chưa đọc được dấu, đơn vị.
4. Lập `labels/index.json` với mọi biên nhận Tier 1. Thay các ký hiệu
   `SHA_*` bằng băm chữ thường của đúng tệp nguyên byte. `vector_figures`
   **chỉ** chứa mã hình dùng lớp chữ và DPI nguyên tương ứng (300–600).

```json
{
  "schema": 1,
  "coverage_sha256": "SHA_SCOPE",
  "layout_sha256": "SHA_PLAN",
  "receipts": {"model": "SHA_RECEIPT_MODEL"},
  "vector_source_sha256": "SHA_SOURCE_PDF",
  "vector_figures": {"model": 360}
}
```

## Dựng và kiểm

Nhận băm chỉ mục từ người kiểm sau khi đối chiếu mọi phiếu. Cung cấp băm PDF
nguồn từ kênh độc lập, không lấy chỉ mục làm căn cứ tin cậy duy nhất.

```powershell
$scope = Read-Host "SHA-256 phạm vi đã kiểm"
$index = Read-Host "SHA-256 chỉ mục đã kiểm"
$source = Read-Host "SHA-256 PDF đã xác minh"
python -m booktranslate.proof_bundle job/project.json --layout plan.json --coverage scope.json --expected $scope --font Regular.ttf --label-reviews labels/index.json --label-pin $index --vector-source source.pdf --vector-pin $source --out pair
```

Lệnh tái tạo từng ảnh từ trang vật lý, đối tượng chữ và bản dịch hiện tại,
kiểm cả năm ảnh bằng chứng, phiếu và biên nhận. Hình rộng hơn 507 pt sẽ dừng
để tránh thu nhỏ chữ. Lệnh đọc lại vị trí, trang, kích thước và điểm ảnh
nhúng trong **cả hai** PDF. Không được đổi cả khoảng trắng giữa các nét chữ.
Sai lệch làm hủy toàn bộ cặp mới. Không tự chuyển sang mặt nạ hình chữ nhật,
chú giải bên ngoài hay OCR.

Kiểm riêng `pair/proofs/original.pdf`, `pair/proofs/reflow.pdf` và
`layout-audit.json` trong cùng thư mục. `pair/summary.json` phải ghi
`needs_independent_reviews`. Trường `vector_proofs` và `bundle_scope` trong
hai phiếu chờ duyệt ghim PDF nguồn, trang, DPI, biên nhận, phiếu, ảnh bằng
chứng, đối tượng chữ và mặt nạ. Băm bảo vệ tính toàn vẹn, không xác minh danh
tính. Các phiếu chưa xác nhận hình, ý nghĩa lâm sàng hay nội dung dịch.

**Dừng tại đây.** Không dùng bước xuất v1. Để ghép bảng cùng trang, bộ ghép
cần hỗ trợ riêng việc tái dựng bằng đúng cặp tham số nguồn, xác minh lại
`vector_proofs`, chỉ mục, ảnh cắt, hai PDF và băm kiểm bố cục. Sau khi ghép
vẫn cần kiểm độc lập cả hai trang cuối, duyệt biên tập và chuyên môn.
