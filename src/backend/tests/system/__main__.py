"""Run every system scenario with coverage and write the evidence for the PA5 test report.

    uv run --all-extras --group system python -m tests.system [--output DIR] [pytest options]

Earlier results in ``DIR`` (default ``system-test-results``) are replaced. It receives
``report.md``, the scenario results, screenshots and coverage exports. The exit code is 0 only if
no scenario failed unexpectedly and, in a run without pytest options, the PA5 targets were met.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from tests.system.report import write_report

SYSTEM_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SYSTEM_DIR.parents[1]
OUTPUT_FILES = (
    "coverage.png", "coverage.txt", "coverage.xml", "pytest.txt", "report.md", "scenarios.json",
)  # fmt: skip


def coverage(data_file: Path, command: str, *args: object) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "coverage", command, f"--rcfile={SYSTEM_DIR / 'coveragerc'}",
         f"--data-file={data_file}", *map(str, args)],
        cwd=BACKEND_DIR, check=True, stdout=subprocess.PIPE, text=True,
    )  # fmt: skip
    return result.stdout


def prepare(output: Path) -> None:
    """Delete the files of an earlier run, and refuse a directory that no run created."""

    marker = output / ".system-tests"
    if output.exists() and any(output.iterdir()) and not marker.exists():
        sys.exit(f"{output} is not empty and holds no earlier system test results")
    output.mkdir(parents=True, exist_ok=True)
    marker.touch()
    for name in OUTPUT_FILES:
        (output / name).unlink(missing_ok=True)
    for name in ("coverage-html", "screenshots"):
        shutil.rmtree(output / name, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.system", description=__doc__)
    parser.add_argument("--output", type=Path, default=BACKEND_DIR / "system-test-results")
    options, pytest_args = parser.parse_known_args()
    output = options.output.resolve()
    prepare(output)

    with tempfile.TemporaryDirectory(prefix="tromate-system-") as name:
        workdir = Path(name)
        command = [sys.executable, "-m", "pytest", "-v", "--no-header", "--tb=short"]
        environment = {"SYSTEM_TEST_OUTPUT": str(output), "SYSTEM_TEST_WORKDIR": name}
        with (output / "pytest.txt").open("w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [*command, *pytest_args, str(SYSTEM_DIR.relative_to(BACKEND_DIR))],
                cwd=BACKEND_DIR, env=os.environ | environment,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            )  # fmt: skip
            for line in process.stdout:
                print(line, end="", flush=True)
                log.write(line)
        exit_code = process.wait()
        if not (output / "scenarios.json").exists():
            return exit_code or 1
        # Reporting commands also combine and delete parallel data files, so the release scenarios
        # are evaluated on copies.
        release_files = list(workdir.glob(".coverage.release.*"))
        if release_files:
            release = workdir / "release"
            release.mkdir()
            for file in release_files:
                shutil.copy2(file, release)
            coverage(release / ".coverage", "combine", "--quiet", release)
            coverage(release / ".coverage", "json", "--quiet", "-o", workdir / "release.json")
        data_file = workdir / ".coverage"
        coverage(data_file, "combine", "--quiet", workdir)
        coverage(data_file, "json", "--quiet", "-o", workdir / "coverage.json")
        coverage(data_file, "xml", "--quiet", "-o", output / "coverage.xml")
        coverage(data_file, "html", "--quiet", "-d", output / "coverage-html")
        (output / "coverage.txt").write_text(coverage(data_file, "report"), encoding="utf-8")
        targets_met = write_report(output, workdir, partial=bool(pytest_args))
    print(f"\nReport: {output / 'report.md'}")
    return exit_code or int(not targets_met and not pytest_args)


if __name__ == "__main__":
    sys.exit(main())
