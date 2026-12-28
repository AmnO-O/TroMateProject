"""The unit-testing agents: one per main component, with the modules it covers and its tests.

``python -m tests.unit`` runs each agent on its own and reports its results. ``normal``,
``boundary`` and ``error`` name one representative test of each kind; the agents have many more.
``tests/test_unit_agents.py`` fails when a test file or an app module belongs to no agent;
only ``BROWSER_TESTS`` are left out.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]

# Needs Chromium, so plain pytest runs it and the unit agents do not.
BROWSER_TESTS = ("test_uc05_browser.py",)


@dataclass(frozen=True, slots=True)
class Agent:
    name: str
    layer: str
    component: str
    modules: tuple[str, ...]  # files, or globs relative to app/
    tests: tuple[str, ...]  # files in tests/
    normal: str
    boundary: str
    error: str

    def module_files(self) -> set[str]:
        return {
            path.relative_to(BACKEND_DIR).as_posix()
            for pattern in self.modules
            for path in (BACKEND_DIR / "app").glob(pattern)
        }

    def examples(self) -> dict[str, str]:
        return {"Normal": self.normal, "Boundary": self.boundary, "Error": self.error}


AGENTS = (
    Agent(
        "expense-parsing",
        "Service, adapter",
        "Text extraction, VND amounts and split arithmetic (UC01, UC03b)",
        (
            "adapters/ai_extraction.py",
            "adapters/vnd_parser.py",
            "services/allocation.py",
            "services/expense_parser.py",
            "services/split_math.py",
        ),
        ("test_ai_extraction.py", "test_expense_parser.py", "test_split_math.py"),
        normal="test_gemini_answer_is_normalized",
        boundary="test_equal_split_gives_the_remainder_to_the_payer_or_the_first",
        error="test_gemini_fallback_on_timeout_and_malformed_payload",
    ),
    Agent(
        "image-reading",
        "Adapter",
        "Receipt, invoice and meter OCR, and image storage (UC03a, UC04)",
        ("adapters/image_ocr.py", "adapters/image_store.py", "adapters/paddle_fallback.py"),
        ("test_image_ocr.py", "test_image_store.py"),
        normal="test_gemini_receipt_extraction_and_downscaling",
        boundary="test_mime_and_size_validation_and_build_object_key",
        error="test_both_gemini_and_paddle_unavailable_returns_graceful_manual_fallback",
    ),
    Agent(
        "expense-review",
        "Service",
        "Logging, reviewing and auto-confirming expenses (UC01, UC05, UC06)",
        ("services/expense_service.py",),
        ("test_expense_service.py", "test_uc01_v3_integration.py"),
        normal="test_last_agreement_confirms_and_posts_a_balanced_ledger_once",
        boundary="test_description_of_500_characters_is_accepted",
        error="test_stale_unknown_and_concurrent_votes_are_refused",
    ),
    Agent(
        "bills-and-drafts",
        "Service, API route",
        "Receipt drafts, utility bills, landlord invoices and history (UC03a, UC04, UC11)",
        ("api/bills.py", "services/bill_and_draft_service.py", "services/invoice.py"),
        ("test_bills_drafts.py", "test_uc03a_photo.py", "test_uc04_invoice.py"),
        normal="test_caption_sets_people_and_receipt_sets_total",
        boundary="test_receipt_scan_quota_and_rate_limit",
        error="test_failed_scan_cannot_become_a_draft",
    ),
    Agent(
        "balance",
        "Service",
        "Room balances and debt simplification (UC07, UC11)",
        ("services/balance_service.py", "services/debt_engine.py"),
        ("test_balance_service.py", "test_debt_engine.py"),
        normal="test_balances_are_sorted_and_settled_by_the_suggested_transfers",
        boundary="test_history_limit_is_clamped",
        error="test_unknown_room_and_outsider_get_no_balances",
    ),
    Agent(
        "settlement",
        "Service, API route, adapter",
        "Payments, bank accounts and VietQR (UC08, UC09)",
        ("adapters/vietqr.py", "api/settlement.py", "services/settlement_service.py"),
        ("test_settlement.py", "test_vietqr.py"),
        normal="test_confirm_received_writes_ledger_and_clears_debt_since",
        boundary="test_verify_vietqr_crc_detects_tampering_and_malformed_inputs",
        error="test_permission_and_validation_guards",
    ),
    Agent(
        "rooms-and-voting",
        "Service, API route",
        "Members, categories and the auto-confirmation window (UC12, UC13, UC15)",
        (
            "api/rooms.py",
            "services/durations.py",
            "services/room_service.py",
            "services/room_settings_service.py",
        ),
        ("test_room_service.py", "test_rooms_voting.py"),
        normal="test_first_member_creates_the_room_and_becomes_room_rep",
        boundary="test_uc12_max_20_active_custom_categories",
        error="test_registration_race_is_retried_once",
    ),
    Agent(
        "scheduler",
        "Service",
        "Auto-confirmation sweeps and reminders (UC06, UC08, UC10)",
        ("services/scheduler_service.py",),
        ("test_scheduler.py", "test_scheduler_jobs.py"),
        normal="test_uc10_debt_reminders_24h_48h_and_cancel_on_payment",
        boundary="test_auto_confirm_job_waits_for_the_deadline",
        error="test_generic_scheduled_jobs_dispute_reminder_dedup_and_retry",
    ),
    Agent(
        "operator",
        "Service, API route",
        "Operator sign-in and usage statistics (UC14)",
        ("api/operator.py", "core/operator_auth.py", "services/operator_service.py"),
        ("test_operator.py", "test_operator_ui.py"),
        normal="test_service_create_and_login_af01",
        boundary="test_totp_rfc6238_test_vectors_and_drift",
        error="test_operator_token_create_verify_tamper_and_expiry",
    ),
    Agent(
        "http-api",
        "API route",
        "Mini App API, webhook, session validation and application wiring (UC05, UC11)",
        (
            "main.py",
            "api/health.py",
            "api/mini_app.py",
            "api/miniapp_deps.py",
            "api/webhook.py",
            "core/init_data.py",
        ),
        (
            "test_init_data.py",
            "test_miniapp_api.py",
            "test_miniapp_ui.py",
            "test_pr37_wiring.py",
            "test_uc05_review_flow.py",
            "test_webhook.py",
        ),
        normal="test_balance_returns_live_room_balances",
        boundary="test_empty_and_oversized_init_data_are_rejected",
        error="test_tampered_session_is_rejected",
    ),
    Agent(
        "telegram-bot",
        "Controller",
        "Telegram commands, buttons, cards and notices in the three bot engines",
        ("bots/*.py",),
        (
            "test_adapter_dispatch.py",
            "test_adapters.py",
            "test_aiogram_webhook_handoff.py",
            "test_balance_text.py",
            "test_bot_adapters.py",
            "test_bot_wiring_e2e.py",
            "test_uc01_new_command.py",
        ),
        normal="test_new_command_creates_pending_expense_and_inline_card",
        boundary="test_new_revision_replaces_the_card_and_tags_everyone",
        error="test_startup_continues_when_telegram_refuses_the_setup",
    ),
    Agent(
        "data-access",
        "Data access",
        "Repositories, models, transactions and the database engine",
        ("db/**/*.py", "repositories/*.py"),
        (
            "test_db_models.py",
            "test_db_session.py",
            "test_repositories.py",
            "test_unit_of_work.py",
        ),
        normal="test_ledger_append_many_and_net_balances",
        boundary="test_ledger_period_includes_the_start_and_excludes_the_end",
        error="test_error_rolls_back_and_reaches_the_caller",
    ),
    Agent(
        "shared-utilities",
        "Utility",
        "Settings, durations, logging and domain errors",
        ("core/config.py", "core/logging.py", "services/errors.py"),
        (
            "test_db_test_safety.py",
            "test_duration_settings.py",
            "test_logging.py",
            "test_unit_agents.py",
        ),
        normal="test_values_from_environment_variables",
        boundary="test_validate_review_window_production_limits",
        error="test_production_refuses_non_production_duration",
    ),
)
