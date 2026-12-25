"""UC03b Interpret Expense Details and Determine Split."""

from __future__ import annotations

from playwright.sync_api import Page, expect

from tests.system.features import known_defect, scenario, specified


@scenario("UC03b-S01", "boundary", "R2.1", baseline="UC03b-TC02")
def test_remainder_goes_to_payer(system):
    """100,000 VND among three people: the payer Huy takes the odd 1 VND."""

    room = system.room()
    expense = room["Huy"].log("Đổ xăng 100k cho Lan, Minh và tôi")
    assert expense.shares == {"Lan": 33_333, "Minh": 33_333, "Huy": 33_334}


@scenario("UC03b-S02", "boundary", "S12.1", baseline="UC03b-TC03")
def test_remainder_without_payer(system):
    """101 VND for Zed then An, paid by Minh: Zed takes the odd 1 VND and the order is kept."""

    room = system.room("Minh", "An", "Zed")
    draft = room["Minh"].ask("/new Mua kẹo 101đ cho Zed và An")
    assert draft.text.index("Zed: 51đ") < draft.text.index("An: 50đ")
    assert "Minh: " not in draft.text.split("Chi tiết chia tiền")[1]
    expense = room["Minh"].share(draft)
    card = expense.wait_card("Trạng thái")
    assert card.text.index("Zed: 51đ") < card.text.index("An: 50đ")
    assert expense.shares == {"Zed": 51, "An": 50}


@scenario("UC03b-S03", "normal", "R2.2", baseline="UC03b-TC10")
def test_exact_amounts(system):
    """Huy writes everyone's exact share in the message."""

    room = system.room()
    expense = room["Huy"].log("Mua đồ chợ 300k: Huy 150k, Lan 100k, Minh 50k")
    expense.wait_card("Cách chia: Theo số tiền")
    assert expense.shares == {"Huy": 150_000, "Lan": 100_000, "Minh": 50_000}


@scenario("UC03b-S04", "boundary", "R2.3", baseline="UC03b-TC11, UC03b-TC12")
def test_shares_must_match_total(system):
    """Shares that are 1 VND short, or zero, are refused; a matching split is accepted."""

    room = system.room()
    huy = room["Huy"]
    short = huy.ask("/new Mua đồ chợ 300000đ: Huy 150000đ, Lan 100000đ, Minh 49999đ")
    assert "299,999đ" in short.text and "không khớp tổng tiền (300,000đ)" in short.text
    zero = huy.ask("/new Mua đồ chợ 300000đ: Huy 200000đ, Lan 100000đ, Minh 0đ")
    assert "phải lớn hơn 0đ" in zero.text
    assert room.expenses() == []
    huy.log("Mua đồ chợ 300000đ: Huy 150000đ, Lan 100000đ, Minh 50000đ")


@scenario("UC03b-S05", "normal", "R2.4", baseline="UC03b-TC04")
def test_amount_formats(system):
    """Common Vietnamese ways to write an amount give the right total."""

    lan = system.room()["Lan"]
    for text, total in (
        ("Mua nồi 150k", "150,000đ"),
        ("Tiền mạng 1tr2", "1,200,000đ"),
        ("Mua quạt 1,2 triệu", "1,200,000đ"),
        ("Mua gạo 300 ngàn", "300,000đ"),
        ("Mua tủ lạnh cũ 2 củ", "2,000,000đ"),
        ("Mua bàn 450.000đ", "450,000đ"),
    ):
        assert f"Tổng tiền: {total}" in lan.ask(f"/new {text}").text, text


@scenario("UC03b-S06", "alternative", "R2.5", "R4.3", baseline="UC03b-TC07")
def test_categories(system):
    """Known words map to a category, others to Other; utilities need manual approval."""

    lan = system.room()["Lan"]
    for text, category in (
        ("Chi linh tinh 50k cho Huy và tôi", "Other"),
        ("Ăn phở 120k", "Food & Drinks"),
        ("Tiền wifi 200k", "Internet"),
        ("Mua giấy 40k", "Household Supplies"),
    ):
        assert f"Danh mục: {category}" in lan.ask(f"/new {text}").text, text
    bill = lan.ask("/new Tiền điện 650k cho cả phòng")
    assert "Danh mục: Utilities" in bill.text
    assert "luôn cần duyệt thủ công" in bill.text


@scenario("UC03b-S07", "error", "R2.6", baseline="UC03b-TC09")
def test_unknown_people(system):
    """An unknown participant and another member as payer are refused with an explanation."""

    room = system.room()
    unknown = room["Huy"].ask("/new Mua trà sữa 90k cho Tuấn và tôi")
    assert 'Không tìm thấy thành viên "Tuấn"' in unknown.text
    payer = room["Huy"].ask("/new Lan trả 200k tiền ăn tối cho Lan, Minh và tôi")
    assert "nhờ Lan tự nhập khoản chi này" in payer.text
    assert room.expenses() == []


@scenario("UC03b-S08", "alternative", "R2.7")
def test_gemini_and_fallback(system):
    """Gemini interprets a free-form message; when it fails the built-in parser takes over."""

    room = system.room()
    text = "hôm qua tao với Lan cắt tóc hết hai trăm nghìn"
    system.telegram.script_text(
        text,
        {
            "is_expense": True,
            "raw_amount": "200k",
            "description": "Cắt tóc",
            "payer_hint": "sender",
            "participant_hints": ["tao", "Lan"],
            "split_type": "EQUAL",
            "custom_splits": {},
            "category_hint": "Other",
        },
    )
    draft = room["Huy"].ask(f"/new {text}")
    for part in ("Cắt tóc", "200,000đ", "Huy: 100,000đ", "Lan: 100,000đ"):
        assert part in draft.text
    # The next message is not scripted, so Gemini answers 503.
    assert "Tổng tiền: 90,000đ" in room["Huy"].ask("/new Cắt tóc 90k").text


def set_shares(page: Page, mode: str, **shares: str) -> None:
    page.select_option("#expense-mode", mode)
    for name, share in shares.items():
        row = page.locator("#expense-splits label").filter(has=page.get_by_label(name, exact=True))
        row.locator("input[type=number]").fill(share)


@scenario("UC03b-S09", "boundary", "R2.8", "R2.3", baseline="UC03b-TC13, UC03b-TC14")
def test_percentages(system, ui):
    """50% + 30% + 19% is refused with the missing 1%; with 20% the shares are accepted."""

    room = system.room()
    expense = room["Huy"].log("Mua đồ chợ 300k cho Lan, Minh và tôi")
    page = ui.open(room["Huy"], expense.link())
    page.click("text=Chỉnh sửa")
    set_shares(page, "CUSTOM_RATIO", Huy="50", Lan="30", Minh="19")
    expect(page.locator("#expense-feedback")).to_have_text("Còn thiếu 1%")
    expect(page.locator("#expense-submit")).to_be_disabled()
    set_shares(page, "CUSTOM_RATIO", Minh="20")
    page.click("#expense-submit")
    expect(page.locator("#expense-feedback")).to_contain_text("Đã lưu")
    assert expense.shares == {"Huy": 150_000, "Lan": 90_000, "Minh": 60_000}


@scenario("UC03b-S10", "boundary", "R2.8", baseline="UC03b-TC15")
@known_defect("SYS-DEF-01", "Percentage shares round half up, so the payer loses the remainder")
def test_percentage_remainder(system, ui):
    """50% each of 10,001 VND: the payer Huy takes the odd 1 VND (BR05)."""

    room = system.room()
    expense = room["Huy"].log("Mua bánh 10001 đồng cho Lan và tôi")
    page = ui.open(room["Huy"], expense.link())
    page.click("text=Chỉnh sửa")
    set_shares(page, "CUSTOM_RATIO", Huy="50", Lan="50")
    page.click("#expense-submit")
    expect(page.locator("#expense-feedback")).to_contain_text("Đã lưu")
    assert sum(expense.shares.values()) == 10_001
    with specified():
        assert expense.shares == {"Huy": 5_001, "Lan": 5_000}


@scenario("UC03b-S11", "alternative", "R2.2", baseline="UC03b-TC10")
def test_exact_amounts_in_mini_app(system, ui):
    """Huy switches an equal split to exact amounts; the form accepts only a matching total."""

    room = system.room()
    expense = room["Huy"].log("Mua đồ chợ 300k cho Lan, Minh và tôi")
    page = ui.open(room["Huy"], expense.link())
    page.click("text=Chỉnh sửa")
    set_shares(page, "CUSTOM_AMOUNT", Huy="150000", Lan="100000", Minh="40000")
    expect(page.locator("#expense-feedback")).to_contain_text("Còn thiếu +10.000đ")
    expect(page.locator("#expense-submit")).to_be_disabled()
    set_shares(page, "CUSTOM_AMOUNT", Minh="50000")
    page.click("#expense-submit")
    expect(page.locator("#expense-feedback")).to_contain_text("Đã lưu")
    assert expense.shares == {"Huy": 150_000, "Lan": 100_000, "Minh": 50_000}
