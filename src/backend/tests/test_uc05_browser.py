"""Exercise the shipped Mini App HTML in Chromium with deterministic API responses."""

from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

HTML = Path(__file__).resolve().parents[1] / "app" / "web" / "miniapp.html"
LINK = "expense_00000000000000000000000000000101_-100_1_review"


def review(status="PENDING", role="creator", version=1):
    active = status in {"PENDING", "DISPUTED"}
    return dict(
        description="Mua đồ chợ",
        category_name="Groceries",
        total_amount=300000,
        payer_name="Huy",
        payer_id="huy",
        payer_decision="AGREE",
        category_id="food",
        status=status,
        version=version,
        last_change="Tổng tiền đã thay đổi" if version > 1 else "",
        splits=[dict(display_name="Lan", share_amount=150000, decision="PENDING")],
        shares={"huy": 150000, "lan": 150000},
        ratios={},
        split_type="EQUAL",
        members={"huy": "Huy", "lan": "Lan"},
        categories={"food": "Groceries"},
        rejection="Lan: Sai số tiền" if status == "DISPUTED" else None,
        review_deadline=None,
        can_edit=active and role == "creator",
        can_cancel=active and role == "creator",
        can_vote=status == "PENDING" and role == "participant",
        can_add_reason=status == "DISPUTED" and role == "participant",
    )


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def screen(browser):
    context = browser.new_context()
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.route("https://telegram.org/**", lambda route: route.fulfill(body=""))
    page.add_init_script("""window.Telegram = {WebApp: {initData: 'browser-test',
        ready() {}, expand() {}, openTelegramLink(url) {window.openedLink = url;}}};""")
    state = dict(view=review(), requests=[], conflict=False, link=LINK)

    def api(route):
        payload = route.request.post_data_json
        if route.request.url.endswith("/session"):
            route.fulfill(json={"start_param": state["link"], "bot_username": "test_bot"})
            return
        state["requests"].append(payload)
        if payload["action"] != "refresh" and state["conflict"]:
            state["conflict"] = False
            route.fulfill(status=409, json={"detail": "Khoản chi đã thay đổi."})
        else:
            route.fulfill(json=state["view"])

    page.route("http://miniapp.test/api/miniapp/**", api)
    page.route(
        "http://miniapp.test/miniapp",
        lambda route: route.fulfill(
            body=HTML.read_text(encoding="utf-8"), content_type="text/html"
        ),
    )

    def open_screen(view=None, intent="review"):
        state["view"] = view or review()
        state["link"] = LINK.removesuffix("review") + intent
        page.goto("http://miniapp.test/miniapp")
        expect(page.locator("#expense-summary")).to_contain_text("Groceries")
        return page, state

    yield open_screen
    context.close()
    assert not errors


@pytest.mark.parametrize("status", ["PENDING", "DISPUTED", "CONFIRMED", "CANCELLED"])
@pytest.mark.parametrize("role", ["creator", "participant", "observer"])
def test_review_actions_follow_role_and_status(screen, status, role):
    page, state = screen(review(status, role))
    expected = []
    if status in {"PENDING", "DISPUTED"} and role == "creator":
        expected = ["Chỉnh sửa", "Hủy khoản chi"]
    elif status == "PENDING" and role == "participant":
        expected = ["Đồng ý", "Từ chối"]
    elif status == "DISPUTED" and role == "participant":
        expected = ["Thêm lý do"]
    assert page.locator("#expense-actions button").all_text_contents() == expected
    expect(page.locator("#expense-submit")).to_be_hidden()
    if not expected:
        expect(page.locator("#expense-feedback")).to_have_text("Chỉ xem.")
    if status == "DISPUTED" and role == "participant":
        expect(page.locator("#expense-summary")).to_contain_text("Chỉ người tạo")
    assert [r["action"] for r in state["requests"]] == ["refresh"]


@pytest.mark.parametrize(
    "action,label",
    [
        ("agree", "Đồng ý"),
        ("reject", "Từ chối"),
        ("addreason", "Thêm lý do"),
        ("edit", "Chỉnh sửa"),
        ("cancel", "Hủy khoản chi"),
    ],
)
def test_review_link_submits_selected_action(screen, action, label):
    role = "creator" if action in {"edit", "cancel"} else "participant"
    status = "DISPUTED" if action == "addreason" else "PENDING"
    page, state = screen(review(status, role))
    page.locator("#expense-actions").get_by_role("button", name=label, exact=True).click()
    if action in {"reject", "addreason"}:
        page.locator("#expense-submit").click()
        assert len(state["requests"]) == 1  # Required reason prevents submission.
        page.locator("#expense-reason").select_option("OTHER")
        page.locator("#expense-submit").click()
        assert len(state["requests"]) == 1  # Other also requires a note.
        page.locator("#expense-note").fill("Tôi chỉ lấy 50k")
    if action != "agree":
        expect(page.locator("#expense-form")).to_be_visible()
        page.locator("#expense-submit").click()
    expect(page.locator("#expense-feedback")).to_contain_text("Đã lưu")
    payload = state["requests"][-1]
    assert payload["action"] == action and payload["version"] == 1
    if action == "edit":
        assert payload["edit"]["payer_id"] == "huy"
        assert payload["edit"]["shares"] == {"huy": 150000, "lan": 150000}
    if action in {"reject", "addreason"}:
        assert payload["reason"] == "OTHER" and payload["note"] == "Tôi chỉ lấy 50k"


def test_conflict_reopens_edit_without_duplicate_rows_or_disabled_submit(screen):
    page, state = screen(intent="edit")
    expect(page.locator("#expense-form")).to_be_visible()
    state["conflict"] = True
    page.locator("#expense-submit").click()
    expect(page.locator("#expense-submit")).to_be_enabled()
    expect(page.locator("#expense-form")).to_be_visible()
    assert page.locator("#expense-category option").count() == 1
    assert page.locator("#expense-splits label").count() == 2
    page.locator("#expense-submit").click()
    expect(page.locator("#expense-feedback")).to_contain_text("Đã lưu")


def test_conflict_removes_old_reject_form_and_opens_current_actions(screen):
    page, state = screen(review(role="participant"))
    page.get_by_role("button", name="Từ chối", exact=True).click()
    page.locator("#expense-reason").select_option("OTHER")
    page.locator("#expense-note").fill("Old note")
    state["conflict"] = True
    page.locator("#expense-submit").click()
    expect(page.locator("#expense-actions button")).to_have_count(2)
    expect(page.locator("#reject-fields")).to_be_hidden()
    expect(page.locator("#expense-submit")).to_be_hidden()
    page.get_by_role("button", name="Đồng ý", exact=True).click()
    expect(page.locator("#expense-feedback")).to_contain_text("Đã lưu")
    assert state["requests"][-1] == {"action": "agree", "version": 1}


def test_stale_link_shows_latest_revision_without_recording_a_vote(screen):
    page, state = screen(review(role="participant", version=2))
    expect(page.locator("#expense-feedback")).to_contain_text("Khoản chi đã thay đổi")
    expect(page.locator("#expense-changes")).to_contain_text("Tổng tiền")
    page.get_by_role("button", name="Đồng ý", exact=True).click()
    assert page.evaluate("window.openedLink").endswith("_2_agree")
    assert [r["action"] for r in state["requests"]] == ["refresh"]


@pytest.mark.parametrize("status", ["DISPUTED", "CONFIRMED", "CANCELLED"])
def test_conflict_refreshes_permissions_and_clears_obsolete_fields(screen, status):
    page, state = screen(review(role="participant"))
    page.get_by_role("button", name="Từ chối", exact=True).click()
    page.locator("#expense-reason").select_option("OTHER")
    page.locator("#expense-note").fill("Old note")
    state["view"] = review(status, "participant", version=2)
    state["conflict"] = True
    page.locator("#expense-submit").click()
    expect(page.locator("#expense-feedback")).to_contain_text("Khoản chi đã thay đổi")
    expect(page.locator("#expense-form")).to_be_hidden()
    expect(page.locator("#expense-submit")).to_be_hidden()
    assert page.locator("#expense-note").input_value() == ""
    expected = ["Thêm lý do"] if status == "DISPUTED" else []
    assert page.locator("#expense-actions button").all_text_contents() == expected
    assert [r["action"] for r in state["requests"]] == ["refresh", "reject", "refresh"]


def test_saved_vote_redraws_the_screen(screen):
    page, state = screen(review(role="participant"))
    lan = page.locator("#expense-summary li").filter(has_text="Lan")
    expect(lan).to_have_text("Lan150.000đChờ duyệt")
    state["view"] = review("DISPUTED", "participant", version=2)
    state["view"]["splits"][0]["decision"] = "REJECT"
    page.get_by_role("button", name="Đồng ý", exact=True).click()
    expect(page.locator("#expense-feedback")).to_contain_text("Đã lưu")
    expect(lan).to_contain_text("Đã từ chối")
    expect(page.locator("#expense-summary .error-card")).to_contain_text("Lan: Sai số tiền")


@pytest.mark.parametrize(
    "seconds,text",
    [
        (2 * 86400, "2 ngày"),
        (172778, "1 ngày 23 giờ"),
        (5 * 3600 + 60, "5 giờ 1 phút"),
        (3600, "1 giờ"),
        (61, "1 phút 1 giây"),
        (9, "9 giây"),
    ],
)
def test_remaining_time_is_readable(screen, seconds, text):
    page, _ = screen()
    assert page.evaluate(f"formatRemaining({seconds})") == text
