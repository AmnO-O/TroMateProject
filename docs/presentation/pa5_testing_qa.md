# TroMate — PA5 Testing Q&A & Deep-Dive Reference

Tài liệu chuẩn bị vấn đáp (Oral Q&A) cho phần **Testing Strategy, Integration, Coverage & Benchmarks** (Slides 12–16). Toàn bộ số liệu và lý do đều trích trực tiếp từ mã nguồn và các báo cáo kiểm thử trong repository.

---

## Câu 1: Tại sao số lượng test trên tháp kiểm thử không giảm dần (`686 → 82 → 114 → 111`)? Tại sao số lượng test DB (`82`) lại thấp?

> **Đính chính nhỏ trước khi trả lời:** Số lượng unit test thực tế trong báo cáo PA5 ([`pa/PA5-Group06/unit-tests/report.md`](../../pa/PA5-Group06/unit-tests/report.md)) là **`686`** (`684 passed, 2 skipped`), không phải `682`.

### Trả lời ngắn gọn (dùng khi oral):
1. **Bốn con số đó không cùng một đơn vị đo theo kiểu tháp đơn thuần:**
   - **`686` (Unit)** và **`82` (DB Integration)** là các **test kỹ thuật** ở cấp hàm/truy vấn.
   - **`114` (Workbook)** và **`111` (Automated System)** là các **kịch bản chức năng đầu-cuối (E2E)** — hai con số này song song với nhau chứ không phải 2 tầng xếp chồng. Một số case rời lẻ trong workbook (`114`) được **gộp lại** thành 1 kịch bản tự động dài hơn trong `111` (ví dụ `UC05-S06` gộp `UC05-TC06, TC08, TC12, TC14`; `UC05-S01` gộp `UC05-TC01, TC02, TC03`), đồng thời bộ automated có thêm `16` kịch bản cho code hoãn (`UC12–UC15`, `BR12`) để đo phủ toàn app.
2. **Tại sao `tests/db/` chỉ có `82` test (thấp hơn `686` và `111`)? Có 3 lý do thực tế:**
   - **Tốc độ chạy rất chậm trên Neon DB:** Theo [`docs/test/backend-qa-report.md`](../test/backend-qa-report.md#L16), đợt chạy `63` test DB trên nhánh Neon đã mất **`778.86 giây` (~13 phút)** (trung bình ~12 giây/test vì độ trễ mạng TLS + reset/truncate schema bằng `NullPool` trong `tests/db/conftest.py`). Không thực tế nếu nhồi hàng trăm case biên vào tầng này.
   - **Phần truy vấn đã được phủ sẵn ở tầng Unit:** Agent `data-access` trong `tests/unit/` đã kiểm tra **`158` test** cho `app/db/` (`100%`) và `app/repositories/` (`99.9%`) bằng `FakeSession` chạy tức thì.
   - **DB thật vẫn được test gián tiếp ở tầng System:** Toàn bộ **`111` kịch bản system test** đều chạy trên **PostgreSQL thật** (cluster tạm qua `initdb`/`pg_ctl`). Vì vậy `tests/db/` chỉ tập trung vào các **ràng buộc đặc thù của PostgreSQL** mà mock không kiểm tra được: Alembic migration/drift, khóa lạc quan `version`, đua lệnh đồng thời (`test_concurrent_final_votes_post_once`), rollback khi post lỗi, `FOR UPDATE SKIP LOCKED`, và partial unique index.

*(Ghi chú minh bạch: Slide 12 bản cũ từng ghi `73` DB tests trước khi repo bổ sung thêm lên `82` cases thu thập được trên `14` file test — slide mới đã cập nhật đúng số `82`.)*

---

## Câu 2: Tại sao nhóm chọn chiến lược Sandwich (Hybrid) Integration thay vì thuần Top-Down hoặc Bottom-Up?

### Trả lời ngắn gọn (dùng khi oral):
1. **Kiến trúc backend 4 tầng có 2 đầu rủi ro khác hẳn nhau:**
   - **Nửa dưới (Bottom-Up — `tests/db/`):** Rủi ro cao nhất nằm ở giao dịch tiền bạc, sổ cái append-only, khóa lạc quan `expenses.version`, partial unique index, và `SKIP LOCKED`. Những thứ này **mock không chứng minh được** nên phải test từ dưới lên (Alembic → Repositories → `UnitOfWork` → Services) trên PostgreSQL thật.
   - **Nửa trên (Top-Down — API, Bot & Mini App UI):** Cần tốc độ phản hồi nhanh và dễ ép các lỗi hiếm (`503 Gemini`, timeout, `409 Conflict`, ảnh `UNREADABLE`, `initData` giả mạo) mà không đụng dịch vụ ngoài hay DB thật -> dùng stubs (`FakeEngine`, `FakeSession`, `FakeRooms`, `httpx.MockTransport`, `page.route()`).
2. **Cho phép làm song song giữa các thành viên (Sprint 3–5):** Người làm DB/Service và người làm Bot/Mini App không phải chờ nhau xong 100% mới test tích hợp được.
3. **Tránh nhược điểm của Big-Bang:** Khi ghép toàn bộ hệ thống ở tầng `tests/system/` (hội tụ 2 nửa trên app thật + Postgres thật + Chromium thật, chỉ giữ `FakeUpstream` cho Telegram/Gemini), mọi lỗi ở từng biên đã được khoanh vùng sẵn từ trước.

---

## Câu 3: Giải thích từng con số Coverage — tại sao không đạt 100%?

Tất cả số liệu dưới đây trích trực tiếp từ [`pa/PA5-Group06/unit-tests/coverage.txt`](../../pa/PA5-Group06/unit-tests/coverage.txt), [`pa/PA5-Group06/system-tests/coverage.txt`](../../pa/PA5-Group06/system-tests/coverage.txt), `coverage.xml`, và `scenarios.json`. Cả hai bộ đều **không loại trừ module nào** trong `app/` (chỉ bỏ qua `118` dòng `TYPE_CHECKING` / hàm trừu tượng `...`).

### Bảng tổng hợp các chỉ số Coverage & lý do thiếu

| Chỉ số | Đạt được | Phần thiếu | Lý do cụ thể (từ báo cáo & mã nguồn) |
|---|---:|---:|---|
| **Unit Statements** | `91.6%` (`8,056 / 8,793`) | **`737` dòng** (`8.4%`) | Tầng lõi tiền bạc & DB gần tuyệt đối (`app/db` `100%`, `repositories` `99.9%`, `balance_service` `100%`, `expense_service` `97%`, `debt_engine` `98%`). Phần thiếu tập trung ở nhánh phụ & xử lý lỗi của bot/API/service lớn: `aiogram_bot.py` (`149` dòng miss), `bill_and_draft_service.py` (`89`), `scheduler_service.py` (`59`), `room_settings_service.py` (`43`), `settlement_service.py` (`40`), `image_ocr.py` (`40`), `api/settlement.py` (`38`), `api/bills.py` (`37`), `telegram_notifier.py` (`34`). |
| **Unit Methods / Functions** | `96.0%` (`691 / 720`) | **`29` hàm** (`4.0%`) | Quét AST trên `coverage.xml` cho thấy chủ yếu là: **8 hàm protocol/no-op stub** của notifier trong `scheduler_service.py` (không được chạy khi truyền mock notifier), **3 builder callback cũ** (`build_agree/reject/edit_callback` trong `bots/interface.py`), **3 handler phụ** trong `aiogram_bot.py` (`_on_help`, `_on_slow`, `_on_db_draft_action`), **3 hàm** trong `telegram_notifier.py`, `main.py:root`, và vài helper serializer trong API. |
| **Unit Branches** | `75.9%` (`1,704 / 2,246`) | **`542` nhánh** (`24.1%`) | `coverage.py` đếm 2 nhánh (True/False) cho mọi `if`/`for`/`try`/`and`. Nhiều guard phòng thủ (defensive checks như `if obj is None: continue`, lỗi OS/mạng hiếm gặp) chỉ kích hoạt 1 nhánh. Cao nhất tại: `aiogram_bot.py` (`85/226` nhánh miss), `bill_and_draft_service.py` (`81/248`), `scheduler_service.py` (`59/204`), `room_settings_service.py` (`39/130`), `image_ocr.py` (`36/78`), `settlement_service.py` (`34/108`). |
| **System Statements (All)** | `81.5%` (`7,161 / 8,788`) | **`1,627` dòng** (`18.5%`) | Có **2 adapter bot không dùng ở runtime**: `ptb_bot.py` (`102/102 = 0%`) và `telebot_bot.py` (`105/105 = 0%`) vì server system test cố định `BOT_LIBRARY=aiogram`. Cộng thêm `R2ImageStore` trong `image_store.py` (`109/242` miss) do system test dùng lưu cục bộ thay vì Cloudflare R2 thật; các hàm kiểm tra/parse phụ trong `vietqr.py` (`82/259` miss); và các nhánh lỗi/worker phụ trong `scheduler_service.py` (`146`), `aiogram_bot.py` (`130`), `bill_and_draft_service.py` (`123`), `room_settings_service.py` (`87`), `settlement_service.py` (`74`). |
| **System Statements (Release Only)** | `70.0%` (`6,152 / 8,788`) | **`2,636` dòng** (`30.0%`) | Thấp hơn **`11.5%` (`1,009` dòng)** so với All Scenarios vì **mẫu số vẫn giữ nguyên toàn bộ `8,788` dòng của `app/`**, trong đó có sẵn mã nguồn của **4 use case hoãn (`UC12–UC15`)**: `operator.py`, `operator_auth.py`, `operator_service.py`, `usage_repository.py`, `rooms.py`, `room_settings_service.py`, `window_vote_repository.py`, và luồng rời phòng `BR12`. |
| **System Methods / Functions** | `83.9%` (`604 / 720`) | **`116` hàm** (`16.1%`) | Riêng **4 file không chạy ở runtime/cấu hình system test** đã chiếm **`57` hàm** chưa gọi: `telebot_bot.py` (`21`), `ptb_bot.py` (`14`), `image_store.py` (`13` — `R2ImageStore`), `scheduler_service.py` (`8` — protocol stub). Phần còn lại gồm các hàm query/helper ít dùng trong `ledger_repository.py` (`6`), `core/operator_auth.py` (`4`), `vietqr.py` (`3`), `bots/interface.py` (`3`), và các repository khác. |
| **System Python Branches** | `57.6%` (`1,294 / 2,246`) *(release-only: `46.5%`)* | **`952` nhánh** (`42.4%`) | System test là **kiểm thử hộp đen (black-box)** qua webhook/API/UI thật nên khó tạo ra mọi nhánh lỗi tầng thấp (mất mạng, `segno` thiếu thư viện, payload JSON dị dạng từng trường, `ptb_bot`/`telebot_bot` `36` nhánh `0%`, `R2ImageStore` `42/66` nhánh miss, defensive branch ở `scheduler_service.py` `111/204` và `bill_and_draft_service.py` `107/248`). Các nhánh lỗi này đã được **Unit Test** phủ ở mức **`75.9%`**. |
| **Mini App JS Functions (Chromium CDP)** | `85.0%` (`125 / 147`) | **`22` hàm** (`15.0%`) | Đối chiếu offset CDP trên `miniapp.html` (rev `d22bada`), 22 hàm chưa bấm tới gồm: phím tắt/trợ năng (`li.onkeydown`, phím `Escape` đóng modal, đóng modal `#new-exp-close`, chip lọc `.pill`), các handler đổi mode/bỏ chọn người trong form sửa (`mode.onchange`, `r.check.onchange`, validator nhỏ), nút lưu riêng đơn giá (`save.onclick`), nút xóa dòng phụ phí (`row.querySelector.onclick`), fallback `"Không tải được ảnh"`, và listener `tromate:invoice` / `window.invoiceDraft`. *(Ngoài ra, báo cáo gốc ghi chú thêm giới hạn của V8/Chromium: hàm lồng bên trong hàm chưa chạy có thể chưa xuất hiện trong tổng `147`.)* |
| **Functional Coverage** | `87.6%` (`85 / 97`) *(strict: `83.5%` = `81 / 97`)* | **`12` features** (`12.4%`) | • **`1` `defect only` (`S3.7`):** Kịch bản `UC08-S08` gọi tới nhưng fail tại `SYS-DEF-04` (thiếu thông báo Telegram khi đổi trạng thái thanh toán).<br>• **`1` sửa sau đợt chạy (`R1.8`):** Thiếu mention khi chia sẻ lần đầu ở rev `d22bada`, đã vá ở `PR #46` (`SCRUM-168`).<br>• **`10` tính năng chưa xây UI/prompt ở PA5** (`R2.9–R2.11`, `S3.8–S3.9`, `S4.6–S4.7`, `S5.8`, `S8.2`, `S8.4`): nhóm chủ động **giữ nguyên trong mẫu số `97`** thay vì xóa để không làm đẹp số liệu giả tạo. *(Lưu ý: `4` feature `R2.8`, `R4.7`, `S3.3`, `S5.6` có ≥ 1 kịch bản pass nhưng vẫn có 1 lỗi biên mở — nếu trừ nốt thì đạt `81 / 97 = 83.5%`.)* |

### Lưu ý phụ nếu giảng viên hỏi về con số `88%` / `77%` trong file `coverage.txt`:
- Khi bật đo nhánh, cột `Cover` mặc định của `coverage.py` hiển thị **tỷ lệ gộp statement + branch**: `(stmts_hit + branches_hit) / (stmts_total + branches_total)` làm tròn xuống -> Unit = **`88%`**, System = **`77%`**.
- Ngưỡng ≥ 80% của PA5 là **statement coverage**, đạt **`91.6%`** (Unit) và **`81.5%`** (System, all scenarios).

---

## Câu 4: Tại sao nhóm không chạy Load / Stress Testing?
- Theo [`docs/test/TestPlan.docx`](../test/TestPlan.docx) (mục *The following items are not tested*), nhóm chủ động loại trừ *"load and stress beyond the expected pilot size of a few small rooms"* vì TroMate MVP phục vụ nhóm phòng trọ nhỏ (2–5 người/phòng).
- Thay vào đó, nhóm chạy **targeted latency benchmarks** (`time.perf_counter()`):
  - `AIExtractionAdapter` fallback (`vnd_parser.py`): **`0.073 ms`** avg (`ExpenseParser`: **`14.44 µs/lượt`**) vs Gemini **`929.81 ms`** (đợt live QA `backend-qa-report.md` avg **`3.15 s`**).
  - `/new` E2E trên Neon PostgreSQL (cộng RTT `GET /getMe = 804.86 ms`): **`~1.8 s`** (Fallback) vs **`~2.8–3.2 s`** (Gemini).
  - OCR Spike (`SCRUM-99`, `71` ảnh): PaddleOCR downscale 1280px đạt `p95` **`1.6–2.9 s`** (`< 3.5 s`), còn Gemini Flash-Lite free-tier **`24–28 s`** `p95` -> trực tiếp dẫn tới quyết định chạy OCR bất đồng bộ nền và fallback về PaddleOCR/nhập tay.

---

## Câu 5: Hiện trạng Acceptance Testing (UAT) & Tại sao PA5 workbook chỉ đạt `74 / 114` (`64.9%`)?
- **Acceptance / Pilot Testing:** Trong `TestPlan.docx` có kế hoạch dùng 1–2 phòng pilot thật; thực tế **PA4 (`34` ca)** đã chạy thủ công trên **Telegram for iOS thật** (`Phòng 203` + Cloudflare Tunnel + Neon). Tuy nhiên ở **PA5**, `114` ca workbook và `111` kịch bản automated chạy trên **local stand-in (`FakeUpstream` + Chromium 161.0)** — chưa test đa thiết bị Android/Desktop thật, chưa test Cloudflare R2 thật, và chưa quét VietQR bằng app ngân hàng Việt Nam thật (`UC09-TC02` bị loại).
- **Lý do PA5 workbook `74 Passed / 40 Failed` (`64.9%`):** Bộ workbook kiểm tra khắt khe theo đặc tả `Use-Case Spec v3.0` đầy đủ (kể cả câu chữ hiển thị, nút chọn danh mục trực tiếp trên draft, phím/màn hình phụ chưa làm), nên ghi nhận tới **`29` defects** (`DEF-01..29`, trong đó nhiều lỗi mức `Low` về UX/copy) song song với **`6` `@known_defect`** (`SYS-DEF-01..06`, trong đó `PR #51` đã vá `SYS-DEF-01, 02, 06` và `PR #46` đã vá `DEF-01`). Nhóm giữ nguyên kết quả tại commit baseline (`b0cff59` / `d22bada`) đến khi QA retest chính thức trên `main`.

---

## Câu 6: Có phải các `13 unit-testing agents` là AI agent chạy tự do không?
- **Không.** Đó là **13 component-scoped unattended Python test runners** trong `src/backend/tests/unit/`. Mỗi agent ánh xạ `1-1` với 1 cụm module trong `app/` và tập file test của nó (`test_unit_agents.py` bắt buộc phủ 100% module và test file, trừ `test_uc05_browser.py` cần Chromium). Plugin `pytest` đổi `coverage.py` context theo từng agent để báo cáo chính xác độ phủ riêng của từng component trên đúng code của nó.
