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
