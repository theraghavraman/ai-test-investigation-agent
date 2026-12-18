import json
from types import SimpleNamespace
from uuid import uuid4

from app.reports import build_report, save_reports


def test_report_separates_observations_from_analysis(tmp_path):
    job_id, project_id = str(uuid4()), str(uuid4())
    report = build_report(
        job_id=job_id, project_id=project_id, digest="0" * 64,
        goal="Investigate division by zero", status="completed", model="fake",
        attempt=1, tools=None, result={"analysis": {
            "summary": "Potential defect", "suspected_causes": ["Wrong zero handling"],
            "recommendations": ["Review implementation"], "limitations": ["Not tested"],
        }},
    )
    assert report["test_evidence"]["runs"] == []
    assert "Potential defect" not in str(report["test_evidence"])
    assert "Potential defect" in str(report["model_analysis"])
    save_reports(tmp_path, job_id, report)
    content = (tmp_path / "investigations" / job_id / "report.md").read_text()
    assert "Model analysis (hypotheses, not verified facts)" in content
    assert "No Pytest run was recorded." in content
    assert "Test evidence" in content


MISMATCH = "pytest exit code 0 but JUnit reports failures/errors"


def _run(number, *, exit_code=0, failed=0, **extra):
    run = {
        "run_number": number, "exit_code": exit_code, "timed_out": False, "duration_seconds": 0.5,
        "runner_image": "synthetic-runner:test",
        "counts": {"passed": 1 - failed, "failed": failed, "error": 0, "skipped": 0},
        "cases": [{"name": f"tests/generated/test_{number}.py::test_case",
                   "outcome": "failed" if failed else "passed", "seconds": 0.1,
                   "details": "assert 1 == 2" if failed else ""}],
        "pytest_stdout": "synthetic output",
    }
    run.update(extra)
    return run


def _save(tmp_path, runs):
    job_id = str(uuid4())
    report = build_report(
        job_id=job_id, project_id=str(uuid4()), digest="0" * 64, goal="Synthetic runs",
        status="completed", model="fake", attempt=1,
        tools=SimpleNamespace(runs=runs, generated=[], events=[]), result=None,
    )
    save_reports(tmp_path, job_id, report)
    folder = tmp_path / "investigations" / job_id
    return json.loads((folder / "report.json").read_text()), (folder / "report.md").read_text()


def _run_section(markdown, number):
    start = markdown.index(f"### Run {number}\n")
    end = markdown.find("\n### Run ", start + 1)
    return markdown[start:end if end != -1 else markdown.index("## Generated test manifest")]


def test_markdown_shows_consistency_warning_beside_exit_code_and_counts(tmp_path):
    run = _run(1, exit_code=0, failed=1, consistency_warnings=[MISMATCH])
    data, markdown = _save(tmp_path, [run])
    saved = data["test_evidence"]["runs"][0]
    assert saved == run
    assert saved["consistency_warnings"] == [MISMATCH]
    section = _run_section(markdown, 1)
    warning_line = f"- Consistency warning: {MISMATCH}"
    assert warning_line in section
    assert section.index("- Exit code: `0`") < section.index(warning_line) < section.index("| Test |")
    assert section.index("- Pytest-reported counts:") < section.index(warning_line)


def test_markdown_renders_runs_with_empty_or_absent_warnings(tmp_path):
    absent = _run(1)
    data, markdown = _save(tmp_path, [absent, _run(2, consistency_warnings=[])])
    assert "consistency_warnings" not in data["test_evidence"]["runs"][0]
    assert data["test_evidence"]["runs"][1]["consistency_warnings"] == []
    assert "Consistency warning" not in markdown
    for number in (1, 2):
        assert f"| `tests/generated/test_{number}.py::test_case` | passed |" in _run_section(markdown, number)


def test_markdown_keeps_warnings_under_their_own_run(tmp_path):
    other = "pytest exited without producing JUnit XML test cases"
    _, markdown = _save(tmp_path, [
        _run(1, consistency_warnings=[]),
        _run(2, exit_code=0, failed=1, consistency_warnings=[MISMATCH]),
        _run(3, consistency_warnings=[other]),
    ])
    first, second, third = (_run_section(markdown, n) for n in (1, 2, 3))
    assert "Consistency warning" not in first
    assert MISMATCH in second and other not in second
    assert other in third and MISMATCH not in third
