# Chú thích có liên kết trong bảng xoay

Đây là bản kiểm cục bộ, không cấp duyệt chuyên môn hoặc xuất sách. Dùng
đúng đầu vào, bản đo và hai phông của [bản kiểm nội dòng](table-proofs.md).
Không tách trang rồi xóa liên kết. Không tải PDF, phiếu, tên đích hoặc
phông lên Git. Lệnh cũ vẫn dừng khi thấy chú thích trên trang nguồn.

```powershell
python -m booktranslate.table_proofs @src @extra --linked-footnotes --out work/link-form
# Một người khác đối chiếu rồi gửi SHA-256 của bản đã kiểm riêng.
$pin = Read-Host 'SHA-256 phiếu đã kiểm độc lập'
python -m booktranslate.table_proofs @src @extra --linked-footnotes --review reviewed.json --expected $pin --out work/link-pair
```

- Không điền tọa độ tùy ý. Phiếu ghim băm PDF, trang, đối tượng, vùng bảng,
  thứ tự và cặp số tham chiếu của từng chú thích, vùng bấm, tên và điểm đến.
  `anchor`, `target`, `rect` và `xyz` trong phiếu dùng **điểm PDF từ góc
  dưới trái** (khác với bbox đo từ góc trên trái). `link_plan` tính lại vị
  trí trên từng bản dựng thử trong bộ nhớ. Ảnh RGB của nguồn và hai bản
  thử được ghim ở 144 DPI. Đổi phông, bộ dựng hoặc nội dung phải kiểm lại.
- Chỉ nhận liên kết chữ nhật không viền, một ký tự a–z dạng chỉ số trên
  trong mỗi ô có liên kết hoặc tên bảng; một định nghĩa tương ứng ở chú
  thích. Có thể có nhiều tham chiếu cùng một đích. Chỉ chấp nhận `/Dest`
  hoặc `/GoTo` nội bộ tới mảng hoặc tên cục bộ trong cây tên, giải được
  thành `/XYZ` có hai tọa độ trên đúng trang, không đổi mức phóng. Điểm
  phải cách nét chữ đích dưới 4 pt mỗi chiều, không trùng vùng đích khác.
  Thiếu, thừa, đổi đơn vị, chứa URL hoặc hành động bổ sung đều dừng.
- Kiểm thủ công từng ô, khoảng trắng, thuật ngữ, vị trí dấu, từng mục
  `link:1`… trong `checked`, đủ cả nguồn và hai vị trí tính lại. Giữ nguyên
  trường đo. Điền danh tính người lập, người kiểm khác nhau và xác nhận
  nguồn, thuật ngữ như bước 2 của hướng dẫn bảng.
- Mở từng PDF, bấm từng dấu, kiểm vị trí và ý nghĩa. Công cụ chỉ tạo
  `/Dest` đến trang trong cùng bản kiểm; không sao chép siêu dữ liệu hành
  động từ sách. Hai bộ đọc kiểm lại vị trí và đích, PDFium kiểm vùng bấm
  ở tâm ký tự và đối chiếu toàn ảnh với bản trước khi gắn liên kết. Bất kỳ
  sai lệch nào đều ngăn ghi cả cặp. `needs_visual_review` không phải duyệt.
- Theo mặc định vẫn là vùng bảng riêng, không bỏ qua nội dung xung quanh
  và không đưa qua bộ ghép không hỗ trợ liên kết. Không suy ra nguồn sách
  thật đã đạt từ mẫu thử trung tính.

Kiểm: `python -B -m unittest tests.test_table_links -v` trong môi trường
đầy đủ như bản nội dòng. Không tính phép thử bị bỏ qua là đạt.
