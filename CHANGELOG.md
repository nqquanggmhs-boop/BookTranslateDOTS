# MedLoom · Nhật ký thay đổi

## Chưa phát hành

### Tính năng

- #20, #26: [Kiểm kê cả chương có khóa dịch tách trang](docs/chapter-composite.md) và dựng lại bằng chứng trên mẫu tiếng Anh tiêu chuẩn. Không tạo cặp PDF hoàn chỉnh hay cho phép xuất v1.

- #20, #26: [Kiểm đủ chương trước khi dựng hai bản xem thử](docs/proof-bundle.md#kiểm-đủ-chương-trước-khi-dựng-hai-bản-xem-thử) cho một lô tiêu chuẩn. Dừng khi thiếu trang, sai danh sách mục hoặc gặp trang cần kiểm riêng; không ký duyệt hay thay gói v1.

- #7: `proof.html` có danh sách lỗi chặn, cảnh báo và học liệu theo thứ tự ưu tiên. Mỗi dòng ghi chương, trang và liên kết hai chiều; không thay bản đọc, quyết định duyệt hay biên nhận.

- #26: [Bản kiểm trang bảng có dòng đầu và số trang in](docs/table-furniture.md) giữ màu nền ô, nét kẻ chung và liên kết đã đối chiếu. Chỉ áp dụng cho trang đã đo đúng phạm vi, không thay bước kiểm trực quan.

- #26: Bản kiểm [liên kết chú thích dùng chung một điểm đáp](docs/table-links.md) chỉ đổi đích sau đối chiếu tên riêng, dấu và phiếu độc lập; không sao chép tác vụ hay hình trang trí của nguồn.

- #26: [Liên kết chú thích bảng](docs/table-links.md) nội bộ cùng trang, có kiểm đích độc lập ở cả hai PDF; mặc định dừng trên nguồn có chú thích.

- #26: [Kiểm chữ trong bảng đã đo](docs/table-proofs.md) với phông nghiêng, chỉ số, dấu ✓ và ô trống. Đối chiếu lớp chữ gốc và đọc lại hai PDF. Chặn trang có liên kết chưa hỗ trợ; không cấp chứng nhận trang.

- #20: [Phiếu kiểm hình và hai bố cục](docs/visual.md) ràng buộc nguồn, hai PDF và báo cáo dàn trang. Phân biệt thay chữ trực tiếp với ảnh giữ nguyên có khóa dịch; không thay đổi xuất v1.
- #20, #26: [Khóa EN–VI tách trang](docs/tier2-companion.md) khi hình Tier 2 không còn chỗ trống. Giữ nguyên PDF gốc, kiểm lại hình, chữ và hai phiếu độc lập. Không chứng nhận bản dịch toàn trang.
- #20, #26: Hỗ trợ chế độ riêng cho [bản tham chiếu không sửa PDF nguồn](docs/tier2-companion.md) khi Link ngoài hình có tọa độ Y đảo và Form rỗng đã kiểm. Không mở rộng quy tắc cắt mặc định hoặc xác nhận trang.
- #9 (bước 1): Lệnh `plan` phân bổ số lượng MCQ, flashcard và cloze theo đoạn đã duyệt, gắn biên nhận và nguồn. Không sinh câu hỏi, không đổi định dạng xuất v1. [Hướng dẫn](README.md#lập-kế-hoạch-học-liệu-từ-bản-đã-duyệt).
- #6: Đếm tiến độ dịch theo chương, lưu gói song ngữ ngoại tuyến và khôi phục khi mất tệp dịch. Khóa SHA-256, không ghi đè bản khác hay dùng lại phê duyệt. Không đổi gói dịch v1. [Hướng dẫn](README.md#lưu-và-tiếp-tục-bản-dịch-dở).

### Sửa lỗi

- #57: Giữ nguyên mẫu số của đơn vị ghép (`⁄`, `∕`) trong bằng chứng, đáp án đúng và phần ẩn của học liệu. Không thay đoạn trích, mã băm hoặc định dạng v1.

- #55: Chặn mất hoặc đổi mẫu số của đơn vị ghép khi gặp `∕`, `PER` hoặc `TRÊN` trong bản dịch và khi đối chiếu đơn vị trên hình. Giữ nguyên ký hiệu đơn vị, chuỗi gốc và cách tính mã băm.

- #49: [Rà soát số trích dẫn sau dấu chấm](docs/format.md#chỉ-số-trên-và-dưới-trong-bản-dịch) trong đoạn văn thay vì đọc nhầm thành số thập phân. Vẫn yêu cầu xác nhận từng cảnh báo và kiểm tra thuật ngữ ở ranh giới số. Không đổi định dạng v1.

- #20, #26: Cho phép [trích hình](docs/source-crop.md) khi đã xác minh từng liên kết nằm ngoài vùng đo. Giữ chặn ghép toàn trang có liên kết; không đổi xuất v1.
- #8: Chặn phương án MCQ và lời dẫn cùng loại bị lặp do dấu tiếng Việt viết tách rời, kể cả khi có thẻ nhấn mạnh. Giữ nguyên yêu cầu trích dẫn chính xác và định dạng v1. [Quy tắc so trùng](docs/format.md#4-học-liệu-và-truy-nguồn).
- #5 (phần học liệu): Tránh cắt sai giới hạn số khi câu có thẻ hoặc dấu tiếng Việt tách rời; giữ trọn số thập phân, phân số, chỉ số và số mũ trong MCQ, flashcard và cloze. Không thay chuỗi bằng chứng gốc hoặc schema v1.
- #13: Khi phần chữ của trang PDF chỉ còn số trang, `init` nêu trang cần xem lại. `check` đưa cảnh báo vào bản đối chiếu; `release` yêu cầu xác nhận trước khi xuất. [Phạm vi](docs/format.md#khi-phần-chữ-của-trang-pdf-chỉ-còn-số-trang).
- #5 (phần bản dịch): Chặn số và dấu (kể cả dấu sau số) bị chuyển khỏi thẻ `<sup>`/`<sub>`, kể cả khi chuỗi chữ số sau khi bỏ thẻ không đổi. Giữ phép kiểm tra đơn vị có số mũ như `cm²/s`. Không đổi định dạng v1. Xem [giới hạn kiểm tra](docs/format.md#chỉ-số-trên-và-dưới-trong-bản-dịch).
- #4: Kiểm tra bản dịch và học liệu dùng chung các cụm giới hạn đứng trước số. Ví dụ, `up to 30 cm` khớp `tối đa 30 cm`; `not greater than 30 cm` không còn được dịch thành `lớn hơn 30 cm` mà không báo lỗi. Phần trích có số phải giữ nguyên giới hạn. Không đổi định dạng v1. Xem [phạm vi kiểm tra](docs/format.md#giới-hạn-đứng-ngay-trước-số).
