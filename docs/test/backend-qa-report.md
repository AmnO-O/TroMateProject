# Báo cáo Kiểm thử Backend (PR #37 — `feat/backend-complete`)

**Ngày kiểm thử:** 2026-12-15  
**Nhánh:** `feat/backend-complete` (commit nền kiểm thử `412491a`)  
**Mục tiêu:** Hoàn tất lượt kiểm thử tổng cuối cho Backend TroMate (`UC01`–`UC15`), xác nhận `tests/db/test_bills_drafts_db.py` pass sau commit `6623325`, và nâng cấp Alembic schema lên `20261214core` trên `neondb`.

---

## 1. Tổng hợp kết quả chạy kiểm thử & Migration

| Hạng mục | Lệnh thực thi | Kết quả | Thời gian | Ghi chú |
|---|---|---|---|---|
| Lint (`ruff`) | `uv --directory src/backend run ruff check .` | **PASS** (0 lỗi) | 0.39s | Sạch toàn bộ `src/backend` |
| Unit & E2E (không DB) | `uv --directory src/backend run --extra all pytest tests --ignore=tests/db -v` | **304 passed, 2 skipped** | ~45s | 2 test skip có chủ đích (`test_gemini_vs_fallback_benchmark` khi chưa set `RUN_LIVE_GEMINI=1`, `review_window_max_minutes-43200`) |
| Live Gemini API | `RUN_LIVE_GEMINI=1` benchmark + `ImageOCRAdapter` trên 3 ảnh thật (`src/ocr-spike/data/real/images/`) | **PASS** | ~32s | Benchmark 4/4 câu qua `gemini` (tb 3.15s); `receipt_real_01.jpg`, `meter_real_01.jpg`, `bill_real_01.jpg` đều trả `OK` |
| PostgreSQL Integration (`tests/db`) | `uv --directory src/backend run --extra all pytest tests/db -v` | **63 passed** | 778.86s | Chạy trên nhánh DB test (`TEST_DATABASE_URL` Neon), gồm `test_bills_drafts_db.py` (3/3 pass) |
| Migration `neondb` | `uv --directory src/backend run alembic upgrade head` | **PASS** (`uc05soloshare -> 20261214core`) | 15s | Xác nhận lại qua `scripts/check_db.py`: `Alembic revision: 20261214core` |
| Live Webhook & Server (`uvicorn` + `cloudflared`) | `uvicorn app.main:app` + `cloudflared` tunnel + Telegram webhook | **PASS** | — | `/health` `200 OK`, `/miniapp` `200 OK`, `@test3011namkiet_bot` nhận `my_chat_member` & `new_chat_members` thật |

---

## 2. Phạm vi kịch bản UC01–UC15 đã được phủ qua kiểm thử tự động

### 2.1. Bot, Onboarding, Tạo chi tiêu & Duyệt khoản chi (`UC01`, `UC03a/b`, `UC05`, `UC06`, `BR01`–`BR04`, `BR12`)
- **Phân tích text & quy đổi tiền Việt (`test_expense_parser.py`, `test_ai_extraction.py`):**
  - Chuẩn hóa tiếng lóng (`k`, `tr`, `củ`, `lít`, `nghìn`), chia đều xử lý phần dư, từ chối gán người khác làm payer (`UC03b-AF06`), fallback rule-based khi Gemini timeout/lỗi/payload sai.
- **Lệnh `/new` & Draft (`test_uc01_new_command.py`, `test_uc01_v3_integration.py`, `test_bot_wiring_e2e.py`):**
  - Tạo draft/pending card, ép duyệt thủ công với nhóm `Rent`/`Utilities`/ảnh/công tơ (`BR02`), chốt `review_window` tại thời điểm chia sẻ (`BR03`), sửa/hủy draft (`UC01-AF03`, `UC01-AF04`), gửi ảnh hóa đơn (`UNREADABLE`, hết quota), onboard nhóm (`my_chat_member`, nút `room:join`, `chat_member` rời nhóm).
- **Duyệt & Sổ cái bất biến (`test_uc05_review_flow.py`, `tests/db/test_uc05_review.py`, `tests/db/test_expense_repository.py`, `tests/db/test_ledger_and_uow.py`, `tests/db/test_e2e_pa4.py`):**
  - Khóa lạc quan (`version`), chống ghi đè đồng thời (`test_concurrent_final_votes_post_once`), ghi nhận `ledger_entries` append-only trong cùng transaction commit, từ chối/bổ sung lý do (`DISPUTED`), sửa/hủy khoản chi, và xác nhận lại từ Mini App (`POST /api/miniapp/expense`).

### 2.2. OCR, Quét công tơ, Hóa đơn gộp & Lọc sổ cái (`UC03a`, `UC04`, `UC11`, `BR08`)
- **OCR & Storage (`test_image_ocr.py`, `test_image_store.py`):**
  - Downscale ảnh, phân tách hóa đơn chủ trọ gộp nhiều hạng mục, nhận diện công tơ điện/nước bằng `meter_model` (bỏ phần thập phân), phân loại `UNREADABLE` / `NOT_EXPENSE_DOC`, fallback `RapidOCR`/Node script khi Gemini lỗi, chặn path traversal ở `LocalImageStore`, ký SigV4 ở `R2ImageStore` (qua `MockTransport`).
- **Bills & Drafts (`test_bills_drafts.py`, `tests/db/test_bills_drafts_db.py`):**
  - Quota 10 lượt scan/tháng (chỉ trừ khi thành công) + rate-limit lỗi, vòng đời `DRAFT` trong DB, quét công tơ & kiểm tra trùng kỳ (`UC04-AF05`) mở cho mọi thành viên (`BR01`), tách hóa đơn gộp và commit nhiều khoản chi, lọc ledger theo kỳ/danh mục/trạng thái + giới hạn 30 ngày cho gói `FREE` (`UC11`).

### 2.3. Số dư, Tối ưu nợ & Thanh toán VietQR (`UC07`, `UC08`, `UC09`, `UC10`)
- **Debt Engine & Balance (`test_debt_engine.py`, `tests/db/test_balance_service.py`, `test_balance_text.py`):**
  - Tối ưu chuyển khoản tối đa `N - 1` bước, phản ánh số dư ngay khi khoản chi `CONFIRMED`, ẩn draft khỏi lịch sử phòng.
- **VietQR Adapter (`test_vietqr.py`):**
  - EMVCo / NAPAS 247 TLV + CRC16-CCITT, danh mục 44 ngân hàng VN (`VIETNAM_BANKS`), chuẩn hóa nội dung chuyển khoản không dấu, render SVG/PNG (`segno`).
- **Settlement API & DB (`test_settlement.py`, `tests/db/test_settlement_db.py`):**
  - CRUD tài khoản ngân hàng, tính plan gợi ý trừ tạm thanh toán `in-flight`, tạo thanh toán (`UC08-AF01` khi người nhận chưa có bank), upload biên lai tùy chọn, `mark_paid` -> `confirm_received` ghi sổ cái & xóa `debt_since`, luồng `UNDER_REVIEW` / `tx_ref` / `wrong-bank` / `cancel`.

### 2.4. Cài đặt phòng, Bình chọn cửa sổ duyệt & Rời phòng (`UC12`, `UC13`, `UC15`, `BR09`, `BR12`)
- **Rooms & Voting (`test_rooms_voting.py`, `tests/db/test_rooms_voting_db.py`, `tests/db/test_room_service.py`):**
  - CRUD danh mục tùy chỉnh (`MAX_ACTIVE_CUSTOM_CATEGORIES = 20`), mở vote `UC13` (`1–30 ngày`), đóng sớm khi 100% thành viên đã vote, tie-breaker median, đề xuất đổi cửa sổ duyệt `UC15` (>50% bình đẳng không phủ quyết, cooldown, hết hạn), chuyển quyền `Room Rep` (`BR09`), rời phòng khi còn nợ/chưa xác nhận (`LEFT_PENDING_SETTLEMENT` theo `BR12`) & dọn phiếu bầu.

### 2.5. Scheduler nền & Operator Console API (`UC06`, `UC10`, `UC14`)
- **Scheduler (`test_scheduler.py`, `tests/db/test_scheduler_db.py`, `test_duration_settings.py`):**
  - Khóa `FOR UPDATE SKIP LOCKED`, auto-confirm `UC06` (không có nhánh `DECLINE`), nhắc 24h trước deadline cho cửa sổ dài, nhắc nợ `UC10` mốc 24h/48h & hủy khi có payment, nhắc xác nhận thanh toán `UC08-AF04` 24h, nhắc vote/đóng vote `UC13`/`UC15`, kiểm tra cấu hình duration theo `APP_ENV`.
- **Operator (`test_operator.py`, `tests/db/test_operator_db.py`):**
  - Hash mật khẩu `scrypt`, TOTP RFC 6238 2FA, HMAC bearer token, `UsageRepository` zero-PII (KPI, heatmap, series, compare), export CSV, bật/tắt `FREE`/`PRO` theo room UUID, CLI `scripts/create_operator.py`.

---

## 3. Các hạng mục còn lại ngoài phạm vi đợt này

1. **Dịch vụ ngoài & thao tác thủ công còn lại:**
   - Chưa test toàn bộ lệnh bot nâng cao trên group thật (`/new` ảnh hóa đơn, `/debts`, `/window`, bình chọn chéo giữa nhiều nick thật).
   - Chưa test **Cloudflare R2 thật** (`.env` hiện dùng `IMAGE_STORAGE_BACKEND=local`, chưa cấu hình R2 keys).
   - Chưa chạy `scripts/create_operator.py` để tạo tài khoản operator thật trên `neondb`.
   - Chưa quét thử mã VietQR tạo ra bằng app ngân hàng Việt Nam thực tế.
2. **Frontend (chưa triển khai trong đợt kiểm thử backend này):**
   - Telegram Mini App (React + Vite + Tailwind theo `docs/analysis-and-design/TroMate_UI_Design_System.md`, thay `src/backend/app/web/miniapp.html`).
   - Operator Web Console tại `/operator` cho `UC14`.
