# TroMate · PA5 demo and rehearsal

[Ôn vấn đáp bằng tiếng Việt · Nội dung từng người và bài tập hỏi chéo](pa5-oral-review-vi.md)

**Group 06 · SCRUM-166 · Rehearsal guide**

Accountable owner — Huỳnh Chí Tôn (Tôn Huỳnh Chí on Jira).

**Can one roommate put everyone else in debt just by typing a message?** Show one grocery purchase from entry to final approval. The key moment is the change from two votes to three. The receipt preview is separate. Only the 300,000 VND text purchase enters the ledger.

**Rehearsal deck** — [PA5 Group 06 slides](../../pa/PA5-Group06/presentation/PA5-Group06.pptx) · Use the same speaker order as the [SCRUM-165 script](https://github.com/AmnO-O/TroMateProject/blob/1a6e73f/docs/presentation/pa5_presentation_script.md).

## Run of show

PA5 §f allows 15 minutes plus up to 10 minutes for questions. Each member speaks for at least two minutes and answers independently. The full rehearsal below shortens the first four talks to give Kiệt time for the live workflow. Choose one schedule before starting. Use the notes as prompts. Time actual speech separately from clicks, handoffs and loading.

| Clock | Slides | Speaker and key points |
| --- | --- | --- |
| 00:00–02:15 | 1–4 | **Tôn** · Ask the opening question. Explain the problem of forgotten purchases in shared homes, why students would use Telegram and how the team divided the work. Give one example of a review that changed the product. |
| 02:15–04:30 | 5–8 | **Nam** · Group the 11 use cases into capture, review and settlement. Connect the chat and Mini App to two requirements, whole-đồng accuracy and room isolation. |
| 04:30–06:50 | 9–11 | **Hào** · Follow one vote through FastAPI, the service and PostgreSQL. Explain why the last vote and ledger posting belong in one transaction. Show how net balances become transfers. |
| 06:50–09:10 | 12–15 | **Hưng** · Use the test cues below. Give one coverage figure, one defect and one example of a human check on AI output. Keep the other numbers for questions. |
| 09:10–09:40 | 16–17 | **Kiệt** · “Watch what changes when the last roommate agrees.” Explain that the preview receipt and the live purchase are separate. Switch to Telegram once. |
| 09:40–13:40 | Demo | **Kiệt** · Narrate the UI, receipt preview and approval flow. Leave out the final optional step if behind. |
| 13:40–14:00 | 18 | **Kiệt** · Return to the deck. Answer the opening question using the final balances. |
| 14:00–15:00 | Reserve | Allow for handoffs and delays. End early if unused. |

**If slide 16 starts at 12:00 as in SCRUM-165**, use the three-minute version. Introduce the purchase in 10 seconds, run the four main steps from 12:10 to 14:40 using their original durations, then close on slide 18 in 20 seconds. Leave the UI and receipt previews on slides 16–17 and skip the optional QR. If a live step stalls, use its screenshot immediately.

## Speaker cues for the revised deck

**Slide 7 · Where does each action happen?** “Huy can send text or a photo in Telegram and check `/balance` there. Lan follows the card into the Mini App to review the split. The three tabs are Phòng for the overview, Số dư for transfers and Lịch sử for past expenses. We support landlord invoice breakdown in the Mini App. Standalone meter entry stays in the bot and API.”

**Slide 12 · What did we test?** “We checked individual components with 13 unit agents, then exercised complete workflows with FastAPI, PostgreSQL and Chromium. The workbook records 114 cases across 11 in-scope use cases. Our system tests substitute Telegram and Gemini, so we still need to verify the live connection.” Use the evidence table below for the separate unit and system results.

**Slide 13 · What happened before PR #51?** “Of 111 scenarios, 105 passed and six stopped at known defects. We saw zero unexpected failures. At least one scenario passed for 85 of 97 mapped features, or 87.6%. A feature can pass one scenario and still have an open defect in another.” If asked, removing those features from the numerator gives 81/97, or 83.5%, in that same run.

**Slide 14 · What changed after the run?** “The baseline exercised 81.5% of backend statements. Chromium separately observed calls to 85.0% of Mini App JavaScript functions. PR #51 fixed three of the six known issues. A later change added two missing notifications. The voting tie belongs to deferred scope.”

| Status among the six system-test defects | Evidence to explain if asked |
| --- | --- |
| Fixed in [PR #51](https://github.com/AmnO-O/TroMateProject/pull/51) | SYS-DEF-01 percentage rounding (UC03b-S10), SYS-DEF-02 room representative check for meter entry (UC04-S07), SYS-DEF-06 duplicate payment report (UC08-S09). |
| Notification changes in [07e84fb](https://github.com/AmnO-O/TroMateProject/commit/07e84fb) | SYS-DEF-03 missing group notice on overdue confirmation (UC06-S09) and SYS-DEF-04 missing Telegram notification on payment status change (UC08-S08). |
| Deferred | SYS-DEF-05 concerns a tie in the room’s review-window vote (UC13-S05). |

**Oral follow-up · Why do the counts differ?** Six is the number of failures in the original run. Two was the count of in-scope notification issues immediately after PR #51. The later notification changes need a separate test result.

**Slide 18 · Close.** Use the verified figures from slide 12 and the purchase outcome. Skip the unverified totals listed in the checklist.

## Demo setup

Use a dedicated test room with no existing balances, pending expenses or scheduled changes. The names below come from [UC05-S01](../../pa/PA5-Group06/system-tests/report.md). They are fixture roles. Live account availability is unverified.

| Role | Required state before the talk | Verified account / device |
| --- | --- | --- |
| Huy | Payer in the group chat, ready to send the command | Pending |
| Lan | Active participant with Mini App access in a separate session | Pending |
| Minh | Last voter in a third session with Mini App access | Pending |
| An | Fourth room member excluded from this purchase, no action needed | Pending |

Check the bot responds to `/help`, the Mini App opens for both voters and `/balance` starts at zero. Confirm the room recognizes the names in the command. Use the actual display names if needed and rehearse that exact input. Hide notifications and keep credentials off screen. Check the review window leaves enough time for manual voting.

## Live script

Project Huy’s Telegram Desktop. Lan and Minh vote on their phones. Keep the audience on the group card during both votes. Use a separate preview room for the first two steps so the main room starts clean.

| Clock | Action | Spoken cue and checkpoint |
| --- | --- | --- |
| 09:40–10:05 | **Quick UI tour** · In the preview room, open **Phòng**, **Số dư**, then **Lịch sử**. | “Here is what the room spent, who owes whom and the purchases behind those numbers.” Point to one example per tab. |
| 10:05–10:40 | **Smart receipt** · Open a prepared, unshared photo draft. Use **Sửa trong Mini App** to compare the photo and total. Close without sharing. | “We scanned this receipt before the talk. I can check the total and correct it before anyone is charged.” Show only fields actually read. If the draft is unavailable, show the [receipt review capture](../../pa/PA5-Group06/test/evidence/UC03a-TC01_check.jpg) and disclose that the test supplied the extracted values. |
| 10:40–11:20 | **Start the main scenario** · Switch to the clean room. Show zero balances. Huy sends `/new Mua đồ chợ 300k cho Lan, Minh và tôi`. | “This is a new purchase. Huy paid 300,000 đồng. Only three of the four roommates shared it.” Check that Huy, Lan and Minh each have a 100,000 share and An is excluded. Stop before sharing a wrong split. |
| 11:20–11:50 | Huy taps **Chia sẻ**. Lan opens **Xem khoản chi**. | “Huy already agreed as the payer. The expense is pending. Lan can agree or give a reason to reject it.” |
| 11:50–12:30 | Lan taps **Đồng ý**. Show 2/3 and request a fresh `/balance`. | “Minh can still dispute the purchase. Even with two votes, all balances are zero.” |
| 12:30–13:10 | Minh taps **Đồng ý**. Show **Đã xác nhận**, 3/3 and `/balance`. | “Huy paid 300,000 and owes his own share of 100,000. He gets 200,000 back. Lan and Minh each owe 100,000. An owes nothing.” This completes the scenario. |
| 13:10–13:40 | **Optional · Debt simplification and VietQR**. Show **Số dư**. Only show the QR if a debtor’s view is already available. | “Lan and Minh each pay Huy 100,000. Two transfers are enough because both owe money.” Show one debtor’s **Thanh toán** preview. “The QR fills in payment details. The recipient still needs to confirm.” Stop before reporting or sending money. |
| 13:40–14:00 | Return to slide 18. | “A chat message created a draft. In our example, only the final approval changed the balances. Thank you.” |

**If time is tight**, use the receipt capture, skip the QR and protect the 2/3 and 3/3 checks. Huy is the recipient, so his screen cannot initiate Lan’s payment. The grocery example already needs just two transfers. To explain actual simplification if asked, use a separate example where Lan owes Minh 100,000 and Minh owes Huy 100,000. Minh nets to zero and one transfer from Lan to Huy settles both debts.

**Reset between runs.** Discard an unshared draft or have the creator cancel a pending item. After confirmation use a fresh, prechecked zero-balance demo room. Recheck membership and starting balances. Do not replay the purchase on top of the previous run.

## Offline fallback

For the tour, use the [overview](../../pa/PA5-Group06/test/evidence/UC11-TC01_overview.jpg), [balances](../../pa/PA5-Group06/test/evidence/UC11-TC01_balance.jpg) and [history](../../pa/PA5-Group06/test/evidence/UC11-TC01_history.jpg) if needed. These show a separate room example.

Before presenting, open the three main scenario files below and zoom to the relevant text. If a session fails, the split differs or a step stalls for 10 seconds, switch immediately. Say “These are captures from our automated system test with a simulated Telegram service. I’ll walk through the same purchase.”

1. [Lan’s review](../../pa/PA5-Group06/system-tests/screenshots/UC05-S01_app-1-Lan.jpg) shows the split and Huy’s initial agreement. The saved-action message appears below the summary.
2. [Minh’s review](../../pa/PA5-Group06/system-tests/screenshots/UC05-S01_app-2-Minh.jpg) shows Lan and Huy agreed while Minh is still pending in the summary. The zero balance at this point is a test assertion, outside the screenshot.
3. [Group transcript](../../pa/PA5-Group06/system-tests/screenshots/UC05-S01_chat-1.jpg) shows the command and final 3/3 card. Point to the three net amounts. The test also retries Minh’s vote and checks HTTP 409 and unchanged balances.

Keep the extracted package together for offline links. These images document the system-test run at `d22bada`. A live RC run remains unverified.

## Individual oral exam · PA5 §f

Individual answers carry **40 of 100 presentation points**. Anyone can be asked about any part, including work by teammates. These are practice questions. Cover the answers and respond in your own words without help.

### Project and member contributions

Read the [project overview and five contribution summaries](pa5-project-overview.md) before practicing. It follows one expense from Telegram to settlement and links each member’s work to code, PRs and tests.

| Member | Work to explain | Concrete result to demonstrate |
| --- | --- | --- |
| Tôn | Survey, personas, Vision, feature priorities, use-case and context diagrams, SAD §§1–4, scope matrix, UC04/05 and demo | A meter discrepancy warns the reviewer. A mismatched printed total blocks submission. An edited expense invalidates other votes. |
| Nam | Interviews, wireframes, UI specifications, SAD §§5–6 assignment, weekly reports, Mini App, reminders and slides | Unsettled older expenses remain accessible. A payment link selects a transfer. Without bank details the reminder opens balances. |
| Hào | Proposal, plan revision, component diagram, storage, OCR, scheduler, unit agents and release fixes | An OCR draft can be corrected. A reported debt stops receiving outstanding-debt reminders. Simultaneous workers must avoid duplicate sends. |
| Hưng | Use-case specifications, e-wallet research, CI, test planning, execution, coverage and defect reports | UC05-S01 checks balances before and after approval and retries the final action. A failed scenario and a distinct defect are different counts. |
| Kiệt | Interview analysis, development plan, Jira coordination, ERD, text parser, meter calculations, debt algorithm and settlement | A 130 kWh difference at 5,000 VND costs 650,000 VND. A payment report leaves balances unchanged until receipt confirmation. |

### Questions everyone should be able to answer

| Topic | Examiner’s question | Short answer to check against |
| --- | --- | --- |
| Requirements | Why can’t An approve this purchase even though he lives in the room? | Only the three participants share this expense. The server checks eligibility for this purchase. Room membership alone is insufficient. |
| Requirements | What if Huy changes 300,000 to 360,000 after Lan agrees? | Lan approved the old amount. The edit clears the other votes. Each new share is 120,000. The old card must reject further actions. |
| Requirements | Does every purchase need all votes before it changes the balance? | An eligible text expense can auto-confirm after its review window. A dispute freezes it. Photo expenses require manual approval. Our demo finishes before the deadline. |
| Design | Why record the last vote and the ledger entries in one transaction? | If posting fails, the transaction rolls back. Otherwise the room could see a confirmed purchase with missing balances. |
| Design | Can TroMate always guarantee the fewest transfers? | For zero-sum inputs with up to 15 nonzero balances, `debt_engine.py` uses exact subset DP. Larger inputs use greedy matching, which can need extra transfers. |
| Code | Where does a Mini App vote change the balance? | Follow `api/mini_app.py` into `expense_service.py`, then `review`, `_review` and `_post_ledger` on confirmation. The balance service reads the resulting entries. |
| Code | How does the code split 100,000 đồng among three people without losing money? | `split_math.py` uses `divmod`. Each gets 33,333 and the participating payer takes the extra đồng. If the payer is excluded, the first listed participant takes it. |
| Testing | What proves Minh cannot post the same expense twice? | UC05-S01 checks zero at 2/3 and the expected balances at 3/3. A second request returns HTTP 409 and the balances stay unchanged. |
| Testing | If the receipt test passed, why rehearse OCR on the actual deployment? | UC03a-TC01 used supplied Gemini results. It tests the review flow. It cannot establish recognition accuracy or live response time. |
| Results | Why do 105/111 and 85/97 describe different things? | The first counts passed scenarios. The second counts features with at least one passing scenario. Several scenarios can exercise one feature. |
| Results | Why can 40 workbook failures coexist with six known system-test failures? | They come from different suites and builds. One defect can fail multiple cases. Use the separate reports below and explain one example. |

**Ten-minute mock round.** Give each person two minutes. Ask one personal question, one question outside their role and a follow-up such as “Where can you show that?” Rotate topics in later rounds until each member has covered requirements, design, code and results. Record gaps individually and retry without hints.

**Which results can we defend?** Plan for normal, boundary and error cases across the 11 use cases. PA5 requires at least three workbook cases and five automated system scenarios per implemented use case. Report each run separately.

| Evidence | What to say |
| --- | --- |
| [Test report](../../pa/PA5-Group06/test/TestReport.xlsx) · builds b0cff59 / 216d0ae | 114 workbook cases, 74 passed, 40 failed, zero blocked. Several cases can expose one defect. |
| [Unit tests](../../pa/PA5-Group06/unit-tests/report.md) · 04ae0dc | 13 agents ran 686 tests, 684 passed and two skipped. Statement, method and branch coverage were 91.6%, 96.0% and 75.9%. |
| [System tests](../../pa/PA5-Group06/system-tests/report.md) · d22bada | FastAPI, PostgreSQL and Chromium with Telegram Bot API and Gemini stand-ins. 105 of 111 passed, six known failures. Functional coverage was 85/97 (87.6%). Statement, method and branch coverage were 81.5%, 83.9% and 57.6% across all scenarios. |

Functional coverage counts mapped features. Statement coverage counts executed statements. Neither proves live Telegram connectivity. Keep the published results tied to their builds even after fixes.

## Rehearsal checklist and open items

**Preparing.** The full team has not yet rehearsed together. Actual times and individual checks are blank.

- [ ] Match the packaged deck to the selected presentation version and check the slide 14 timeline against the reported test build.
- [ ] Use the PA5 count on slides 4, 12 and 18. The PA4 workbook contains 153 cases across 15 use cases. The [PA5 workbook](../../pa/PA5-Group06/test/TestCases.xlsx) contains 114 across 11. UC12–15 account for 39 earlier cases. PA5 also removed UC09-TC02 and added UC01-TC13.
- [ ] Check the DB count against the selected build before presenting slides 12 and 18. Collection found 73 tests at `ca9ae40` and 82 across 14 files at `53340ab` and `1f3af72`. Obtain a run log before quoting execution results. Verify SCRUM-154 setup instructions.
- [ ] Attach a dated post-PR #51 system report and build ID before quoting new execution totals. Until then, keep the baseline figures on slides 13–14 separate from the fix status.
- [ ] Confirm final RC SHA/tag, deployment, demo operator, room, account aliases, devices and backup room. Record the exact successful command and run evidence.
- [ ] Prepare the preview room and unshared receipt. Check the photo, total, available scans and response time on the RC. If the live scan fails, use the labelled test capture. Keep the preview separate from the main room.
- [ ] Run the full path on that RC. Verify the zero baseline, 2/3 unchanged, 3/3 posted once and final amounts. Reset and repeat.
- [ ] Optional QR preview only if the debtor view, recipient test bank details and screen privacy have been checked. Skip it if the main flow runs late.
- [ ] Rehearse offline on the presentation laptop with networking disabled. Check projection size and switch time.
- [ ] Agree on speaker order. Time one uninterrupted run including all handoffs and demo. Record date, total, demo duration and any overrun below.
- [ ] Give each member an individual question about their contribution and a cross-topic question. No teammate prompts. Retest missed answers within a ten-minute Q&A round.
- [ ] Verify the extracted final package and link the PR and rehearsal evidence on SCRUM-166.

| Speaker | Actual talk ≥ 2:00 | Own artifact / decision | Requirements | Design | Code | Results | Solo retry needed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Tôn | — | — | — | — | — | — | — |
| Nam | — | — | — | — | — | — | — |
| Hào | — | — | — | — | — | — | — |
| Hưng | — | — | — | — | — | — | — |
| Kiệt | — | — | — | — | — | — | — |

Date — · RC — · Total — / 15:00 · Demo — · Offline switch — · Q&A — / 10:00 · Evidence —

Blank entries are unverified. The rehearsal and individual sign-offs remain open.
