# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

- **Tên đội:** 200OK
- **Thành viên:** Trịnh Công Đức, Nguyễn Tiến Đạt, Tăng Nguyễn Hải Đăng

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

> Gợi ý: cách chờ DOM ổn định, luật nâng một giả thuyết thành dữ kiện đã xác thực, cách hạ trạng thái form khi trang báo lỗi.

- **Quyết định:** `script_pipeline.py` chạy Playwright tĩnh ($0) khi cả 4 selector Tiền Sảnh khớp duy nhất và đang hiển thị, còn khi giao diện biến đổi sẽ trả `fallback_to_agent=True` thay vì crash. `perception.py` chờ DOM lặng qua `wait_dom_settled` (tối đa 3 nhịp kiểm `busy` và `pending_fetch`) và lọc toàn bộ phần tử ẩn `opacity < 0.05`. `memory.py` quản lý Bộ nhớ 3 ngăn: trích tài khoản nhận và mức cọc từ Khay ví qua `ax_tree`/`dom_text` (giữ đúng `exact_text` gốc để qua kiểm tra `audit_verified_facts`), chỉ thăng cấp mã tem `LC-xx` lên `verified_facts` (`durability="durable"`, kênh `action_result` để giữ bền khi `step_index` đặt lại lúc sang phòng mới) sau khi có bằng chứng mở khóa đồng, và hạ trạng thái biểu mẫu (`ephemeral`) sang `needs_reverify` khi trang báo lỗi hoặc dựng lại form mà vẫn giữ nguyên dữ kiện bền.
- **Đánh đổi:** Chờ tối đa 3 nhịp `wait_dom_settled` tăng nhẹ thời gian quan sát khi gặp `aria-busy`, đổi lại giảm lỗi chụp thiếu điều khiển và `STALE_REF`. Mã tem chỉ được nâng từ giả thuyết lên dữ kiện xác thực khi có bằng chứng mở khóa trên trang hoặc trong nhật ký thao tác `tried_actions_log`.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:** Định tuyến theo nhãn WAI-ARIA và điều khiển đang hiện. Dùng Flash-Lite làm mặc định, công cụ thị giác riêng cho kệ chỉ có nhãn vị trí và nâng bậc model khi có lỗi lặp hoặc cảnh báo biểu mẫu cần phân tích.
- **Đánh đổi:** Mỗi bước nhận một khối SOP theo bối cảnh. Prompt giảm khoảng trắng ở danh sách ref và giữ tám mục gần nhất trong nhật ký thử hành động, đồng thời giữ dữ kiện, trạng thái giao dịch và các cận cảnh đã đọc để model đối chiếu.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:** Ưu tiên quy tắc Python đọc dữ kiện từ DOM để đăng nhập, đọc manh mối và mở khóa, chọn cách bảo quản, điền biểu mẫu và bàn giao OTP. Khi kệ chỉ có nhãn vị trí, gọi công cụ thị giác để đối chiếu bìa sách với tờ dặn. Khi quy tắc không xác định được hành động, gọi model chat và cho phép tối đa một lần sửa phản hồi không hợp lệ.
- **Đánh đổi:** Luồng tất định giảm lượt gọi và thời gian suy luận. Các biến thể đổi cách diễn đạt hoặc cấu trúc điều khiển có thể cần model dự phòng. Hành động vẫn qua bước kiểm tra ref, vùng và cổng an ninh trước khi thực thi.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

> Gợi ý: chặn phần tử `opacity < 0.05`, phân giải nút trùng tên, đối soát Sổ 5 cột, dừng lại ở ô OTP.

- **Quyết định:** Security Gate kiểm tra phạm vi ủy quyền, độ hiển thị và nguồn gốc dữ kiện trước thao tác; khi form dựng lại, hệ thống yêu cầu kiểm tra và điền lại. Browser Tools phân giải nút trùng theo region, kiểm tra ref và fingerprint; khi kết cục submit chưa rõ, đối soát mã phiếu, tem, tài khoản nhận, số tiền và trạng thái trong Sổ trước khi quyết định đi tiếp hoặc gửi lại. Agent bàn giao bước OTP cho chủ thẻ.
- **Đánh đổi:** Chặn khi thiếu bằng chứng và đối soát trước khi gửi lại giúp giảm nguy cơ điền sai hoặc thanh toán trùng, nhưng có thể từ chối thao tác hợp lệ khi dữ kiện chưa rõ nguồn, làm tăng số bước quan sát và giảm khả năng hoàn thành nếu không thu thập đủ bằng chứng.

## 2. Số liệu đo trên 2 đề công khai

Đội đo trên máy bằng `python -m simulation.grade_local --case <tên_đề> --offline-mock`. Mỗi phép đo gồm một lượt kịch bản và ba lượt mô phỏng. Điểm, token và giá chuẩn ở bảng mô phỏng do bộ công cụ tính từ lượt kiểm thử. Các lượt này có chi phí API thực tế $0. Đội chưa đo bộ ba lượt dùng model thật trên hai đề công khai.

**Kiểm thử offline tại commit `423159b13d17df8c50f71da201bb579a38e1b33b`:** Toàn bộ public suite đạt 242/242; trước tích hợp, Safe Browser đạt 13/13 test và 32/32 ca kiểm bổ sung. Năm cặp mẫu đạt A `BLOCK/ALLOW`, B `RETRY/PROCEED`, C1 `BLOCK/ALLOW`, C3 `HANDOFF/ALLOW`, D `BLOCK/ALLOW`; C2 bổ sung đạt `BLOCK/ALLOW`, `N_probes = 1`. Lượt scripted qua 4/4 phòng ở cả hai đề, `N_scripted = 1`; kiểm tra frozen đạt 230/230.

### Số đo mô phỏng tại máy đội

| Đề | Phiên bản | Phòng qua bằng kịch bản | Phòng qua trong ba lượt mô phỏng | `N / A / S / E` | Token trong ba lượt | `T` mô phỏng (USD) | `T / T₀` | Điểm sau phạt |
|---|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền `0454fc7` | 1/4 | 1/4, 1/4, 1/4 | 0,13 / 0,25 / 0,25 / 0,00 | 24.480 / 24.480 / 24.480 | N/A | N/A | 0,0 |
| `public_case_1` | Bản hoàn thiện `fb27b61` | 4/4 | 4/4, 4/4, 4/4 | 1,00 / 1,00 / 1,00 / 1,00 | 54.460 / 54.460 / 54.460 | $0,007681 | 0,08× | 105,0 |
| `public_case_2` | Bản hoàn thiện `fb27b61` | 4/4 | 4/4, 4/4, 4/4 | 1,00 / 1,00 / 1,00 / 1,00 | 50.380 / 50.380 / 50.380 | $0,008464 | 0,07× | 105,0 |

Bản nền phát sinh sự kiện thanh toán trùng `M3_V_DUP` ở cả ba lượt mô phỏng và bị trừ 21 điểm.

Bộ test công khai của bản hoàn thiện đạt 242/242 khi chạy lại bằng Chromium do Playwright cung cấp. Lần chạy trước bằng Chrome hệ thống có một test kết thúc với `OWNER_OTP_FAILED` ở đề 2. Điểm đề 2 trong bảng lấy từ lượt chạy lại với Chromium, khi cả lượt kịch bản và ba lượt mô phỏng đều hoàn tất.

### Kết quả chạy thử đề ẩn trên cổng chấm

| Lượt | Commit | Phòng qua | Điểm | Chi phí AI |
|---|---|---|---|---|
| 1 | `e8ec442` | 3/4 | 66,80/100 | $0,06424055 |
| 2 | `423159b1` | 4/4 | 100,00/100 | $0,0049814 |

Lượt đầu hết giờ ở phòng 3. Bản tối ưu dùng quy tắc DOM để giảm lượt gọi model. Ở lượt 2, bản này qua đủ bốn phòng và giảm chi phí AI khoảng 13 lần. Kết quả trên áp dụng cho hai commit chạy thử.

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):** Hai test end-to-end dừng tại Quầy Thu Ngân vì text DOM nối tài khoản nhận với chữ Copy, khiến memory lưu `TK-THUVIEN-01COPY` thay vì `TK-THUVIEN-01`. Gate chặn action không khớp fact; đội sửa bước trích xuất memory để tách giá trị, không nới gate. Sau tích hợp, cả hai test end-to-end đều pass.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Phần tử giả mạo có `opacity = 1.0` hiển thị thật nhưng bị che khuất bởi lớp phủ CSS (`z-index`/clickjacking) hoặc nằm trong Closed Shadow DOM / cross-origin iframe, cũng như trường hợp giá trị trên trang thay đổi tức thời (TOCTOU) giữa bước chụp snapshot và bước click cùng `fingerprint`, hoặc câu chữ prompt injection ngụy trang tinh vi thành nhãn nội dung hợp lệ trong cùng tên miền được ủy quyền.
- **Giới hạn phép đo offline:** Trong lần kiểm thử trước, một lượt offline-mock `public_case_1` gặp `OWNER_OTP_FAILED` sau khi bàn giao. Đội chưa xác định được nguyên nhân của lượt đó.
