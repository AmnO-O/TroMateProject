"""Turn scenario results and coverage data into ``report.md``."""

from __future__ import annotations

import json
import platform
import subprocess
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import sync_playwright

from tests.system.features import FEATURES, RELEASE_USE_CASES

TARGET = 80.0
MIN_SCENARIOS = 5
OUTCOMES = {"passed": "Passed", "known defect": "Failed (known defect)"}


def share(part: int, whole: int) -> float:
    return 100 * part / whole if whole else 0.0


def ratio(part: int, whole: int) -> str:
    return f"{share(part, whole):.1f}% ({part:,} of {whole:,})"


def table(header: Iterable[str], rows: Iterable[Iterable[Any]]) -> str:
    header = list(header)
    lines = [header, ["---"] * len(header), *rows]
    return "\n".join(
        "| " + " | ".join(str(cell).replace("|", "\\|") for cell in line) + " |" for line in lines
    )


def method_counts(files: Iterable[dict[str, Any]]) -> tuple[int, int]:
    """Count functions with a measured body, and those of which at least one line ran.

    coverage.py keeps the ``def`` line, which runs on import, out of the function's own lines.
    """

    bodies = [
        function["summary"]
        for file in files
        for name, function in file["functions"].items()
        if name and function["summary"]["num_statements"]
    ]
    return sum(body["covered_lines"] > 0 for body in bodies), len(bodies)


def by_package(files: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    groups: dict[str, dict[str, Any]] = {}
    for name, file in files.items():
        if not file["summary"]["num_statements"]:
            continue
        parts = name.split("/")
        groups.setdefault("/".join(parts[:2]) if len(parts) > 2 else "app", {})[name] = file
    return sorted(groups.items())


def feature_status(scenarios: list[dict[str, Any]]) -> dict[str, str]:
    """A feature is covered once a scenario that exercises it passes."""

    status = {}
    for feature in FEATURES:
        outcomes = {s["outcome"] for s in scenarios if feature in s["features"]}
        if "passed" not in outcomes:
            status[feature] = "defect only" if outcomes else "not tested"
        else:
            status[feature] = "covered" if outcomes == {"passed"} else "covered, open defect"
    return status


def revision() -> str:
    def git(*args: str) -> str:
        command = ["git", *args]
        return subprocess.run(
            command, cwd=Path(__file__).parent, capture_output=True, text=True, check=False
        ).stdout.strip()

    commit = git("rev-parse", "--short", "HEAD") or "unknown"
    changed = git("status", "--porcelain", "--", "../../app")
    return f"{commit}{' with uncommitted changes in app/' if changed else ''}"


def screenshot(page_file: Path, target: Path) -> str:
    """Save the coverage summary page as an image and return the Chromium version."""

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1100, "height": 900})
        page.goto(page_file.as_uri())
        page.screenshot(path=target, full_page=True)
        version = browser.version
        browser.close()
    return version


def code_coverage(measured: dict[str, Any]) -> dict[str, tuple[int, int]]:
    totals = measured["totals"]
    return {
        "Statements": (totals["covered_lines"], totals["num_statements"]),
        "Methods and functions (called at least once)": method_counts(measured["files"].values()),
        "Branches": (totals["covered_branches"], totals["num_branches"]),
    }


def write_report(output: Path, workdir: Path, *, partial: bool) -> bool:
    """Write ``report.md`` and return whether the PA5 targets are met."""

    results = json.loads((output / "scenarios.json").read_text(encoding="utf-8"))
    measured = json.loads((workdir / "coverage.json").read_text(encoding="utf-8"))
    metrics = code_coverage(measured)
    release_file = workdir / "release.json"
    release_metrics = (
        code_coverage(json.loads(release_file.read_text(encoding="utf-8")))
        if release_file.exists()
        else {}
    )
    totals, files = measured["totals"], measured["files"]
    release, extra = [], []
    for scenario in results["scenarios"]:
        in_scope = scenario["id"].split("-")[0] in RELEASE_USE_CASES
        (release if in_scope else extra).append(scenario)

    status = feature_status(release)
    covered = sum(value.startswith("covered") for value in status.values())
    clean = sum(value == "covered" for value in status.values())
    counts = Counter(scenario["id"].split("-")[0] for scenario in release)
    fewest = min(counts[use_case] for use_case in RELEASE_USE_CASES)
    statements = metrics["Statements"]
    js = results["miniapp_js_functions"].values()
    failed = [s for s in results["scenarios"] if s["outcome"] not in OUTCOMES]
    checks = [
        (f"At least {MIN_SCENARIOS} scenarios per implemented use case",
         f"fewest: {fewest}", fewest >= MIN_SCENARIOS),
        (f"Functional coverage ≥ {TARGET:.0f}%",
         ratio(covered, len(FEATURES)), share(covered, len(FEATURES)) >= TARGET),
        (f"Statement coverage ≥ {TARGET:.0f}%, all scenarios",
         ratio(*statements), share(*statements) >= TARGET),
        ("No unexpected failure", f"{len(failed)} failed", not failed),
    ]  # fmt: skip
    release_share = share(*release_metrics.get("Statements", (0, 1)))
    if share(*statements) < TARGET:
        target_note = "The statement target is not met."
    elif release_share < TARGET:
        target_note = "The statement target is met only with the deferred scenarios included."
    else:
        target_note = "The statement target is met with and without the deferred scenarios."
    chromium = screenshot(output / "coverage-html" / "index.html", output / "coverage.png")

    def outcome(scenario: dict[str, Any]) -> str:
        return OUTCOMES.get(scenario["outcome"], f"**{scenario['outcome'].capitalize()}**")

    def scenario_rows(scenarios: list[dict[str, Any]]) -> list[list[str]]:
        return [
            [s["id"], s["path"], s["title"], ", ".join(s["features"]) or "–", s["baseline"] or "–",
             f"`{s['test']}`", outcome(s)]
            for s in scenarios
        ]  # fmt: skip

    def tested_by(feature: str) -> str:
        return ", ".join(s["id"] for s in release if feature in s["features"]) or "–"

    def package_row(name: str, group: dict[str, Any]) -> list[str]:
        summaries = [file["summary"] for file in group.values()]
        return [
            f"`{name}`",
            ratio(
                sum(s["covered_lines"] for s in summaries),
                sum(s["num_statements"] for s in summaries),
            ),
            ratio(*method_counts(group.values())),
            ratio(
                sum(s["covered_branches"] for s in summaries),
                sum(s["num_branches"] for s in summaries),
            ),
        ]

    header = ["ID", "Path", "Scenario", "Features", "Automates PA4 case", "Test", "Result"]
    passed = sum(s["outcome"] == "passed" for s in results["scenarios"])
    defects = [s for s in results["scenarios"] if s["outcome"] == "known defect"]
    versions = (
        f"Python {platform.python_version()}, coverage.py {measured['meta']['version']}, "
        f"Chromium {chromium}, httpx {httpx.__version__}"
    )
    sections = [
        "# PA5 system test results" + (" (partial run)" if partial else ""),
        f"Generated by `python -m tests.system` on {measured['meta']['timestamp'][:16]} from "
        f"revision {revision()} ({versions}). Unit tests are not included.",
        table(
            ["Target", "Result", "Met"],
            [(target, result, "Yes" if met else "**No**") for target, result, met in checks],
        ),
        f"{len(results['scenarios'])} scenarios ran: {passed} passed, {len(defects)} failed on "
        f"known defects and {len(failed)} failed unexpectedly.",
        "The application runs as its own process with a real PostgreSQL database and is used "
        "through its Telegram webhook, its HTTP API and the Mini App page in Chromium. Local "
        "stand-ins replace the Telegram Bot API and Gemini. Time-based rules keep their "
        "production durations; scenarios move the stored timestamps.",
        "## Code coverage",
        "Measured inside the running application over all of `app/`, with no module left out. "
        f"coverage.py excludes {totals['excluded_lines']} lines: type-checking imports, and "
        "abstract or empty (`...`) method bodies.",
        table(
            ["Metric", "All scenarios", "Release scenarios only"],
            [
                (name, ratio(*value), ratio(*release_metrics.get(name, (0, value[1]))))
                for name, value in metrics.items()
            ],
        ),
        "`app/` also contains the code of the deferred use cases UC12–UC15, which only the "
        "scenarios under “Deferred functions” exercise. The release scenarios alone are therefore "
        "measured against code outside their scope. " + target_note,
        "By package, all scenarios:",
        table(
            ["Package", "Statements", "Methods", "Branches"],
            [package_row(name, group) for name, group in by_package(files)],
        ),
        "The Mini App page is JavaScript, so the figures above exclude it. Chromium reported "
        f"{ratio(sum(n > 0 for n in js), len(js))} of its functions as called; functions nested "
        "in ones that never ran may be missing from that total.",
        "Exports: `coverage.txt` (per file), `coverage.xml`, `coverage-html/` (not kept in Git).",
        "![Coverage summary](coverage.png)",
        "## Functional coverage",
        f"{covered} of {len(FEATURES)} release features have a passing scenario: "
        f"{covered} ÷ {len(FEATURES)} × 100 = {share(covered, len(FEATURES)):.1f}%. "
        f"Without the features that also have an open defect it is {ratio(clean, len(FEATURES))}. "
        "The features are the functions in rows R1–R6 and S1–S12 of the release scope matrix, "
        "including untested ones.",
        table(
            ["Feature", "Use case", "Function", "Status", "Scenarios"],
            [(f, uc, text, status[f], tested_by(f)) for f, (uc, text) in FEATURES.items()],
        ),
        "## Known defects",
        table(["Scenario", "Defect"], [(s["id"], s["note"]) for s in defects])
        if defects
        else "None.",
        "A scenario stops at its defect, so its result is Failed. Functions that the release does "
        "not offer at all are listed as “not tested” under functional coverage instead.",
        "## Scenarios",
        "`screenshots/` holds the final state of each scenario: the Mini App pages and the chat "
        "as the Bot API stand-in recorded it.",
        *(
            f"### {use_case} ({counts[use_case]})\n\n"
            + table(
                header,
                scenario_rows([s for s in release if s["id"].startswith(f"{use_case}-")]),
            )
            for use_case in RELEASE_USE_CASES
        ),
        f"### Deferred functions ({len(extra)})",
        "UC12–UC15 and membership changes are not in the PA5 release scope, but their code runs in "
        "the application. These scenarios count for code coverage only.",
        table(header, scenario_rows(extra)),
    ]
    (output / "report.md").write_text("\n\n".join(sections) + "\n", encoding="utf-8")
    return all(met for _, _, met in checks)
