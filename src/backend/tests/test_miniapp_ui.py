from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_miniapp_serves_uc11_dashboard_and_design_tokens(client) -> None:
    response = await client.get("/miniapp")
    assert response.status_code == 200
    html = response.text

    # TroMate Design System tokens (Figma alignment)
    assert "Be Vietnam Pro" in html
    assert "#1f6f68" in html
    assert "#f8f5f0" in html

    # UC11 screens, filters, states & preserved UC05 review screen
    assert 'data-tab="overview"' in html
    assert 'data-tab="balance"' in html
    assert 'data-tab="history"' in html
    assert 'id="period-card"' in html
    assert 'id="period-total"' in html
    assert 'id="category-chips"' in html
    assert 'id="recent-expenses"' in html
    assert 'id="new-expense-btn"' in html
    assert 'id="filter-search"' in html
    assert 'id="filter-category"' in html
    assert 'id="filter-payer"' in html
    assert 'id="filter-mine"' in html
    assert 'id="range-pills"' in html
    assert 'id="history-cap-banner"' in html
    assert 'id="modal-review-btn"' in html
    assert 'id="loading-view"' in html
    assert 'id="empty-room-card"' in html
    assert 'id="error-card"' in html
    assert 'id="expense-modal"' in html
    assert 'id="expense-screen"' in html
    assert 'id="new-expense-modal"' in html
    assert 'startsWith("pay_")' in html
    assert "/api/miniapp/ledger" in html
    assert ":focus-visible" in html


@pytest.mark.asyncio
async def test_miniapp_serves_room_settings_screen_uc12_uc13_uc15_br09_br12(client) -> None:
    response = await client.get("/miniapp")
    assert response.status_code == 200
    html = response.text

    # Entry point + sub-screen shell (opened from the overview tab or a settings_ deep link)
    for marker in (
        'id="open-settings"',
        'id="settings-screen"',
        'id="settings-back"',
        'id="settings-title"',
        'id="settings-left"',
        'id="settings-left-done"',
        'startsWith("settings_")',
    ):
        assert marker in html

    # Window card: current window, UC13 vote, UC15 change request, first-vote opener
    for marker in (
        'id="window-card"',
        'id="window-chip"',
        'id="window-current"',
        'id="window-vote"',
        'id="window-change"',
        'id="window-rep-open"',
        'id="window-feedback"',
    ):
        assert marker in html

    # UC12 category management + BR09/BR12 member management
    for marker in (
        'id="category-manage-card"',
        'id="category-manage-list"',
        'id="category-add-form"',
        'id="category-add-name"',
        'id="category-feedback"',
        'id="member-card"',
        'id="member-list"',
        'id="rep-transfer"',
        'id="leave-room"',
        'id="member-feedback"',
    ):
        assert marker in html

    # Uses only the existing room settings API
    for endpoint in (
        '"/rooms/current"',
        '"/categories"',
        '"/bills/meter-scan"',
        "/window-vote/open",
        "/window-vote/proposals",
        "/window-vote/ballots/",
        "/window-change-request",
        "/room/transfer-rep",
        "/room/leave",
    ):
        assert endpoint in html

    # The bot /window button opens the settings screen directly: settings_<chat_id>.
    from types import SimpleNamespace

    from app.api import miniapp_deps

    session = SimpleNamespace(chat=None, start_param="settings_-100777")
    assert miniapp_deps.extract_room_chat_id(session) == -100777  # type: ignore[arg-type]
