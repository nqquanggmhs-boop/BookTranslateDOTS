# Xem trước nhãn hình GMHS: ngang, xoay và nhiều dòng

Công cụ ngoại tuyến tùy chọn này **không** sửa ảnh nguồn, xuất PDF hay cấp
chứng nhận hình. Mỗi lần chỉ kiểm một hình Tier 1 trong [dự án nhập từ
GMHS](gmhs-visual.md), với toàn bộ nhãn đã kê của hình đó. Không dùng nó để
bỏ qua lỗi của [bộ dựng PDF](render-proofs.md). Nếu bộ dựng chưa hỗ trợ
hướng hoặc kiểu chữ, cả hai PDF vẫn phải chờ.

## Thao tác

Cần Pillow, ReportLab và một TTF cục bộ có đủ chữ, kể cả dấu tiếng Việt.
Không đưa tài liệu, phông chữ hay ảnh vào kho. Ví dụ dưới dùng hình giả lập
`model`, không phải mã trang. Mỗi đầu ra cần một thư mục mới.

```sh
python -m booktranslate.label_masks ../paper/project.json --figure model --font ../fonts/Regular.ttf --out ../trial
# Đối chiếu original.png với candidate.png; ghi xác nhận vào bản sao review.json.
python -m booktranslate.label_masks ../paper/project.json --figure model --font ../fonts/Regular.ttf --preview ../trial --review ../examined.json --out ../checked
```

1. Người lập ghi tên vào `prepared_by`. Người kiểm độc lập ghi tên khác tại
   `reviewer`, đối chiếu **từng** nhãn với nguồn, danh mục và nội dung
   `translations.json` hiện tại. Không lấy lại câu cũ trong metadata.
2. Phóng lớn từng dải. Chỉ đặt `ink_only: true` khi vùng xóa chỉ chứa mực chữ.
   Nét đen, mũi tên hoặc mốc trùng màu chữ có thể nằm trọn trong dải và
   không thể phân biệt chắc chắn bằng màu. Nếu có hoặc chưa chắc, **dừng**
   và lập lại vùng đo. Không tự đổi tầng hay xóa nhãn để qua kiểm.
3. Chỉ đặt `direction_and_text_checked: true` sau khi xác nhận vị trí,
   chiều đọc, dấu, đơn vị, từng dòng và nét ảnh xung quanh. Không sửa
   các trường bằng chứng. Khi xác minh, công cụ dựng lại từ dự án, kiểm
   đúng ảnh trước/sau và biên nhận cho đủ nhãn. Tên ghi nhận đối chiếu
   nội bộ, không xác thực danh tính bằng chữ ký số.
4. `mask-receipt.json` chỉ ghi nhận kiểm bản xem trước. Nó không phải
   `mask-reviews.json` của bộ dựng, không thay thế kiểm cả hai bản PDF,
   duyệt nội dung hay duyệt chuyên môn.

## Giới hạn và hệ tọa độ

- Ảnh PNG RGB, một khung, không trong suốt, không xoay EXIF, tối đa 16
  triệu pixel, cùng tỷ lệ hai trục, 300–1.200 dpi khi in. Vùng nguồn
  `tier1_axis_candidates[].bbox`, `tier1_axis_vi[].bbox` và vùng xóa
  phải trùng nhau, đúng lưới pixel, không giao nhãn khác. Không tự nới
  hộp. Điểm PDF đo từ góc trái trên; vùng pixel có biên phải/dưới mở.
- Mỗi `affine` là [a,b,c,d,e,f]. Từ chỉ số pixel (x,y) trong ô chữ
  **trước** khi xoay, chỉ số trên ảnh là (ax+by+c, dx+ey+f). Giữ nguyên
  chiều `dir` gốc: [1,0] ngang, [0,-1] đọc từ dưới lên, [0,1] từ trên
  xuống. Cần ghi đúng hướng xoay trong cả ứng viên và nhãn đích.
  Tối đa 8 dòng phân cách bởi `\n`, căn giữa, cỡ `size_vi` /
  `size` đích / `size` nguồn, từ 5 đến 48 pt. Không tự co chữ khi tràn.
- Chỉ một vùng nền sáng trung tính phẳng, mực nguồn đậm (mỗi kênh ≤96)
  và viền sạch. Chặn vùng màu, hướng chéo, kiểu phức tạp, mặt nạ nhiều
  dải, nền chuyển sắc, ảnh không tách chữ an toàn. Chỉ kiểm được nhãn đã
  có trong danh mục; không dùng OCR suy đoán phần thiếu.
- So khớp thứ tự và số lượng dấu so sánh, dấu bằng và dấu đại số,
  kể cả khi không đứng cạnh chữ số (ví dụ `≥`, `≠`, `X+`, `X−`).
  Chấp nhận các cách viết tương đương rõ ràng (`>=`/`≥`, `<=`/`≤`,
  `!=`/`≠`, dấu trừ ASCII/Unicode); không đánh đồng chỉ số trên và dưới.
  Dấu gạch nối ASCII nối từ thông thường không được coi là dấu trừ.
  Máy không xác định được dấu gắn với đại lượng nào: người kiểm vẫn phải
  đối chiếu ý nghĩa, số và đơn vị dựa trên hình gốc.
- Dấu băm ràng buộc dự án, metadata, TTF, ảnh nguồn/ứng viên và từng ô
  cùng kích thước, hướng, văn bản. Kiểm không đổi bất cứ pixel nào ở
  ngoài các ô. Phải xem lại trên máy tin cậy nếu nguồn, phông, nội dung,
  thư viện kết xuất hoặc mã băm thay đổi.

Kiểm thử: `python -B -m unittest tests.test_label_masks -v`. Có thể đặt
`MEDLOOM_TEST_FONT` trỏ đến DejaVu Serif. Thiếu bộ ảnh hoặc phông thì
chỉ chạy kiểm hình học, không được tính đó là đã kiểm bản xem trước.
