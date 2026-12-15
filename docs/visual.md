# Phiếu kiểm hình, bảng và hai bố cục (#20)

`check` kiểm văn bản. `release` v1 giữ nguyên cách xuất HTML; **không** xác nhận PDF, chữ trong hình hay duyệt chuyên môn. Dùng riêng `visual` cho hai bản PDF được dàn từ cùng bản dịch. Chưa có đủ tệp thì ghi “chờ kiểm hình”, không tự tạo bằng chứng để vượt cổng.

## Cách chạy ngoài Git

Đầu vào là dự án đã chuẩn hóa và **hai PDF tiếng Việt** cùng báo cáo kết xuất (giao diện với #21). `--original` là bản bám trang gốc, **không phải sách tiếng Anh**. Lưu tất cả tại thư mục riêng, ổn định; mỗi lần chọn một thư mục đích mới. Bản kiểm có nguyên văn nên cũng phải giữ riêng.

```sh
python -m booktranslate visual project.json --reflow reflow.pdf --original original.pdf --audit layout-audit.json --out review-01
```

Mở `review-01/visual-review.json` và hai PDF cạnh bản nguồn. Người kiểm độc lập lưu bản điền riêng thành `signed.json`; không sửa `inventory`, dấu vân tay hay danh sách `flagged`. Lấy SHA-256 trực tiếp từ người kiểm qua kênh tin cậy (Windows: `Get-FileHash signed.json`, dùng chữ thường). Không lấy một mã bất kỳ trong thư mục cần kiểm.

- **Mỗi trang nguồn**: mở cả hai bản kết xuất theo `output_pages`, đếm độc lập số chú thích hình (`captions`), nhãn (`labels`) và ô (`cells`, gồm hàng tiêu đề). Ghi cả số 0 trong `pages`, đặt `inspected: true` chỉ sau khi đối chiếu đường nét, vùng che, xuống dòng, chữ nhỏ, liên kết và phần tiếp trang. Không đếm bằng từ khóa “Fig.”. Nếu thiếu cả trang trong danh mục, sửa nguồn và kết xuất lại.
- **Mỗi ảnh**: trong `checks`, ghi `observed_labels` theo bản nguồn. Kiểm **toàn bộ** caption dịch, đặt `reflow` và `original` là `true` khi cả hai đều đạt. Nếu có đoạn giải thích riêng trong sách cùng trang, `explanation_segment` là ID đoạn `paragraph` đó; nếu không, giữ `null`. Không suy diễn hoặc dùng caption thay cho lời giải thích.
- **Chữ tách được**: `policy: "tier1"`, `reason: ""`, `intact_300dpi: false`. Mỗi nhãn có `role` là `axis`, `legend`, `tick`, `unit` hoặc `label`. Hai trường `reflow` và `original` của nhãn phải là `"on_plate"`. Bản dịch đặt dưới hình không đủ.
- **Ngoại lệ giữ ảnh**: chỉ `inseparable_photo`, `chemical_structure` hoặc `overlapping_graph`. Nêu lý do cụ thể trong `reason`, kiểm ảnh gốc không biến dạng, không mất vùng và đạt 300 dpi rồi xác nhận `intact_300dpi: true`. Nếu có nhãn, phải đối chiếu từng nhãn bằng `"side_key"` ở cả hai bản. Báo riêng, không tính là thay chữ trực tiếp.
- **Bảng**: xác định `role: "header"` hoặc `"cell"`, so từng ô theo hàng và cột, xác nhận từng bố cục bằng `true`. Lưới thưa hoặc ô gộp chưa chuẩn hóa bị chặn; không bịa ô để lấp.
- Ghi `prepared_by` và `reviewer` khác nhau. Xem từng cảnh báo của `qa.json` và từng vùng `flagged`, ghi ID đúng thứ tự lần lượt vào `acknowledge` và `checked_flags`. Ghi mọi lỗi còn mở vào `unresolved`. Có lỗi thì không chốt.

```sh
python -m booktranslate visual project.json --reflow reflow.pdf --original original.pdf --audit layout-audit.json --review signed.json --expected SHA_DA_LUU --out evidence-01
```

`needs_visual_review` nghĩa là chỉ mới có phiếu. `visual_evidence_recorded` nghĩa là dữ liệu đối chiếu khớp, lưu ở `visual-evidence.json`; không thay cho xét duyệt chuyên môn. Mã thoát 2 chặn việc ghi chứng cứ. PDF/ảnh/bản dịch/luật/phiếu thay đổi phải tạo lại và đối chiếu lại.

## Giao diện cho bộ nhập và kết xuất

Dùng mỗi ID riêng, một cặp `chapter/page/asset` cho một caption cùng các nhãn của hình. Ví dụ chuẩn hóa thủ công một nhãn trục trong mô hình giấy (một phần của `segments` trong `source.json`):

```json
[
  {"id":"fig","page":4,"kind":"caption","text":"The blue tile","asset":"assets/fig.png"},
  {"id":"x","page":4,"kind":"label","text":"Length (cm)","asset":"assets/fig.png","bbox":[0,8,42,18]}
]
```

Giữ nguyên ảnh, ID, trang và hộp gốc. Dùng `prepare` sau khi chuẩn hóa, rồi điền `vi` tương ứng “Ô màu xanh” và “Chiều dài (cm)”. Không xóa trường đồ họa khỏi lô GMHS để qua `init` cũ. Lô có nhãn cần bộ nhập chuyên biệt (#22) giữ metadata hoặc đối chiếu thủ công đầy đủ; bản nguồn `gmhs-visual` có tệp `gmhs-visual.json` được ghim theo SHA và không được hạ Tier 1. Xem mẫu chạy độc lập `python -B -S -m unittest tests.test_visual -v`: dựng lô giấy/ô bảng/ảnh, thêm hai nhãn, tạo phiếu, chặn bỏ sót, đổi đơn vị và khai sai trạng thái. Tệp giả lập chỉ thử liên kết byte, không thử render.

`layout-audit.json` do bộ dàn trang tạo, **không** phải phiếu tự điền. Schema 1: `fingerprint` trùng `assess`, `reflow_sha256` và `original_sha256` của hai tệp khác nhau. `source_pages` là danh sách {chapter, page} đúng thứ tự nguồn; `segments` ánh xạ **mọi** ID đến {original: [trang], reflow: [trang]} đánh số từ 1. Bản bám gốc phải dùng đúng vị trí trang trong `source_pages`. Danh sách trang của một đoạn phải tăng nghiêm ngặt, không lặp; toàn bộ bản dàn lại không được nhảy số. Nhãn Tier 1 phải ở cùng trang với hình trong cả hai bản. `figures` ánh xạ mỗi ID caption đến {policy, asset_sha256, labels: {ID nhãn: chế độ}}. `flagged` là danh sách ID cần xem kỹ. Có thể kèm `layout_sha256`, `fonts`, `review_required`, `reflow_page_count`. Nếu có số trang dàn lại, phải khớp số trang đại diện trong danh mục kết xuất.

**Giới hạn:** lệnh này không vẽ, OCR, đo DPI, kiểm từng pixel, xác thực danh tính hay chứng minh bản PDF lành lặn. Chỉ nhận biết vỏ PDF và băm byte; kiểm trang theo danh mục bộ kết xuất, không đọc cây trang PDF. Đơn vị độc lập như °C/°F, mL/kg và cm² được so cả ở nhãn và ô bảng; chưa bao phủ mọi ký hiệu đặc thù. Từ tiếng Anh còn nguyên có thể bị chặn cả với tên riêng; từ viết tắt hoặc bản dịch sai nghĩa có thể lọt. Không bỏ sót hình ngay ở khâu nhập là trách nhiệm của khâu kiểm nguồn; việc người kiểm điền trung thực không thể thay bằng mã băm.
