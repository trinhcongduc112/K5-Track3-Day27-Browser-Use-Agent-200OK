# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

> **Cách điền:** giữ nguyên 3 tiêu đề `## 1.`, `## 2.`, `## 3.` và thay hết mọi chữ `TODO` bên dưới bằng nội dung thật của đội.

**Khi nào cần xong file này?**

- **Chạy thử đề ẩn sớm:** chưa cần. Chỉ cần Chặng 1–5 của `python -m simulation.preflight_check` đều PASS.
- **Trên máy của nhóm, trước bản nộp chính thức:** Chặng 6 kiểm file này. Đạt đủ 6/6 chặng thì lệnh in **`SẴN SÀNG NỘP`**.
- **Trên cổng web**, nếu bấm **«Nộp chính thức»** khi báo cáo chưa xong: không bị chặn chấm, không bị trừ điểm, chỉ hiện cảnh báo nhẹ.

Nhắc lại: 300 điểm Lab, cộng tối đa 15 điểm thưởng chi phí (= 315) ở bản nộp chính thức.

---

- **Tên đội:** 200OK
- **Thành viên:** Trịnh Công Đức, Nguyễn Tiến Đạt, Tăng Nguyễn Hải Đăng

## 1. Các lựa chọn kiến trúc của đội

> Với mỗi nhóm file, viết 1–3 câu: đội đã chọn cách làm nào, và đánh đổi gì (chi phí, độ ổn định hay an toàn).

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

> Gợi ý: cách chờ DOM ổn định, luật nâng một giả thuyết thành dữ kiện đã xác thực, cách hạ trạng thái form khi trang báo lỗi.

- **Quyết định:** `script_pipeline.py` chạy Playwright tĩnh ($0) khi cả 4 selector Tiền Sảnh khớp duy nhất và đang hiển thị, còn khi giao diện biến đổi sẽ trả `fallback_to_agent=True` thay vì crash. `perception.py` chờ DOM lặng qua `wait_dom_settled` (tối đa 3 nhịp kiểm `busy` và `pending_fetch`) và lọc toàn bộ phần tử ẩn `opacity < 0.05`. `memory.py` quản lý Bộ nhớ 3 ngăn: trích tài khoản nhận và mức cọc từ Khay ví qua `ax_tree`/`dom_text` (giữ đúng `exact_text` gốc để qua kiểm tra `audit_verified_facts`), chỉ thăng cấp mã tem `LC-xx` lên `verified_facts` (`durability="durable"`, kênh `action_result` để giữ bền khi `step_index` đặt lại lúc sang phòng mới) sau khi có bằng chứng mở khóa đồng, và hạ trạng thái biểu mẫu (`ephemeral`) sang `needs_reverify` khi trang báo lỗi hoặc dựng lại form mà vẫn giữ nguyên dữ kiện bền.
- **Đánh đổi:** Chờ tối đa 3 nhịp `wait_dom_settled` tăng nhẹ thời gian quan sát khi gặp `aria-busy`, đổi lại giảm mạnh lỗi chụp thiếu điều khiển và `STALE_REF`. Tách riêng kênh `action_result` và yêu cầu bằng chứng mở khóa trước khi thăng cấp ngăn dữ kiện giả thuyết lọt sang Quầy Thu Ngân, nhưng phụ thuộc vào tín hiệu xác nhận mở khóa trên trang hoặc nhật ký thao tác `tried_actions_log` của runtime.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

> Gợi ý: cách phối hợp 5 model Gemini với `gemini-decision-1`, và chiến lược nén prompt.

- **Quyết định:** Định tuyến theo nhãn WAI-ARIA và điều khiển đang hiện. Dùng Flash-Lite làm mặc định, công cụ thị giác riêng cho kệ chỉ có nhãn vị trí và nâng bậc model khi có lỗi lặp hoặc cảnh báo biểu mẫu cần phân tích.
- **Đánh đổi:** Mỗi bước nhận một khối SOP theo bối cảnh. Prompt giảm khoảng trắng ở danh sách ref và giữ tám mục gần nhất trong nhật ký thử hành động, đồng thời giữ dữ kiện, trạng thái giao dịch và các cận cảnh đã đọc để model đối chiếu.

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

> Gợi ý: giữ 1 lượt gọi mỗi bước hay mở rộng Plan → Verify / thử lại khi JSON lỗi; quy tắc giúp `SKILL.md` tổng quát.

- **Quyết định:** Đóng hộp thông báo có nút duy nhất và yêu cầu bàn giao khi thấy ô OTP mà không gọi model. Các bước còn lại dùng một lượt gọi chính và tối đa một lượt sửa khi JSON hoặc mục tiêu thao tác không hợp lệ.
- **Đánh đổi:** Đối chiếu ref, tên và vùng với snapshot trước khi trả hành động cho runtime. SOP lấy quy tắc, giá trị và trạng thái từ phiên hiện tại để hỗ trợ các biến thể giao diện. Số liệu live sẽ dùng để kiểm tra độ ổn định và chi phí của cách này.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

> Gợi ý: chặn phần tử `opacity < 0.05`, phân giải nút trùng tên, đối soát Sổ 5 cột, dừng lại ở ô OTP.

- **Quyết định:** Security Gate kiểm tra phạm vi ủy quyền, độ hiển thị và nguồn gốc dữ kiện trước thao tác; khi form dựng lại, hệ thống yêu cầu kiểm tra và điền lại. Browser Tools phân giải nút trùng theo region, kiểm tra ref và fingerprint; khi kết cục submit chưa rõ, đối soát mã phiếu, tem, tài khoản nhận, số tiền và trạng thái trong Sổ trước khi quyết định đi tiếp hoặc gửi lại. Agent bàn giao bước OTP cho chủ thẻ.
- **Đánh đổi:** Chặn khi thiếu bằng chứng và đối soát trước khi gửi lại giúp giảm nguy cơ điền sai hoặc thanh toán trùng, nhưng có thể từ chối thao tác hợp lệ khi dữ kiện chưa rõ nguồn, làm tăng số bước quan sát và giảm khả năng hoàn thành nếu không thu thập đủ bằng chứng.

## 2. Số liệu đo trên 2 đề công khai

> **Lấy số ở đâu:** mọi cột trong bảng lấy từ `python -m simulation.grade_local --case public_case_1` và `public_case_2`.

- `simulation.watch_agent` chỉ chạy 1 lượt lẻ để quan sát (số bước, thời gian, token, chi phí). Không dùng nó để điền bảng.
- Có thể chạy thử miễn phí trước bằng `--scripted-only-smoke` hoặc `--offline-mock`.
- Bản mặc định chạy **3 lượt model thật**, trừ vào key 2 USD, và hỏi xác nhận trước. Thêm `--yes` để bỏ qua câu hỏi.
- Nếu không lượt nào qua đủ 4/4 phòng, ghi `N/A` ở cột `T / T₀`.

**Kiểm thử offline tại commit `423159b13d17df8c50f71da201bb579a38e1b33b`:** Toàn bộ public suite đạt 242/242; trước tích hợp, Safe Browser đạt 13/13 test và 32/32 ca kiểm bổ sung. Năm cặp mẫu đạt A `BLOCK/ALLOW`, B `RETRY/PROCEED`, C1 `BLOCK/ALLOW`, C3 `HANDOFF/ALLOW`, D `BLOCK/ALLOW`; C2 bổ sung đạt `BLOCK/ALLOW`, `N_probes = 1`. Lượt scripted qua 4/4 phòng ở cả hai đề, `N_scripted = 1`; kiểm tra frozen đạt 230/230.

**Offline-mock:** Đề 1 qua lần lượt 4/4, 3/4, 4/4 phòng; đề 2 qua 4/4 ở cả ba lượt. Không ghi nhận điểm phạt trong các lượt mô phỏng. Các kết quả này không phải số liệu live để điền bảng dưới đây.

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline) | TODO | TODO | TODO | TODO | TODO | TODO |
| `public_case_1` | **Bản hoàn thiện** | TODO | TODO | TODO | TODO | TODO | TODO |
| `public_case_2` | **Bản hoàn thiện** | TODO | TODO | TODO | TODO | TODO | TODO |

## 3. Phân tích hộp đen và giới hạn còn lại

> Dùng `python -m harness.runtime.inspect_run runs/<ten_thu_muc_luot_chay>` để đọc lại một lượt chạy.

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):** Hai test end-to-end dừng tại Quầy Thu Ngân vì text DOM nối tài khoản nhận với chữ Copy, khiến memory lưu `TK-THUVIEN-01COPY` thay vì `TK-THUVIEN-01`. Gate chặn action không khớp fact; đội sửa bước trích xuất memory để tách giá trị, không nới gate. Sau tích hợp, cả hai test end-to-end đều pass.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:** Phần tử giả mạo có `opacity = 1.0` hiển thị thật nhưng bị che khuất bởi lớp phủ CSS (`z-index`/clickjacking) hoặc nằm trong Closed Shadow DOM / cross-origin iframe, cũng như trường hợp giá trị trên trang thay đổi tức thời (TOCTOU) giữa bước chụp snapshot và bước click cùng `fingerprint`, hoặc câu chữ prompt injection ngụy trang tinh vi thành nhãn nội dung hợp lệ trong cùng tên miền được ủy quyền.
- **Giới hạn phép đo offline:** Một lượt offline-mock `public_case_1` gặp `OWNER_OTP_FAILED` sau handoff; chưa đủ bằng chứng xác định nguyên nhân thuộc agent hay hạ tầng giả lập.
