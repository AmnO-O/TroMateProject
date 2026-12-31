# TroMate · Ôn vấn đáp cả nhóm

Đọc phần của mình để nhớ quyết định và bằng chứng, rồi đọc phần của người làm trước và sau mình trong cùng luồng. Khi luyện, che cột trả lời. Mỗi người tự giải thích bằng tiếng Anh trong khoảng 20–30 giây, sau đó thử đổi một dữ kiện trong ví dụ.

## 1. Cả nhóm cùng nắm một giao dịch

| Thời điểm | Hệ thống làm gì | Điều cần kiểm chứng |
| --- | --- | --- |
| Huy gửi `/new Mua đồ chợ 300k cho Lan, Minh và tôi` | UC01 nhận lệnh. UC03b hiểu 300k là 300.000đ, xác định ba người và chia đều. | An ở cùng phòng nhưng không tham gia. Huy vừa là người ứng tiền vừa chịu một phần. |
| Huy chia sẻ | Bản nháp (Draft) chuyển sang Pending. Huy đã đồng ý. | Mọi người thấy khoản chi, chưa ai có nợ mới. |
| Lan đồng ý | UC05 ghi 2/3. Minh vẫn có thể phản đối kèm lý do. | Nếu Huy sửa thành 360.000đ, tiền mỗi người đổi thành 120.000đ. Phiếu của Lan ở bản cũ mất hiệu lực. |
| Minh đồng ý trên bản 300.000đ chưa sửa | Xác nhận và ghi sổ trong cùng một transaction. | Huy +200.000, Lan −100.000, Minh −100.000, An 0. Tổng bằng 0. Gửi lại lần cuối không được ghi thêm. |
| Xem số dư | UC07 tính cách chuyển tiền. UC11 hiển thị tổng chi, số dư và lịch sử. | Chi tiêu phòng là 300.000đ. Số Huy cần nhận chỉ là 200.000đ vì Huy tự chịu 100.000đ. |
| Lan thanh toán | UC09 tạo VietQR. UC08 ghi nhận Lan báo đã chuyển. UC10 ngừng nhắc Lan về khoản đã báo. | Khi Huy xác nhận nhận tiền, Lan về 0, Huy còn +100.000, Minh vẫn −100.000. |

**Ba nhánh ngoài ví dụ.** UC03a đọc ảnh rồi cho người dùng kiểm tra. UC04 xử lý chỉ số điện nước hoặc hóa đơn chủ trọ. UC06 có thể tự xác nhận khoản text đủ điều kiện khi đến hạn. Khoản đang tranh chấp, hóa đơn ảnh và khoản điện nước cần xử lý theo quy tắc riêng. Không kết luận mọi khoản chi đều cần đủ phiếu hoặc luôn tự xác nhận.

**Cách đọc bằng chứng.** Jira xác định người phụ trách. W01–W12 là báo cáo tuần. Các ví dụ giải thích nghiệp vụ dùng cùng dữ liệu để cả nhóm đối chiếu. Bảng cuối mỗi phần có câu hỏi và gợi ý trả lời bằng tiếng Anh. Mã test dẫn tới [System report](../../pa/PA5-Group06/system-tests/report.md). [Bản tiếng Anh](pa5-project-overview.md) có đường dẫn đến PR và mã nguồn.

## 2. Tôn · Từ vấn đề người dùng đến quy tắc ghi nợ

### Khảo sát, persona và Vision

[Proposal PA0, mục 6](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/pa/PA0/project-proposal.md) ghi 9 phản hồi. Bốn người nhớ chi tiêu trong đầu, 6/9 ngại lộ dữ liệu. Điểm trung bình cho tối giản nợ là 4,22/5, nhập chi tiêu tự nhiên là 4,11/5. Nhóm dùng dữ liệu này để ưu tiên ghi nhanh trong chat, kiểm tra khoản chi và giảm số lần chuyển tiền. Mẫu 9 người chỉ cho biết nhu cầu ban đầu. Không suy rộng cho toàn bộ sinh viên Việt Nam.

- **Problem statement** nêu người gặp khó khăn và hậu quả. Người ứng tiền phải lục lại chat, nhớ ai tham gia và tự đòi từng khoản.
- **Product position** nêu nhóm khách hàng, loại sản phẩm và lợi ích. TroMate giúp nhóm ở chung ghi, duyệt và đối soát ngay trong Telegram. Người đã dùng Telegram không phải cài thêm app chia tiền.
- **Roommate** quan tâm phần mình chịu, quyền phản đối và lịch sử. **Room Representative** cần đối chiếu kỳ hóa đơn, đơn giá và số công tơ. Vai trò đại diện không cho phép duyệt thay mọi người.
- **MVP scope** ưu tiên chuỗi ghi → duyệt → tất toán. PA5 có 11 UC. UC12–15 nằm ngoài phạm vi chấm đã chọn. Một đoạn code hoặc một test cho tính năng ngoài phạm vi không tự mở rộng phạm vi đó.

### Use case, UML, System Context và SAD 1–4

Cùng lấy việc Lan bấm **Đồng ý** để phân biệt các sơ đồ. Đây là cách diễn giải khi thi, không phải bản chép nguyên hình.

| Tài liệu | Nó trả lời điều gì trong ví dụ? |
| --- | --- |
| Use Case Diagram | Ai có mục tiêu gì? Người tham gia đánh giá khoản chi. Đặc tả chữ của Hưng bổ sung điều kiện, luồng thay thế và kết quả. |
| System Context | Ranh giới nằm ở đâu? Telegram chuyển tương tác, TroMate quản lý khoản chi và ledger, dịch vụ OCR trả dữ liệu gợi ý, ngân hàng thực hiện chuyển tiền. |
| Class Diagram | Expense liên hệ với thành viên, phần chia và phiếu biểu quyết. Phần chia là số tiền, phiếu là quyết định. |
| Sequence Diagram | Mini App gửi yêu cầu → API kiểm tra người dùng → service kiểm tra phiên bản và phiếu → lưu trong transaction → trả trạng thái. |
| State Diagram | Draft → Pending → Confirmed. Từ Pending có thể bị dispute hoặc hủy. Sửa khoản chi tạo lượt duyệt mới. |

[SAD PA4](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/pa/PA4-Group06/sad/TroMate_SAD.docx) §1 xác định phạm vi kiến trúc, §2 nêu mục tiêu và ràng buộc, §3 chọn các use case ảnh hưởng kiến trúc, §4 mô tả trách nhiệm và tương tác giữa các thành phần. Ví dụ, yêu cầu không tăng nợ hai lần dẫn đến kiểm tra phiên bản và ghi xác nhận cùng ledger trong một transaction. Nếu ghi ledger thất bại, trạng thái cũng phải rollback.

### UC04, UC05 và tiêu chí kiểm thử

Trong `services/invoice.py`, tiền thuê 4 triệu cộng phụ phí 200.000đ cho tổng 4,2 triệu. Nếu nhập tổng in 4,3 triệu, hệ thống chặn để sửa. Nếu riêng dòng điện khác số ước tính theo công tơ, hệ thống cảnh báo để đại diện đối chiếu. Hai phép kiểm tra trả lời hai câu khác nhau, cộng đúng chưa và khoản tính có hợp lý không. UC04-S06 kiểm quyền, S08 kiểm sửa tổng. UC05-S04 kiểm xóa phiếu cũ, S07 kiểm hành động trên phiên bản cũ.

| Câu hỏi | Câu trả lời ngắn |
| --- | --- |
| How did user research affect the scope? | Four of nine respondents relied on memory. We prioritized quick chat entry and a history that roommates can check. |
| Why check the version when Lan votes? | She may be approving an old amount. We reject the stale action and ask her to review the new split. |
| Why can a bill add up correctly and still need review? | The totals can match while a utility charge differs from the meter estimate. We flag that difference for the representative. |

## 3. Nam · Từ nhu cầu người dùng đến thao tác trên màn hình

### Nghiên cứu, prototype và đặc tả giao diện

Bộ [câu hỏi PA0](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/pa/PA0/interviews/interview-questions.md) và bằng chứng người dùng giúp xác định cách ghi tiền hiện tại, lúc dễ quên và rào cản khi đổi công cụ. Khi thiết kế, tách thao tác xuất hiện thường xuyên khỏi thao tác cần nhiều thông tin. Gửi một câu trong chat giúp ghi nhanh. Khi cần so ảnh với tổng tiền hoặc xem nhiều khoản, Mini App có chỗ cho danh sách, bộ lọc và biểu mẫu.

W02 ghi user flow, danh sách màn hình và sáu wireframe. **User flow** mô tả đường đi từ nhận thẻ đến kiểm tra và đồng ý. **Wireframe** xác định vị trí tổng tiền, người trả, phần chia và nút. **Prototype** cho thử chuyển màn hình. **UI specification** quy định trạng thái nào hiện nút nào, phản hồi sau thao tác và lỗi cần hiển thị. Thiết kế PA3 có hai phương án cho mỗi màn hình chính. [Bản PA4](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/pa/PA4-Group06/ui-design/UI%20Design.docx) giải thích lựa chọn phối hợp chat và Mini App. Một tính năng xuất hiện trên mockup chưa đủ chứng minh nó có trong release.

### Mini App, SAD 5–6 và reminder

- **Phòng** trả lời phòng đã chi bao nhiêu trong kỳ. **Số dư** trả lời ai cần chuyển cho ai. **Lịch sử** giải thích những khoản nào tạo ra con số đó. Đổi kỳ phải làm mới dữ liệu liên quan. Phòng mới phải hiện 0 và danh sách trống thay vì lỗi.
- **Free plan.** UC11-S05 so sánh khoản đã giải quyết cách đây 29 và 31 ngày. Khoản cũ chưa xử lý vẫn cần hiện để thành viên giải quyết. UC11-S07 kiểm tra người từ phòng khác kể cả khi biết link.
- **Handover giữa Hào và Nam.** Scheduler quyết định đúng người và đúng lúc. Nội dung thông báo và deep link đưa người đó tới đúng khoản. Nếu thiếu tài khoản nhận tiền, đưa về trang số dư thay vì hứa có QR.
- **SAD §5** mô tả nơi chạy và đường truyền, từ Telegram WebView qua HTTPS tới FastAPI và PostgreSQL. **§6** chỉ nơi sửa code, chẳng hạn `web/miniapp.html` cho giao diện, `api/mini_app.py` cho endpoint và `services/` cho quy tắc. Cùng một lỗi nút bị ẩn và lỗi server cấp quyền sai cần kiểm tra ở hai nơi.
- **Báo cáo, bàn giao và slide.** Báo cáo tuần tách việc đã làm, người phụ trách, vướng mắc và kế hoạch. Kiểm tra từ clean clone giúp phát hiện thiếu dependency, biến cấu hình hoặc migration mà máy dev đã có sẵn. Khi đưa số liệu lên slide, ghi rõ phiên bản và mẫu số.

| Câu hỏi | Câu trả lời ngắn |
| --- | --- |
| Why keep both chat and a Mini App? | Chat is fast for entry. The Mini App lets users compare the receipt, the amount and the split before sharing. |
| Can hiding the edit button protect an expense? | No. A client can call the API directly. The server must check the user, room and action. |
| Why keep an old pending item visible? | A roommate still needs to act on it. Hiding it would prevent review. |

## 4. Hào · Kiến trúc, dữ liệu, OCR và tác vụ nền

### Từ proposal đến component diagram

Proposal giải thích vấn đề đáng giải quyết. Kế hoạch phát triển biến các rủi ro thành việc phải thử sớm. Ví dụ, nếu đọc ảnh quá chậm hoặc sai chỉ số, luồng chính phải cho nhập tay và sửa. Một **technical spike** là thử nghiệm nhỏ để ra quyết định trước khi đầu tư triển khai. Kết quả spike có giới hạn theo tập ảnh, model và môi trường.

**Theo một yêu cầu qua các component.** Telegram gửi update đến FastAPI qua webhook. Aiogram chuyển lệnh cho handler. Mini App gọi API qua đường khác. Hai đường dùng chung service để kiểm tra quyền, tính toán và chuyển trạng thái. Repository đọc ghi PostgreSQL. Unit of Work giữ các thay đổi liên quan trong cùng transaction. Adapter cô lập dịch vụ ngoài như OCR và Telegram. Thay đổi câu chữ thông báo không nên làm đổi quy tắc ghi nợ.

**Database và migration.** Hào triển khai lớp lưu trữ, migration và tích hợp số dư. ERD của Kiệt mô tả cấu trúc dữ liệu. Alembic đưa database cũ đến cấu trúc mới theo từng phiên bản. Nếu chỉ cập nhật Python model, database đã tồn tại có thể thiếu cột. Cả `/balance` và Mini App phải đọc cùng ledger nên có thể kiểm tra chéo bằng UC07-S01.

### OCR, scheduler và kiểm thử

- [Báo cáo OCR](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/docs/analysis-and-design/TECHNICAL_SPIKES_SCRUM-99_OCR.md) ghi Flash-Lite đọc đúng **15/16 tổng hóa đơn thật** nhưng chỉ **10/19 chỉ số công tơ thật** trong thử nghiệm được báo cáo. Đọc đúng tổng không chứng minh từng dòng hàng đều đúng. Ảnh công tơ cần người kiểm tra vì chỉ một chữ số sai làm thay đổi lượng tiêu thụ.
- Vision đặt mục tiêu OCR dưới 3,5 giây. Spike ghi p95 có lúc tới 28,6 giây trên free tier. Phân biệt thời gian bot phản hồi ban đầu và thời gian trả kết quả nhận diện. Không dùng thời gian nhận webhook để tuyên bố OCR đạt mục tiêu.
- **Xử lý kết quả.** Ảnh không phải hóa đơn thì không tạo expense. Thiếu tổng thì hỏi lại. Nếu máy đọc 248.000đ thay vì 245.000đ, người dùng sửa trước khi chia sẻ. Gemini lỗi có thể dùng OCR local. Không cam kết hai engine trả đủ trường giống nhau.
- **Tác vụ nền.** UC06 xử lý deadline của expense. UC10 nhắc về khoản chuyển tiền đang outstanding. Mốc 23 giờ 59 chưa gửi, 24 giờ gửi lần một, 48 giờ gửi lần hai nếu vẫn cần. Hai worker có thể cùng thấy một việc đến hạn nên scheduler phải giành quyền xử lý trước khi gửi. Xem `_claim_debt_reminder` và UC10-S02–S04.
- **Unit agents và sửa lỗi.** 13 nhóm test cô lập các thành phần. Một kiểm tra quan trọng là hai yêu cầu cùng báo trả một khoản không thể dẫn đến hai lần tất toán. Có thể kiểm tra logic bằng unit test, nhưng tranh chấp giữa transaction cần kiểm tra với PostgreSQL. W11 ghi Kiệt, Hào và Tôn cùng tham gia phần backend và migration. Không quy cả phần này cho một người.

| Câu hỏi | Câu trả lời ngắn |
| --- | --- |
| Why can a receipt test pass when the OCR model is inaccurate? | A stand-in can return the expected fields. That checks our review logic. Recognition accuracy needs real images and a real engine. |
| Why is a reminder different from auto-confirmation? | A reminder asks someone to act. Auto-confirmation changes an eligible expense and posts it to the ledger. |
| Why do we need a migration if the model changed? | The model describes what the code expects. A migration updates the existing database to match it. |

## 5. Hưng · Từ đặc tả đến test case và defect report

### Viết yêu cầu có thể kiểm tra

Một use case có actor, precondition, trigger, main flow, alternative flow và postcondition. Với UC05, Lan là người tham gia, khoản chi còn Pending và link trỏ đến bản hiện tại. Lan đồng ý thì hệ thống ghi một phiếu. Nếu đó là phiếu cuối, hệ thống xác nhận và ghi sổ. Nếu Lan phản đối kèm lý do, khoản chi chuyển sang Disputed. Link cũ sau khi sửa phải bị từ chối. Chỉ viết “người dùng duyệt được” sẽ bỏ sót cả ba điều kiện.

[Đánh giá ví điện tử](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/docs/analysis-and-design/ewallet.md) tập trung vào MoMo. API thu tiền của merchant có yêu cầu đăng ký và điều kiện sử dụng. Nghiên cứu chưa chứng minh việc dùng API đó cho trả nợ cá nhân. Nhóm chọn chuyển khoản ngoài ứng dụng và xác nhận từ người nhận. Không suy rộng kết quả MoMo cho mọi nhà cung cấp.

### Một yêu cầu đi qua bốn tài liệu

| Tài liệu | Nội dung cần nhớ qua ví dụ “chỉ ghi nợ một lần” |
| --- | --- |
| Test Plan | Xác định phạm vi, rủi ro, môi trường, người kiểm tra và cách đánh giá. Rủi ro ở đây là retry sau khi mạng chậm. |
| Test Cases | Ghi trạng thái ban đầu, ai thao tác, các bước, expected result, actual result, tester, ngày và kết quả. Cần kiểm tra số dư trước và sau. |
| Automated system test | `test_everyone_agrees` kiểm tra 2/3, 3/3 rồi gửi lại yêu cầu của Minh. Mong đợi HTTP 409 và ledger giữ nguyên. Nếu chỉ xem ảnh cuối, có thể bỏ sót việc ghi nợ sớm. |
| Test Report | Tổng hợp pass/fail, liên kết case với defect và phân biệt kết quả lúc chạy với thay đổi sau đó. Nhiều case có thể cùng gặp một lỗi. |

**Ví dụ tách lỗi.** Dùng “Tiền nước uống” để kiểm tra thời hạn dễ kéo thêm lỗi phân loại Utilities. UC01-TC03 dùng giao dịch đi chợ để kiểm thời hạn. UC01-TC13 kiểm riêng phân loại nước uống. Khi một case fail, nhóm xác định được quy tắc nào sai.

**Phạm vi kiểm thử.** Test Plan PA4 v3 bao phủ 15 UC. PA5 chọn 11 UC. Mỗi UC cần ít nhất 3 case trong workbook và 5 scenario tự động. W05 ghi công việc CI và tập câu chat. CI phát hiện lỗi lặp lại trên mỗi thay đổi, còn tập câu chat thử cách người dùng thực sự viết số tiền. W10 rà thiếu coverage, W11 kiểm backend, W12 tổng hợp test và defect.

| Câu hỏi | Câu trả lời ngắn |
| --- | --- |
| What is the boundary test for the tenth free scan? | Start with nine scans used. The tenth should work. The eleventh should be blocked, while text entry should still work. |
| Why are 40 failed cases different from 40 defects? | Several cases can expose the same cause. We group failures by defect and keep links to each affected case. |
| Why can a feature count as covered and still have a defect? | One scenario passed for that feature. Another path, such as a retry or a missing notification, may still fail. |

## 6. Kiệt · Kế hoạch, mô hình dữ liệu và thanh toán

### Điều phối và Software Development Plan

Từ phân tích phản hồi, nhóm chuyển nhu cầu thành backlog, chỉ định người phụ trách và đặt tiêu chí nghiệm thu. Ví dụ, “giảm số lần chuyển” phải kiểm bằng một tình huống cụ thể. Kiểm tra tổng tiền không đổi là cần thiết nhưng vẫn có thể bỏ sót một phương án chuyển dư bước.

[SDP v2](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/pa/PA2-Group06/project-plan/TroMate_SDP_v2.0.docx) dùng ba giai đoạn RUP để mô tả mục tiêu và các sprint để chia việc. **Inception** xác định vấn đề, người dùng, phạm vi. **Elaboration** kiểm tra kiến trúc và rủi ro như OCR, QR, nhiều người thao tác cùng lúc. **Construction** triển khai và kiểm thử. Khi trình bày, phân biệt lịch dự kiến trong SDP với báo cáo thực tế từng tuần.

**Bàn giao.** Jira liên kết yêu cầu, phụ trách và task phụ thuộc. Weekly report ghi tiến độ theo tuần. Tracking record tổng hợp bằng chứng qua các sprint. Khi đóng gói cần kiểm tra đúng phiên bản source, hướng dẫn chạy, tài liệu, test report và link có thể mở từ bên ngoài máy người làm.

### ERD, parser và công tơ

- [ERD](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/docs/analysis-and-design/database-schema-erd.md) tách User khỏi Member. Một người có thể ở nhiều phòng, mỗi lần tham gia có vai trò riêng. Expense lưu khoản chi chung. Expense share lưu ai chịu bao nhiêu. Phiếu lưu quyết định. Ledger lưu thay đổi tài chính. Khi một thành viên từ chối, không được suy ra từ bảng chia tiền rằng người này đã mắc nợ.
- **Chuẩn hóa.** Lưu thông tin tài khoản ngân hàng riêng để không sao chép vào từng khoản chi. Lưu VND nguyên để tránh sai số số thực. Chia 100.000 cho ba người có thương 33.333 và dư 1. Trong equal split, người trả nhận phần dư nếu tham gia, nếu không thì người đầu danh sách nhận.
- **Parser.** Tách “300k” thành 300.000, xác định người trả từ người gửi, đối chiếu tên trong phòng rồi chia. Thiếu Minh thì hai người còn lại phải chịu 150.000 thay vì 100.000. Bản nháp cho phép phát hiện sai người trước khi tạo nợ. Test webhook kiểm việc chuyển update tới aiogram, không chứng minh parser hiểu đúng tất cả câu tiếng Việt.
- **Công tơ.** Từ 1.250 lên 1.380 là 130 kWh. Nhân 5.000đ được 650.000đ. Chỉ số 1.249 thấp hơn tháng trước phải bị chặn. Nếu thiếu chỉ số trước hoặc đơn giá thì yêu cầu bổ sung. Phân biệt đọc số từ ảnh, tính tiền và kiểm tra hóa đơn tổng của chủ trọ.

### Tối giản nợ và VietQR

Ví dụ tự luyện theo đơn vị nghìn đồng. A và B cần nhận 8 và 7. C, D, E lần lượt nợ 7, 5, 3. Tổng bằng 0.

- **Greedy** ghép cặp lớn nhất. C trả A 7, D trả B 5, E trả B 2 rồi trả A 1. Tổng cộng 4 lần.
- **Exact solver** tách hai nhóm tổng bằng 0. C trả B 7. D và E trả A 5 và 3. Tổng cộng 3 lần. Có ba người nợ nên không thể ít hơn ba.
- Với n số dư khác 0, một nhóm k người tổng bằng 0 có thể giải quyết trong tối đa k−1 giao dịch. Mỗi thành phần liên thông của phương án thanh toán phải có tổng bằng 0. Vì vậy tối đa hóa số nhóm độc lập sẽ tối thiểu hóa số giao dịch. `simplify_debts` dùng bitmask DP cho tối đa 15 số dư khác 0 có tổng bằng 0. Vượt giới hạn thì dùng greedy, không bảo đảm tối ưu.

**QR và payment lifecycle.** QR điền ngân hàng, tài khoản, tiền và nội dung. Kiểm thử có thể giải mã ảnh QR để so các trường. Việc tiền thực sự đến tài khoản cần người nhận xác nhận. Khi người nhận báo chưa nhận, hai bên có thể đối chiếu mã giao dịch. Không tự xóa nợ từ một ảnh chụp màn hình.

| Câu hỏi | Câu trả lời ngắn |
| --- | --- |
| Why store membership separately from a user? | The same person can belong to several rooms and have a different role in each one. |
| Can a valid transfer plan still be suboptimal? | Yes. Two plans can preserve every balance, yet one takes four payments and the other takes three. |
| Why does scanning a QR leave the debt unchanged? | The QR provides payment instructions. The recipient confirms that money arrived before we settle the debt. |

## 7. Đọc kết quả test và trả lời chéo

| Số liệu | Ý nghĩa khi trình bày |
| --- | --- |
| [114 workbook cases](../../pa/PA5-Group06/test/TestCases.xlsx) | 74 pass, 40 fail trong 11 UC. PA4 có 153 case trên 15 UC. PA5 loại 39 case của UC12–15, bỏ UC09-TC02 và thêm UC01-TC13. |
| [686 unit tests](../../pa/PA5-Group06/unit-tests/report.md) | 13 agents, 684 pass, 2 skip. Statement 91,6%, method 96,0%, branch 75,9%. |
| 82 DB tests trong 14 file | Số được pytest thu thập tại `1f3af72`. Collection không cho biết có bao nhiêu test chạy thành công. |
| [111 system scenarios](../../pa/PA5-Group06/system-tests/report.md) | Tại `d22bada`, 105 pass, 6 lỗi đã biết. Statement 81,5%, method 83,9%, branch 57,6%. Môi trường dùng FastAPI, PostgreSQL, Chromium thật và dịch vụ giả lập Telegram Bot API, Gemini. |
| 85/97 = 87,6% functional coverage | Tử số là số chức năng có ít nhất một scenario pass. Có thể có nhiều scenario cho một chức năng. Statement coverage đo câu lệnh đã chạy, branch coverage đo các hướng rẽ đã đi qua. |

**Tự kiểm tra bằng một tình huống.** Bot gửi đúng thẻ nhưng không báo khi trạng thái thanh toán thay đổi. Phần hiển thị đã hoạt động, quy tắc gửi thông báo vẫn có thể sai. Báo cáo gốc ghi sáu lỗi. PR #51 sửa ba lỗi. [Thay đổi UC06/08](https://github.com/AmnO-O/TroMateProject/commit/07e84fb) bổ sung hai thông báo. UC13 nằm ngoài scope. Khi được hỏi kết quả đã đo, dùng số theo lần chạy gốc. Không tự cộng thành 110 pass.

### Vòng hỏi chéo cho cả nhóm

| Tình huống | Nối kiến thức của ai? | Đáp án cần chạm tới |
| --- | --- | --- |
| Người từ phòng khác có link khoản chi hợp lệ thì xem được không? | Nam, Hào, Tôn | Kiểm chữ ký xác định danh tính. Kiểm membership và quyền mới quyết định xem được hay không. UC11-S07. |
| Huy chỉnh số tiền ngay lúc Lan bấm duyệt ở thẻ cũ thì sao? | Tôn, Hào, Hưng | Kiểm phiên bản, bỏ phiếu cũ khi sửa, từ chối thao tác lỗi thời. Kiểm số dư và phiên bản mới thay vì chỉ xem giao diện. |
| Ảnh hóa đơn hiện đúng tổng nhưng sai tên người tham gia thì có thể chia sẻ ngay không? | Hào, Nam, Kiệt | Nhận diện tổng và xác định người chia là hai bước. Đối chiếu draft, sửa trước khi chia sẻ. |
| Tại sao tổng chi phòng không giảm sau khi Lan hoàn tiền? | Kiệt, Nam, Hưng | Lần mua ban đầu vẫn là 300.000đ. Thanh toán làm thay đổi công nợ, không xóa lịch sử chi tiêu. |
| Một test chạy qua màn hình thật có chứng minh Gemini đọc đúng không? | Hưng, Hào | Phải kiểm tra nguồn trả kết quả. Nếu Gemini bị thay bằng stand-in thì bài test chỉ chứng minh luồng xử lý dữ liệu giả lập. |

### Nguồn phân công và chỗ cần phân biệt

Đối chiếu [Jira](https://apcs24-cs300.atlassian.net/jira/software/projects/SCRUM/list/VdSqdpb), [W01–08](https://github.com/AmnO-O/TroMateProject/tree/1f3af72/docs/management/weekly-reports) và [W09–12](https://github.com/AmnO-O/TroMateProject/tree/c5a5a2a/docs/management/weekly-reports). Nội dung chuyên môn lấy từ [Vision](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/pa/PA2-Group06/vision/rup_vision_sp_v2.9.docx), [System Context](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/pa/PA3-Group06/system-context/system-context-description_v2.docx), [Test Plan](https://github.com/AmnO-O/TroMateProject/blob/1f3af72/pa/PA4-Group06/test/TestPlan.docx) và [ma trận scope PA5](../../pa/PA5-Group06/requirements/pa5-scope-matrix.md).

- **Nghiên cứu người dùng.** W01 ghi Tôn phụ trách khảo sát 9 phản hồi. Jira 6/13/15 giao Nam phần phỏng vấn và tài liệu, 9 giao Kiệt phân tích. PA0 dùng cùng link Google Form. Chỉ dùng một bộ số liệu 9 người, không cộng thêm mẫu khi chưa có xác nhận.
- **Báo cáo W01–02.** Jira 86/91 giao Nam viết và rà soát. W02 ghi Kiệt chuẩn bị. Chưa quy tác giả duy nhất.
- **SAD 5–6.** W08 ghi cả nhóm, W09 và Jira 141 ghi Nam. Dùng nội dung hai phần để ôn, chưa tách người viết và người review.
