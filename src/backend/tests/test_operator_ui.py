from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_operator_console_page_served_with_uc14_states(client) -> None:
    response = await client.get("/operator")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    html = response.text

    # TroMate Design System tokens (match the Mini App)
    assert "Be Vietnam Pro" in html
    assert "#1f6f68" in html
    assert "#f8f5f0" in html
    assert 'lang="vi"' in html

    # Login + session shell
    for marker in (
        'id="login-screen"',
        'id="login-form"',
        'id="login-username"',
        'id="login-password"',
        'id="pw-toggle"',
        'id="login-totp"',
        'id="login-alert"',
        'id="login-notice"',
        'id="logout-btn"',
        'id="session-box"',
        "autocomplete=\"one-time-code\"",
    ):
        assert marker in html

    # Report controls: presets, dates, grouping, compare, export
    for marker in (
        'data-preset="7"',
        'data-preset="30"',
        'data-preset="90"',
        'data-preset="custom"',
        'id="start-date"',
        'id="end-date"',
        'data-grouping="day"',
        'data-grouping="week"',
        'data-grouping="month"',
        'id="compare-toggle"',
        'id="export-csv"',
    ):
        assert marker in html

    # Report sections from the UC14 basic flow
    for marker in (
        'id="kpi-grid"',
        'id="trend-chart"',
        'id="trend-table"',
        'data-metric="active_users"',
        'data-metric="expenses_count"',
        'data-metric="image_scans"',
        'data-metric="new_rooms"',
        'id="source-breakdown"',
        'id="confirm-breakdown"',
        'id="plan-breakdown"',
        'id="heatmap"',
        'id="peak-months"',
        'id="months-note"',
        'id="refreshed-at"',
    ):
        assert marker in html

    # States: loading, error, no activity, filter error, plan confirm
    for marker in (
        'id="loading-view"',
        'id="error-card"',
        'id="retry-btn"',
        'id="empty-banner"',
        'id="filter-error"',
        'id="report"',
        'id="plan-form"',
        'id="plan-room-id"',
        'id="plan-type"',
        'id="plan-confirm"',
        'id="plan-confirm-yes"',
        'id="plan-feedback"',
        'id="toast"',
    ):
        assert marker in html

    # Talks to the existing UC14 API, not to a new backend
    for endpoint in (
        "/api/operator",
        "/login",
        "/stats?",
        "/stats/export.csv",
        "/rooms/",
        "/plan",
        "Bearer ",
        "Authorization",
    ):
        assert endpoint in html

    # Hardening: private page, escaped SVG labels, long-session expiry re-check
    assert 'name="robots" content="noindex, nofollow"' in html
    assert "const esc = " in html
    assert "TIMER_MAX_MS" in html

    # Accessibility and motion safeguards
    assert 'id="live-status"' in html
    assert "aria-live" in html
    assert "aria-pressed" in html
    assert ":focus-visible" in html
    assert "prefers-reduced-motion" in html
