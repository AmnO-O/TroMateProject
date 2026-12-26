"""Run every unit-testing agent with coverage and write the evidence for the PA5 test report.

    uv run --all-extras --group system python -m tests.unit [--agent NAME] [--output DIR]

Each agent runs the tests of one component and reports its own results and coverage. Earlier
results in ``DIR`` (default ``unit-test-results``) are replaced. It receives ``report.md``, the
test log and the coverage exports. The exit code is 0 only if every test passed and, when all
agents ran, statement coverage reached the PA5 target. No PostgreSQL, Telegram, Gemini or browser
is needed.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from tests.system.__main__ import coverage
from tests.unit.agents import AGENTS, BACKEND_DIR, Agent
from tests.unit.report import AgentRun, read_results, write_report

RCFILE = BACKEND_DIR / "tests" / "system" / "coveragerc"
OUTPUT_FILES = ("coverage.txt", "coverage.xml", "pytest.txt", "report.md")


def prepare(output: Path) -> None:
    """Delete the files of an earlier run, and refuse a directory that no run created."""

    marker = output / ".unit-tests"
    if output.exists() and any(output.iterdir()) and not marker.exists():
        sys.exit(f"{output} is not empty and holds no earlier unit test results")
    output.mkdir(parents=True, exist_ok=True)
    marker.touch()
    for name in OUTPUT_FILES:
        (output / name).unlink(missing_ok=True)
    shutil.rmtree(output / "coverage-html", ignore_errors=True)


def run_tests(agents: list[Agent], workdir: Path, log_file: Path) -> int:
    """Run the agents' tests under coverage, showing and saving the output."""

    process = subprocess.Popen(
        [sys.executable, "-m", "coverage", "run", f"--rcfile={RCFILE}",
         f"--data-file={workdir / '.coverage'}", "-m", "pytest", "-v", "--no-header",
         "--tb=short", "-p", "no:cacheprovider", "-p", "tests.unit.plugin",
         f"--junit-xml={workdir / 'junit.xml'}",
         *(f"tests/{name}" for agent in agents for name in agent.tests)],
        cwd=BACKEND_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8",
    )  # fmt: skip
    with log_file.open("w", encoding="utf-8") as log:
        for line in process.stdout:
            print(line, end="", flush=True)
            log.write(line)
    return process.wait()


def measure(data_file: Path, *options: str) -> dict[str, Any]:
    result = data_file.with_name("coverage.json")
    coverage(data_file, "json", "--quiet", "-o", result, *options)
    return json.loads(result.read_text(encoding="utf-8"))


def main() -> int:
    names = [agent.name for agent in AGENTS]
    parser = argparse.ArgumentParser(
        prog="python -m tests.unit",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--agent", action="append", choices=names, help="run only this agent")
    parser.add_argument("--output", type=Path, default=BACKEND_DIR / "unit-test-results")
    options = parser.parse_args()
    output = options.output.resolve()
    selected = [agent for agent in AGENTS if not options.agent or agent.name in options.agent]
    prepare(output)

    with tempfile.TemporaryDirectory(prefix="tromate-unit-") as name:
        workdir = Path(name)
        exit_code = run_tests(selected, workdir, output / "pytest.txt")
        if exit_code not in (0, 1):  # 1: some tests failed, which the report shows
            return exit_code
        data_file = workdir / ".coverage"
        coverage(data_file, "combine", "--quiet", workdir)
        measured = measure(data_file)
        tests = read_results(workdir / "junit.xml")
        runs = [
            AgentRun(
                agent,
                [test for test in tests if test.file in agent.tests],
                # Lines that run on import, such as ``def``, have an empty context.
                measure(data_file, f"--contexts=^$,^{agent.name}$")["files"],
            )
            for agent in selected
        ]
        coverage(data_file, "xml", "--quiet", "-o", output / "coverage.xml")
        coverage(data_file, "html", "--quiet", "-d", output / "coverage-html")
        (output / "coverage.txt").write_text(coverage(data_file, "report"), encoding="utf-8")
    partial = len(selected) < len(AGENTS)
    target_met = write_report(output, runs, measured, partial=partial)
    print(f"\nReport: {output / 'report.md'}")
    return exit_code or int(not target_met and not partial)


if __name__ == "__main__":
    sys.exit(main())
