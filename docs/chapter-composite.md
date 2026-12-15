# Kiểm kê hỗn hợp cả chương: nhãn tại chỗ và khóa dịch tách trang

Đây là cổng **kiểm bằng chứng**, không phải bộ ghép hay xuất PDF. Tối đa ghi `composite_review_required`: đã đối chiếu cả chương và dựng lại các thành phần kiểm kỹ thuật trên máy, nhưng **chưa có hai PDF nghiệm thu cả chương** và chưa duyệt chuyên môn. Không dùng để vượt HOLD của [luồng cả chương tiêu chuẩn](proof-bundle.md).

## Chuẩn bị ngoại tuyến, ngoài Git

- Một lô GMHS trực quan cho toàn bộ chương, bản đồ gốc đã nhập, PDF gốc đúng ấn bản, kế hoạch đo, hai tệp thuật ngữ, phiếu kiểm kê `scope.json` và phiếu mặt nạ `ink.json`. Tách số trang PDF đầu/cuối từ phân công; không suy từ lô. Tệp thật, băm riêng, font và kết quả không vào Git.
- Người đối chiếu **khác người chuẩn bị lô** kê độc lập tất cả trang, số in tăng dần, ID mục theo thứ tự, ID hình và ID nhãn. Không tự gọi ảnh chưa phân loại là Tier 2. Ghi một luồng cho mỗi hình: `tier1` nếu có nhãn trực tiếp; `detached` chỉ với hình đã có bằng chứng [đối chiếu khóa tách trang](tier2-companion.md). Trang có một hoặc nhiều hình tách trang dùng `detached`, trang còn lại dùng `standard`. Luồng thử yêu cầu cả hai loại hình trong cùng chương.
- Giữ nguyên PDF gốc; bộ này chỉ chấp nhận chữ ngang đơn giản, hình RGB nội tuyến, không có chú thích/liên kết PDF hay lệnh vẽ ngoài danh mục. Mọi nhãn ở đây cần người kiểm xác nhận nguồn tiếng Anh. Không gán `en` cho tiếng Đức hoặc ngôn ngữ chưa được đối chiếu. Không tự phóng ảnh mật độ thấp để qua ngưỡng. Không hỗ trợ trang chuyên biệt khác, bảng xoay/gộp, ảnh không có danh mục nhãn, hay bản đồ không khớp. Khi HOLD, giữ nguyên nguồn và kiểm riêng.

## Phiếu yêu cầu độc lập

Cấu trúc trên mẫu giấy (thay các chuỗi SHA bằng SHA-256 đã đối chiếu; cung cấp băm của phiếu qua đường riêng):

```json
{
  "schema": 1, "chapter": "paper", "source_pdf_sha256": "SHA_PDF",
  "coverage_sha256": "SHA_SCOPE", "rules_sha256": "SHA_RULES", "glossary_sha256": "SHA_GLOSSARY",
  "prepared_by": "Maker", "reviewer": "Chapter examiner",
  "checked_against_source": true, "unresolved": [],
  "pages": [
    {"source_page": 8, "printed": 3, "route": "standard",
     "ids": ["head", "card", "card-label-1"],
     "figures": [{"id": "card", "route": "tier1", "source_language": "en", "label_ids": ["card-label-1"]}]},
    {"source_page": 9, "printed": 4, "route": "detached",
     "ids": ["archive"], "figures": [{"id": "archive", "route": "detached", "source_language": "en",
       "label_ids": ["lookup-a"], "source_review_sha256": "SHA_CLASSIFICATION",
       "key_sha256": "SHA_KEY", "content_sha256": "SHA_CONTENT", "appearance_sha256": "SHA_APPEARANCE"}]}
  ]
}
```

Mỗi thư mục `companions/<id>` chứa `source-review.json`, `key.json`, hai phiếu đã ký riêng `content.json` và `appearance.json`, và thư mục `proofs` là bản xem thử **nguyên vẹn** của `tier2_companion`. Không thay phiếu gốc hoặc ghép các tệp thuộc hình khác. Phiếu ràng buộc nội dung và người đối chiếu đã nêu, không xác thực danh tính.

```sh
python -m booktranslate.chapter_composite job/project.json --chapter paper --first 8 --last 9 --source-map layout_manifest.json --source-pdf paper.pdf --layout plan.json --coverage scope.json --expected SHA_SCOPE --request chapter-request.json --request-pin SHA_REQUEST --font local.ttf --mask-reviews ink.json --companions companions --out ledger
```

Lệnh đối chiếu tọa độ, mục và số trang nguồn, rồi dựng lại cặp nền trong thư mục tạm. Cặp nền **chưa chứa khóa tách trang**. Với từng hình tách trang, dựng lại và so với khóa, PDF đã xem, trang gốc và băm điểm ảnh của đúng vùng. Kiểm cả hai phiếu kỹ thuật riêng; thiếu, trùng, sai thứ tự hoặc lệch băm thì **HOLD**, mã 2, không tạo thư mục kết quả.

Nếu đạt, chỉ ghi `chapter-ledger.json`; biên nhận chứa băm cặp nền, ánh xạ chú thích nền và các băm/ánh xạ tệp tách trang để dùng cho lần đối chiếu tiếp theo. Không có PDF trong thư mục kết quả. Cần một công đoạn riêng để ghép và kiểm đủ cùng nội dung, trang, thứ tự, liên kết, khả năng đọc trong **cả hai** bố cục. Sau đó vẫn phải duyệt độc lập. Không đổi gói v1.
