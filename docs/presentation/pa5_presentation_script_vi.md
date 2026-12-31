# TroMate — Bản Tiếng Việt Script Thuyết Trình PA5 (Nhóm 06)

**Tổng thời lượng:** `15:00` (`3:00` mỗi thành viên × `5` người nói) + `10:00` vấn đáp cá nhân (Oral Q&A)  
**Số lượng slide:** `18` slide (đồng bộ `1:1` theo từng số thứ tự và tiêu đề với `pa5_presentation_script.md` và `pa5_content_audit.md`)  
**Phân công trình bày:**
1. **Huỳnh Chí Tôn** (`24125020` · Product Owner & Business Analyst) — **Slide 1–4** (`0:00 – 3:00`)
2. **Phạm Hữu Nam** (`24125015` · UI/UX & Mini App Developer) — **Slide 5–8** (`3:00 – 6:00`)
3. **Nguyễn Gia Hào** (`24125008` · Technical Lead & Backend Architect) — **Slide 9–11** (`6:00 – 9:00`)
4. **Cao Quảng Hưng** (`24125010` · Quality Assurance & Test Lead) — **Slide 12–15** (`9:00 – 12:00`)
5. **Trịnh Võ Nam Kiệt** (`24125013` · Scrum Master & Settlement Engineer) — **Slide 16–18** (`12:00 – 15:00`)

*(Lưu ý chuyển người: Các đoạn chuyển phần dùng câu dẫn mạch nội dung tự nhiên, tuyệt đối không dùng kiểu giới thiệu cứng nhắc "Tiếp theo bạn X sẽ trình bày..." hay "Cảm ơn bạn Y".)*

---

## Phần 1: Bài toán thực tế, Định vị sản phẩm & Quản lý dự án Scrum (`0:00 – 3:00`)
**Người trình bày:** Huỳnh Chí Tôn (`24125020` · Product Owner & Business Analyst)

### Slide 01 — TroMate: Kế toán trưởng phòng trọ ngay trong Telegram (`0:00 – 0:30` · `0:30`)
> Chào thầy cô, anh chị trợ giảng và các bạn. Hãy hình dung một phòng trọ sinh viên ở Thủ Đức: hôm nay một bạn ứng trước 150.000đ đi chợ, hôm sau bạn khác đóng tiền Wi-Fi, rồi cuối tháng tờ giấy tiền nhà và điện nước viết tay của chủ trọ được gửi vào nhóm. Chỉ sau hai tuần, các khoản chi lẻ bị quên sạch, nợ chéo chồng chéo, và không ai muốn mang tiếng "khó tính" đi nhắc bạn cùng phòng trả 37.000đ.  
> Tụi mình là **Nhóm 06**, và tụi mình xây dựng **TroMate** — "kế toán trưởng" tự động cho phòng trọ chạy ngay bên trong Telegram.

### Slide 02 — Sống chung dễ rối vì các khoản chi vặt và bài toán chia tiền nhà cuối tháng (`0:30 – 1:25` · `0:55`)
> Theo chuẩn Problem Statement trong tài liệu Vision: bài toán theo dõi và quyết toán chi tiêu sinh hoạt chung ảnh hưởng trực tiếp đến người thuê trọ và sinh viên ký túc xá — đặc biệt là người đại diện đứng ra ứng tiền hóa đơn hằng tháng — dẫn đến quên các khoản chi nhỏ, dễ tính sai tiền điện nước và phụ phí, phát sinh nợ vòng tròn rắc rối và tâm lý ngại đòi tiền.  
> Ở giai đoạn khảo sát đầu dự án với **chín bạn sinh viên và người đang ở trọ** — gồm năm bạn thuê trọ cùng bạn bè, ba bạn ở ký túc xá và một bạn ở cùng gia đình — có tới bốn trên chín bạn chỉ ghi nhớ bằng trí nhớ. Người dùng chấm nhu cầu **tối giản nợ vòng tròn ở mức 4.22 trên 5** và **ghi chi tiêu bằng ngôn ngữ chat tự nhiên ở mức 4.11 trên 5**. Tuy nhiên, **67 phần trăm** cho biết rào cản lớn nhất là sợ lộ dữ liệu cá nhân, đồng thời ngại cài thêm một ứng dụng tài chính riêng chỉ để chia tiền vặt.

### Slide 03 — Không cần cài đặt, vận hành trong Telegram và tối ưu cho nhà trọ Việt Nam (`1:25 – 2:10` · `0:45`)
> Từ thực tế đó, định vị sản phẩm của TroMate được xác lập rõ ràng: dành cho các phòng từ hai đến năm sinh viên hoặc người đi làm trẻ tại Việt Nam, TroMate là Bot Telegram kết hợp Mini App nhúng sẵn giúp ghi nhận chi tiêu từ tin nhắn chat, đọc hóa đơn bằng OCR, tối giản số lần chuyển khoản và tạo mã VietQR chuẩn NAPAS.  
> Khác với bảng tính Excel hay các ứng dụng rời như Splitwise đòi hỏi cài đặt riêng và nhập liệu thủ công, TroMate nằm ngay trong nhóm chat cả phòng đang dùng hằng ngày, hạch toán chính xác từng đồng nguyên VNĐ và cô lập dữ liệu từng phòng bằng chữ ký mật mã. Mọi **Thành viên phòng** đều có thể ghi chi tiêu, duyệt khoản chia, thanh toán và **trực tiếp xác nhận khi nhận được tiền chuyển khoản (`BR07`)**, trong khi **Đại diện phòng (Room Rep)** đảm nhận thêm việc lập hóa đơn điện nước và tiền nhà chung (`UC04`).

### Slide 04 — Năm Sprint hai tuần với minh chứng thực tế từ Jira và quy trình Review PR (`2:10 – 3:00` · `0:50`)
> Để đảm bảo tiến độ trong mười hai tuần, nhóm vận hành theo năm Sprint Scrum kéo dài hai tuần trên Jira, Slack và chuỗi Báo cáo tuần từ Tuần 1 đến Tuần 12. Mỗi Sprint có một cột mốc rõ ràng: Sprint 1 hoàn thiện Vision và khảo sát người dùng; Sprint 2 chốt Đặc tả Use-Case cùng Hệ thống thiết kế Figma; Sprint 3 dựng lõi FastAPI và Neon PostgreSQL; Sprint 4 phát hành cột mốc bot chạy thật đầu tiên; và Sprint 5 hoàn thành trọn vẹn 22/22 ticket Jira với 35 story points qua tám Pull Request được duyệt chéo.  
> Mỗi đầu việc đều gắn một chủ sở hữu duy nhất theo năm vai trò tóm tắt bên phải màn hình, và tuyệt đối không có dòng code nào vào `main` mà chưa qua review chéo — như minh chứng trên slide, nơi quá trình review từng dòng đã bắt sống lỗi regex đọc tiền Việt và yêu cầu bổ sung unit test trước khi gộp. Kỷ luật vận hành đó luôn bám chặt vào một đường cơ sở yêu cầu rõ ràng.

---

## Phần 2: Yêu cầu phần mềm, Quy tắc nghiệp vụ & Yêu cầu phi chức năng (`3:00 – 6:00`)
**Người trình bày:** Phạm Hữu Nam (`24125015` · UI/UX & Mini App Developer)

### Slide 05 — Chốt mười một Use Case cốt lõi cho PA5 và chủ động hoãn bốn mô-đun phụ (`3:00 – 3:45` · `0:45`)
> Dựa trên bản Đặc tả Use-Case cuối cùng, nhóm giữ phạm vi phát hành thật tập trung — chốt **mười một use case cốt lõi** đi qua ba giai đoạn của một khoản chi thay vì dàn trải mỏng:
> - **Ghi nhận:** Ghi chi tiêu qua chat tự nhiên, đọc ảnh hóa đơn bằng OCR, tách phần chia tiếng Việt, và lập hóa đơn điện nước hoặc tiền nhà chủ trọ.
> - **Đối soát:** Thành viên duyệt Đồng ý, Từ chối kèm lý do bắt buộc, hoặc Chỉnh sửa — kết hợp tự động xác nhận khi hết hạn chờ.
> - **Quyết toán & Theo dõi:** Tối giản số giao dịch chuyển khoản, thanh toán xác nhận hai chiều, sinh mã EMVCo VietQR động, nhắc nợ lịch sự ở mốc 24 giờ và 48 giờ, cùng sổ cái Mini App ba tab.  
> Bốn mô-đun quản trị và biểu quyết phụ được chủ động dời khỏi đợt phát hành này để ưu tiên tuyệt đối cho độ chính xác tiền bạc.

### Slide 06 — Bốn quy tắc nghiệp vụ bất biến bảo vệ từng đồng trước khi ghi sổ cái (`3:45 – 4:40` · `0:55`)
> Trong chi tiêu chung, sự mập mờ sẽ sinh tranh cãi, nên TroMate áp đặt bốn quy tắc nghiệp vụ nhất quán từ nhóm chat, Mini App đến cơ sở dữ liệu:
> - Thứ nhất, chỉ người trực tiếp trả tiền mới được tạo khoản chi; khi chia lẻ đồng VNĐ, phần dư thuộc về người trả nếu có tham gia, hoặc thuộc về người được liệt kê đầu tiên theo đúng thứ tự nhập nếu người trả không nằm trong nhóm chia.
> - Thứ hai, các khoản rủi ro cao — tiền nhà, điện, nước và ảnh chụp OCR — luôn bắt buộc **100 phần trăm thành viên duyệt tay**, không có đồng hồ tự duyệt; chỉ khoản chi văn bản thông thường mới chốt theo **khung thời gian chờ 1 đến 30 ngày** của phòng ngay lúc chia sẻ.
> - Thứ ba, việc mở hay quét mã VietQR không bao giờ tự xóa nợ; số dư chỉ thay đổi khi **người nhận tiền** xác nhận đã nhận đủ.
> - Thứ tư, phòng gói Free có 10 lượt quét ảnh mỗi tháng và xem lịch sử đã tất toán trong 30 ngày, nhưng các khoản đang chờ duyệt và nợ chưa trả thì luôn hiển thị.

### Slide 07 — Phối hợp thao tác nhanh trong nhóm chat với không gian Mini App ba tab (`4:40 – 5:20` · `0:40`)
> Nhóm phân tách trải nghiệm hợp lý giữa hai kênh — và cũng minh bạch hoàn toàn về ranh giới giao diện đã triển khai.  
> Trên **nhóm chat và chat riêng Telegram**, bot xử lý gọn lệnh `/new` bằng chữ hoặc ảnh, thẻ duyệt trực tiếp, lệnh `/balance`, sinh mã VietQR kèm xác nhận thanh toán hai chiều và tin nhắn nhắc nợ song ngữ ở mốc 24 và 48 giờ.  
> Bên trong **Mini App nhúng**, nhóm hoàn thiện không gian ba tab — `Phòng` xem tổng chi, `Số dư` xem công nợ tối giản, và `Lịch sử` lọc theo 7, 30, 90 ngày kèm thông báo giới hạn 30 ngày gói Free — cùng hộp thoại tạo nhanh `+ Ghi chi tiêu mới`, màn hình duyệt và khiếu nại theo vai trò, màn hình đối chiếu ảnh OCR, biểu mẫu tách hóa đơn chủ trọ và luồng thanh toán. Việc giữ thao tác nhập chỉ số công tơ lẻ ở phía bot/API là sự đánh đổi phạm vi có chủ đích của cả nhóm để trau chuốt độ ổn định của sổ cái.

### Slide 08 — Các chỉ tiêu phi chức năng được bảo chứng bằng mật mã và ràng buộc dữ liệu (`5:20 – 6:00` · `0:40`)
> Các yêu cầu phi chức năng chuyển hóa niềm tin của người dùng thành những cam kết đo đếm được: **0 đồng sai số làm tròn** nhờ kiểu `BIGINT` nguyên VNĐ trên sổ cái ghi kép và ràng buộc `share_amount > 0` ngay tại database; **phân tích tin nhắn dưới 2 giây** kèm bộ đọc tiền Việt bằng biểu thức chính quy dưới 5 mili-giây khi Gemini bận; **đọc ảnh OCR dưới 5 giây** (đạt trung bình 3.15 giây trên hóa đơn thật); và **cô lập dữ liệu phòng 100 phần trăm** nhờ kiểm tra chữ ký HMAC-SHA256 `WebAppData` của Telegram, độ mới của phiên và quyền thành viên trên mọi API. Để giữ vững các cam kết đó khi nhiều người thao tác cùng lúc, hệ thống cần một kiến trúc backend chặt chẽ.

---

## Phần 3: Kiến trúc hệ thống, Giải thuật & Xử lý đồng thời (`6:00 – 9:00`)
**Người trình bày:** Nguyễn Gia Hào (`24125008` · Technical Lead & Backend Architect)

### Slide 09 — Kiến trúc bất đồng bộ bốn tầng với biên giao dịch Unit-of-Work nghiêm ngặt (`6:00 – 7:00` · `1:00`)
> Backend của TroMate được tổ chức thành bốn tầng bất đồng bộ tách biệt trên nền **Python 3.12**.  
> Ở biên ngoài, webhook Telegram được bảo vệ bằng khóa bí mật và các lời gọi Mini App mang chữ ký `X-Telegram-Init-Data` đi vào tầng router **FastAPI** cùng **aiogram 3**. Tầng router tuyệt đối không chạy truy vấn SQL trực tiếp mà ủy quyền hoàn toàn cho **Tầng Domain Services** xử lý khoản chi, phân tích phần chia tiếng Việt, tính số dư, thanh toán, cài đặt phòng và lập lịch nền.  
> Mọi ca sử dụng có ghi dữ liệu đều chạy trọn trong một **Unit of Work** (`AsyncSession`) duy nhất trên **Neon PostgreSQL 16** thông qua `SQLAlchemy 2`, `asyncpg` và 12 bản migration **Alembic**. Các dịch vụ ngoài nằm sau lớp adapter có thể hoán đổi: **Google Gemini** đa phương thức đi kèm **PaddleOCR** và bộ đọc tiền Việt dự phòng, bộ tạo mã **EMVCo / NAPAS 247 VietQR** thuần Python có kiểm tra `CRC16-CCITT`, và kho lưu trữ ảnh kiểm soát quyền theo phòng.

### Slide 10 — Quy hoạch động bitmask tập con tổng bằng 0 tối ưu hơn thuật toán tham lam (`7:00 – 8:05` · `1:05`)
> Ở lõi nghiệp vụ, giải thuật Tối giản nợ thể hiện rõ cách nhóm cải tiến vượt lên trên cách làm sách giáo khoa. Vì mọi khoản chi đã xác nhận và mọi lần trả nợ đều ghi các bút toán có tổng bằng 0 vào `ledger_entries`, tổng số dư ròng của cả phòng luôn bằng 0.  
> Thuật toán **tham lam ghép cặp người nợ lớn nhất với chủ nợ lớn nhất** chạy trong `O(N log N)` và giới hạn tối đa `N - 1` giao dịch — đủ để triệt tiêu các vòng nợ khép kín về 0 lần chuyển. Tuy nhiên, trong đợt rà soát Sprint 5, nhóm chứng minh thuật toán tham lam bỏ lỡ các tập con độc lập có tổng bằng 0: trên bộ dữ liệu chuẩn 5 thành viên (`+600k, +500k, +400k, -900k, -600k`), việc ghép `-900k` với `+600k` trước làm phát sinh **4 lần chuyển khoản**.  
> Nhóm đã nâng cấp `simplify_debts()` trong `debt_engine.py` sang **quy hoạch động bitmask tìm phân hoạch tập con tổng bằng 0 chính xác** (`O(3^n)`) cho phòng từ 15 người trở xuống — tách 5 số dư trên thành 2 nhóm tự cân bằng để đạt **mức tối ưu tuyệt đối 3 lần chuyển khoản** — và tự động chuyển về tham lam `O(N log N)` nếu phòng vượt quá 15 người. Cả `/balance`, `/debts` lẫn Mini App đều dùng chung hàm thuần túy này.

### Slide 11 — Khóa phiên bản lạc quan và bộ lập lịch bền vững ngăn ghi trùng dưới tải thực (`8:05 – 9:00` · `0:55`)
> Ba cơ chế an toàn đồng thời và bảo mật giúp sổ cái luôn toàn vẹn khi vận hành thật:
> 1. **Khóa lạc quan theo phiên bản (`expenses.version`):** Mỗi khoản chi có bộ đếm `version`. Lượt duyệt cuối cùng cập nhật trạng thái và ghi `ledger_entries` trong cùng một transaction với điều kiện `WHERE id = :id AND version = :v` — ngăn tuyệt đối việc ghi sổ hai lần khi hai bạn bấm Đồng ý cùng một mili-giây, đồng thời trả mã `HTTP 409` cho các thẻ phiên bản cũ.
> 2. **Bộ lập lịch PostgreSQL bền vững:** Các tác vụ nền cho tự động duyệt khi hết hạn và nhắc nợ 24h/48h nhận việc qua `FOR UPDATE SKIP LOCKED`, tự thu hồi lease treo sau 5 phút và chuyển sang trạng thái lỗi sau tối đa 5 lần thử lại.
> 3. **Rào chắn schema & tải tệp:** Partial unique index chặn tạo trùng hóa đơn điện nước hoặc tiền nhà trong cùng kỳ, còn luồng tải ảnh kiểm tra magic-byte, giới hạn dung lượng luồng đọc và chặn tấn công leo thư mục. Tất nhiên, mọi cam kết kiến trúc đều phải được chứng minh bằng số liệu kiểm thử tự động.

---

## Phần 4: Kiểm thử tự động, Độ bao phủ & Minh bạch kỹ thuật dùng AI (`9:00 – 12:00`)
**Người trình bày:** Cao Quảng Hưng (`24125010` · Quality Assurance & Test Lead)

### Slide 12 — Ba tầng kiểm thử tự động kết hợp 114 ca kiểm thử chức năng tài liệu hóa (`9:00 – 9:45` · `0:45`)
> Để kiểm chứng TroMate xuyên suốt từ đầu đến cuối — tránh cảnh unit test giả lập xanh nhưng ghép hệ thống thật lại lỗi — nhóm xây dựng tháp kiểm thử tự động ba tầng song song với bộ tài liệu test thủ công, tất cả đều chạy lại được bằng một dòng lệnh trong `README.md`:
> - Tầng một gồm **686 ca unit và component test** qua 13 tác tử kiểm thử (đạt **91.6 phần trăm unit statement coverage**), cô lập bộ đọc tiếng Việt, quy hoạch động tối giản nợ, mã `CRC16` VietQR, chữ ký HMAC `initData` và nhánh dự phòng OCR qua đủ các ca chuẩn, biên và lỗi.
> - Tầng hai gồm **82 ca kiểm thử tích hợp PostgreSQL** trên 14 bộ test nhánh Neon thật, kết hợp **114 ca kiểm thử chức năng** trong `TestCases.xlsx` cho trọn vẹn 11 use case phạm vi PA5 (từ 6 đến 22 ca mỗi use case, vượt xa mức tối thiểu 3 ca của đề bài).
> - Tầng ba gồm **111 kịch bản kiểm thử hệ thống và giao diện tự động**, khởi chạy server FastAPI thật, PostgreSQL thật và trình duyệt Chromium qua **Playwright** có gắn `coverage.py` chế độ đo nhánh ngay trong tiến trình server.

### Slide 13 — 111 kịch bản hệ thống đạt 87.6% độ bao phủ chức năng và không có lỗi bất ngờ (`9:45 – 10:30` · `0:45`)
> Ở đợt chạy kiểm thử hệ thống trước khi sửa lỗi trên **111 kịch bản tự động** — trong đó mỗi use case triển khai đều có từ 6 đến 11 kịch bản, vượt ngưỡng tối thiểu 5 kịch bản — có **105 kịch bản đạt**, **6 kịch bản dừng đúng tại các chốt `@known_defect` đã ghi nhận**, và **0 lỗi bất ngờ** (sau đó `PR #51` đã vá xong 3 lỗi trong phạm vi).  
> Đối chiếu từng kịch bản với 97 chức năng phát hành trong phạm vi, bộ kiểm thử tự động kiểm chứng thành công **85 chức năng — đạt 87.6 phần trăm độ bao phủ chức năng** (và vẫn đạt **83.5 phần trăm** ngay cả khi trừ các tính năng còn lỗi mở), vượt ngưỡng 80 phần trăm trên toàn bộ các cụm ghi chi tiêu, hạn mức OCR, phân quyền duyệt, tối ưu 3 giao dịch trả nợ và cô lập phòng trên Mini App.

### Slide 14 — 81.5% Statement Coverage trên server chạy thật và hai lỗi mở còn lại (`10:30 – 11:15` · `0:45`)
> Đo trực tiếp trên toàn bộ 8.788 dòng lệnh thực thi của `app/` khi server đang chạy — không loại trừ bất kỳ mô-đun nào — bộ kiểm thử hệ thống đạt **81.5 phần trăm statement coverage**, **83.9 phần trăm method coverage** và **57.6 phần trăm branch coverage**; phía Mini App ghi nhận **85.0 phần trăm hàm JavaScript** được thực thi trên Chromium.  
> Thay vì giấu lỗi để lấy con số 100 phần trăm đẹp mắt, cả nhóm theo dõi minh bạch mọi lỗi ghi nhận được: sau khi đã merge **`PR #51`** — vá xong lỗi làm tròn phần trăm, kiểm tra quyền Đại diện phòng, chặn báo trả trùng và màn hình VietQR — chỉ còn **hai lỗi mở trong phạm vi PA5** (`SYS-DEF-03` thiếu thông báo trong nhóm khi tự duyệt quá hạn và `SYS-DEF-04` thiếu tin nhắn khi trạng thái thanh toán thay đổi) cộng thêm một lỗi ngoài phạm vi (`SYS-DEF-05`), tổng cộng còn **3 chốt `@known_defect`**.

### Slide 15 — Cách nhóm định hướng AI — và bốn lỗi thực tế được con người phát hiện khi review (`11:15 – 12:00` · `0:45`)
> Tinh thần minh bạch đó cũng áp dụng cho cách nhóm sử dụng công cụ AI hỗ trợ lập trình. AI giúp tăng tốc viết khung mã lặp và khung test, nhưng **mọi câu prompt đều bị ràng buộc chặt vào từng quy tắc trong Đặc tả Use-Case, giao thức `UnitOfWork` và kiểu nguyên `BIGINT` VNĐ** — đồng thời mọi Pull Request đều trải qua nhiều vòng con người review:
> - Ở **Pull Request backend lõi**, **ba vòng review sửa lỗi** đã giải quyết **21 phát hiện**: nhóm phát hiện AI sắp xếp tên người nhận phần dư theo bảng chữ cái (`An` trước `Zed`) làm sai quy tắc thứ tự nhập, nâng cấp bộ giải nợ tham lam 4 bước lên quy hoạch động chính xác 3 bước, và bổ sung giới hạn dung lượng luồng tải ảnh.
> - Ở **Pull Request Mini App**, **ba vòng review** đã bắt được lỗi thứ tự hiển thị khi AI vẽ chip bộ lọc *trước khi* nạp danh sách danh mục vào ô chọn, đồng thời bổ sung thông báo giới hạn lịch sử 30 ngày gói Free.
> - Và ở **bộ test hồi quy Webhook**, nhóm phát hiện AI đặt lệnh `assert` bên trong tác vụ chạy nền khiến lỗi bị nuốt mất mà `pytest` vẫn báo xanh. Sự kiểm soát kỹ lưỡng này thể hiện rõ ngay trên phần mềm chạy thực tế.

---

## Phần 5: Demo luồng chính của phần mềm & Tổng kết (`12:00 – 15:00`)
**Người trình bày:** Trịnh Võ Nam Kiệt (`24125013` · Scrum Master & Settlement Engineer)

### Slide 16 — Demo Phần 1 trên Telegram: Từ tin nhắn tiếng Việt tự nhiên đến nhắc nợ lịch sự (`12:00 – 13:00` · `1:00`)
> Bây giờ, hãy cùng theo dõi phần mềm đang hoạt động giải quyết trọn vẹn cả ba nỗi đau của phòng trọ đã nêu ở đầu bài — qua các ảnh chụp thực tế từ bot Telegram và backend PostgreSQL đang chạy thật.  
> Đầu tiên là **xóa bỏ tình trạng quên tiền chi vặt**: ngay trong nhóm chat Telegram của phòng, thành viên chỉ cần gõ câu tự nhiên như `/new đi chơi hết 500k` (hoặc gửi kèm ảnh chụp hóa đơn). Chưa đầy hai giây, TroMate hiểu đúng cách viết tiền tiếng Việt, khóa người gửi làm người trả kèm phiếu đồng ý sẵn, chốt thời hạn chờ duyệt của phòng và đăng thẻ chờ xác nhận mà chưa hề làm lệch số dư của ai.  
> Khi các bạn cùng phòng bấm **Đồng ý**, thẻ tự cập nhật tại chỗ sang **Đã xác nhận**, ghi bút toán nguyên VNĐ vào `ledger_entries` và cập nhật `/balance` tức thì. Và để giải quyết **nỗi ngại đòi tiền**, đúng mốc 24 giờ và 48 giờ, bộ lập lịch `SKIP LOCKED` tự gửi tin nhắn nhắc nợ song ngữ lịch sự kèm nút mở thẳng khoản cần thanh toán — và tự dừng ngay khi khoản nợ đã được báo trả hoặc tất toán.

### Slide 17 — Demo Phần 2 trên Mini App ba tab: Tổng quan phòng, Số dư tối giản và Lịch sử đối soát (`13:00 – 14:05` · `1:05`)
> Khi mở Mini App nhúng ngay trong Telegram mà không cần cài đặt gì thêm, nỗi đau thứ hai — **sổ sách cuối tháng rối rắm** — được giải quyết trực quan qua ba tab:
> - Tại tab **`Phòng` (Tổng quan)**, cả phòng xem tổng chi tiêu theo kỳ, tỷ trọng từng danh mục và bấm **`+ Ghi chi tiêu mới`** để tạo nhanh khoản chia đều ngay trên hộp thoại.
> - Chuyển sang tab **`Số dư`**, mỗi thành viên thấy ngay vị thế ròng của mình cùng kế hoạch chuyển khoản tối thiểu, khớp tuyệt đối từng đồng với lệnh `/balance`.
> - Tại tab **`Lịch sử`**, người dùng lọc theo 7, 30, 90 ngày, danh mục hoặc trạng thái; khi chọn mốc 90 ngày trên phòng gói Free, hệ thống hiển thị rõ thông báo giới hạn 30 ngày lịch sử đã chốt nhưng vẫn giữ nguyên các khoản đang chờ duyệt.
> - Khi chạm vào khoản chờ duyệt hoặc mục **`Ghi hóa đơn chủ trọ`**, Mini App mở màn hình duyệt và khiếu nại đúng theo vai trò hoặc biểu mẫu bóc tách tiền nhà, điện, nước — bắt buộc cả phòng đồng thuận duyệt tay trước khi ghi vào sổ cái.

### Slide 18 — Trải nghiệm không cài đặt, Sổ cái nguyên VNĐ đã kiểm chứng và Tư duy kỹ thuật minh bạch (`14:05 – 15:00` · `0:55`)
> Khép lại phần trình bày của Nhóm 06 về dự án TroMate, có ba điểm cốt lõi tụi mình muốn nhấn mạnh:
> - Thứ nhất là **kỷ luật phạm vi sản phẩm**: nhóm khóa chặt đường cơ sở MVP 11 use case và hoàn thiện trọn vẹn trải nghiệm Bot Telegram kết hợp Mini App ba tab không cần cài đặt, tính toán chuẩn xác từng đồng nguyên VNĐ và hỗ trợ chuẩn EMVCo VietQR.
> - Thứ hai là **chất lượng được đo bằng kiểm thử tự động thực chất**: 686 ca unit/component test (91.6% unit coverage), 82 ca kiểm thử tích hợp Neon PostgreSQL, 114 ca kiểm thử tài liệu hóa và 111 kịch bản hệ thống Playwright chạy thật, đạt **87.6 phần trăm độ bao phủ chức năng** và **81.5 phần trăm statement coverage trên server đang chạy**.
> - Thứ ba là **con người làm chủ công cụ**: nhờ bám sát Đặc tả Use-Case, kiểm duyệt nhiều vòng mọi mã nguồn có AI hỗ trợ và trung thực ghi nhận từng đánh đổi kỹ thuật còn mở, cả năm thành viên trong nhóm đều nắm vững và sẵn sàng bảo vệ từng tầng của hệ thống.  
> Cảm ơn thầy cô, anh chị trợ giảng và các bạn đã lắng nghe — cả năm thành viên nhóm em xin sẵn sàng trả lời các câu hỏi vấn đáp cá nhân.
