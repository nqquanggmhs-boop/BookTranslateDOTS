# Bằng chứng vùng ảnh lưu trữ có cắt hoặc nhiều mảnh

Chỉ dùng cho **một vùng ảnh nguồn đã đo**, trong thư mục riêng ngoài Git. Không chạy OCR, không thêm chữ lên ảnh, không ghép trang và không thay đường đọc hoặc duyệt v1. Biên nhận này không tự xác nhận đủ hình của cả chương.

1. Ghim đúng PDF bất biến và chỉ số trang vật lý. Dùng chính [bộ trích vùng](source-crop.md) để tạo PNG và biên nhận ở lưới 300–600 DPI, hoặc [luồng Link tham chiếu có Form rỗng](tier2-companion.md) nếu trang đạt đúng quy trình đó. Đặt `link_mode` thành `none`, `outside` nếu đã dùng chế độ Link thường bên ngoài, hoặc `blank_reference` nếu đã dùng đúng luồng Link Form rỗng. Không xóa liên kết khỏi PDF chỉ để qua kiểm tra.
2. Người đo và người đối chiếu phải khác nhau. Trong phiếu `scope.json`, nhập mã băm PDF và biên nhận, đúng trang, hộp và DPI của lần trích; kê **mọi mảnh ảnh thực sự giao vùng trích** theo thứ tự vẽ. Ghi số đối tượng PDF và generation, vị trí đặt nguyên ảnh, phần ảnh hiện trong vùng trích sau các hộp cắt, và số mẫu gốc. Hộp dùng đơn vị điểm PDF, gốc trên trái: `[trái,trên,phải,dưới]`. Người đối chiếu kiểm nguồn, không chép mục từ báo cáo chạy thử. Nếu còn quyết định chưa giải quyết, không ghi đạt.
3. Nhận SHA-256 phiếu từ người đối chiếu qua kênh riêng. Ví dụ cấu trúc cho mẫu giấy (thay các giá trị SHA và tọa độ/ID bằng số đo thực):

```json
{
  "schema": 1, "source_pdf_sha256": "SHA_PDF",
  "pdf_page": 1, "bbox_pt": [23.8, 41.8, 124.2, 86.2], "dpi": 360, "link_mode": "none",
  "crop_receipt_sha256": "SHA_CROP_RECEIPT",
  "prepared_by": "Paper maker", "reviewer": "Plate examiner",
  "checked_source_image_only": true, "unresolved": [],
  "tiles": [
    {"object": [5, 0], "placement_pt": [20.0, 38.16, 92.0, 90.0],
     "crop_part_pt": [24.0, 48.0, 83.0, 85.0], "size_px": [200, 144]},
    {"object": [6, 0], "placement_pt": [88.0, 44.8, 124.0, 88.0],
     "crop_part_pt": [88.0, 44.8, 124.0, 86.2], "size_px": [100, 120]}
  ]
}
```

```sh
python -B -m booktranslate.archival_crop source.pdf --scope scope.json --expected SHA_SCOPE --crop crop/crop.png --receipt crop/crop-receipt.json --out archive-proof
```

Công cụ dựng lại **chính** PNG và biên nhận đã ghim qua luồng gốc, rồi dùng pypdf và PDFium đối chiếu trực tiếp vị trí, hộp cắt hình chữ nhật và số mẫu. Từ chối nội dung không phải ảnh chạm vùng bảo vệ. Chỉ hỗ trợ ảnh XObject trực tiếp, 8 bit, biến đổi trục dương, không có mặt nạ hoặc Form lồng. Màu hỗ trợ có giới hạn: DeviceGray/RGB/CMYK hoặc Separation có bộ biến đổi sắc độ mũ sang DeviceCMYK. Trường hợp còn tranh cãi, kiểu cắt khác, thao tác vẽ chưa hỗ trợ, số mảnh sai hay bằng chứng đã đổi: **HOLD** và không tạo đầu ra. Không tạo lại ảnh ở mật độ giả để vượt kiểm tra.

Nếu đạt, chỉ ghi `archival-crop-evidence.json` với trạng thái `source_image_evidence_only`. Mỗi mảnh có mật độ vật lý gốc (số mẫu chia kích thước đặt theo inch, không suy từ DPI trích) và SHA của byte ảnh gốc sau thông dịch bộ lọc được hỗ trợ (JPEG giữ byte DCT). Hai bộ đọc xác nhận hình học, không phải màu RGB tương đương giữa bộ dựng. Bằng chứng này không phải phiếu duyệt ngôn ngữ, không xác nhận vùng có đủ nhãn và không chứng minh đã tạo hai PDF.
