"""评测脚本：用例文件、计分口径、落盘与续跑、命令行。全部用离线后端，不联网。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from composer import theory
from composer.evaluate import (
    DEFAULT_CASES,
    CaseResult,
    EvalError,
    headline,
    load_cases,
    main,
    render_report,
    run_case,
    run_eval,
    summarize,
    wilson,
)
from composer.llm import LLMError
from composer.scripted import ScriptedBackend

CASES_FILE = Path(__file__).resolve().parent.parent / DEFAULT_CASES


def scripted(flaws: bool = False):
    return lambda: ScriptedBackend(inject_flaws=flaws)


class RaisingBackend:
    """每次调用都失败的后端。kind 为 None 时抛的不是 LLMError。"""

    name = "raising"

    def __init__(self, kind: str | None) -> None:
        self.kind = kind

    def generate(self, **kwargs):
        if self.kind is None:
            raise RuntimeError("boom")
        raise LLMError(f"simulated {self.kind}", kind=self.kind)


class MeteredBackend(ScriptedBackend):
    """离线后端，加上和 ClaudeBackend 一样的用量字段。"""

    def __init__(self) -> None:
        super().__init__()
        self.usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0}
        self.served_models = {"fake-model"}

    def generate(self, **kwargs):
        self.usage["calls"] += 1
        self.usage["input_tokens"] += 100
        self.usage["output_tokens"] += 10
        return super().generate(**kwargs)


class CountingFactory:
    def __init__(self, make):
        self.made = 0
        self._make = make

    def __call__(self):
        self.made += 1
        return self._make()


@pytest.fixture(scope="module")
def cases():
    return load_cases(CASES_FILE)


# ---------- 用例文件 ----------


def test_bundled_cases_are_well_formed(cases):
    assert len(cases) >= 20
    assert len({case.id for case in cases}) == len(cases)
    for case in cases:
        assert case.tags and case.tags[0] in {"free", "partial", "explicit", "hard"}
        if case.key:
            theory.parse_key(case.key)
    assert {case.instrument for case in cases} == {"violin", "flute", "piano", "voice"}
    assert {case.time_signature for case in cases if case.time_signature} == {"4/4", "3/4", "2/4", "6/8"}


def test_explicit_cases_pin_every_parameter(cases):
    for case in cases:
        pinned = [case.bars, case.key, case.time_signature, case.tempo_bpm]
        if case.tags[0] == "explicit":
            assert all(value is not None for value in pinned), case.id
        if case.tags[0] == "free":
            assert all(value is None for value in pinned), case.id


@pytest.mark.parametrize(
    "items, error",
    [
        ([{"id": "a", "prompt": "x"}, {"id": "a", "prompt": "y"}], ValueError),
        ([{"id": "a", "prompt": "x", "tempo": 90}], ValidationError),
        ([{"id": "a", "prompt": "x", "key": "H major"}], ValidationError),
        ([{"id": "a", "prompt": "x", "bars": 99}], ValidationError),
        ([{"id": "Not An Id", "prompt": "x"}], ValidationError),
    ],
)
def test_load_cases_rejects_bad_files(tmp_path, items, error):
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(items), encoding="utf-8")
    with pytest.raises(error):
        load_cases(path)


# ---------- 计分 ----------


def test_wilson_interval():
    assert wilson(0, 0) == (0.0, 1.0)
    low, high = wilson(5, 10)
    assert (low, high) == (pytest.approx(0.2366, abs=1e-3), pytest.approx(0.7634, abs=1e-3))
    low, high = wilson(10, 10)
    assert (low, high) == (pytest.approx(0.7225, abs=1e-3), pytest.approx(1.0))
    low, high = wilson(0, 10)
    assert (low, high) == (pytest.approx(0.0), pytest.approx(0.2775, abs=1e-3))


def test_every_bundled_case_passes_with_the_scripted_backend(cases, tmp_path):
    results, errors = run_eval(cases, scripted(), output_dir=tmp_path)
    assert errors == []
    assert [r.case_id for r in results] == [case.id for case in cases]
    assert [r.case_id for r in results if not r.final_pass] == []
    summary = summarize(results, errors)
    assert summary["final_pass"]["rate"] == 1.0
    assert summary["status_counts"] == {"ok": len(cases)}


def test_flawed_first_drafts_are_rescued_by_revision(cases, tmp_path):
    results, errors = run_eval(cases[:4], scripted(flaws=True), output_dir=tmp_path)
    summary = summarize(results, errors)
    assert summary["first_pass"]["count"] == 0
    assert summary["final_pass"]["count"] == 4
    assert summary["rescue"] == {"count": 4, "total": 4, "rate": 1.0, "ci95": summary["rescue"]["ci95"]}
    assert summary["first_failed_rules"]["bar_duration"] == 4
    assert summary["final_failed_rules"] == {}
    assert summary["mean_revisions"] >= 1


def test_without_a_revision_budget_flawed_drafts_stay_failed(cases, tmp_path):
    results, errors = run_eval(cases[:3], scripted(flaws=True), max_revisions=0, output_dir=tmp_path)
    summary = summarize(results, errors)
    assert summary["final_pass"]["count"] == 0
    assert summary["rescue"]["count"] == 0 and summary["rescue"]["total"] == 3
    assert summary["mean_revisions"] == 0


@pytest.mark.parametrize("kind", ["refusal", "truncated", "invalid_output"])
def test_model_failures_count_against_the_pass_rate(cases, tmp_path, kind):
    outcome = run_case(cases[0], 0, lambda: RaisingBackend(kind), output_dir=tmp_path)
    assert isinstance(outcome, CaseResult)
    assert (outcome.status, outcome.first_pass, outcome.final_pass) == (kind, False, False)
    summary = summarize([outcome], [])
    assert summary["first_pass"]["rate"] == 0.0
    assert summary["status_counts"] == {kind: 1}


def test_a_workflow_crash_is_scored_as_a_failure(cases, tmp_path):
    outcome = run_case(cases[0], 0, lambda: RaisingBackend(None), output_dir=tmp_path)
    assert isinstance(outcome, CaseResult)
    assert outcome.status == "crash" and not outcome.final_pass
    assert outcome.detail == "RuntimeError: boom"


@pytest.mark.parametrize("kind", ["rate_limit", "api", "connection"])
def test_call_failures_are_kept_out_of_the_pass_rate(cases, tmp_path, kind):
    results, errors = run_eval(cases[:3], lambda: RaisingBackend(kind), output_dir=tmp_path)
    assert results == []
    assert [type(e) for e in errors] == [EvalError] * 3
    summary = summarize(results, errors)
    assert summary["cases"] == 0 and summary["errors"] == 3
    assert summary["first_pass"]["rate"] is None
    assert summary["error_kinds"] == {kind: 3}
    assert "n/a" in headline(summary)


def test_a_credentials_error_stops_the_run(cases, tmp_path):
    factory = CountingFactory(lambda: RaisingBackend("credentials"))
    results, errors = run_eval(cases[:6], factory, output_dir=tmp_path)
    assert results == []
    assert len(errors) == 1 and errors[0].kind == "credentials"
    assert factory.made == 1


def test_usage_and_served_models_are_aggregated(cases, tmp_path):
    results, errors = run_eval(cases[:2], MeteredBackend, output_dir=tmp_path)
    summary = summarize(results, errors)
    # 没有修订时每个用例正好三次调用：规划、旋律、编配。
    assert summary["usage"] == {"calls": 6, "input_tokens": 600, "output_tokens": 60}
    assert summary["served_models"] == ["fake-model"]
    assert all(r.usage["calls"] == 3 for r in results)


def test_reps_are_run_and_ordered(cases, tmp_path):
    results, _ = run_eval(cases[:2], scripted(), reps=2, workers=4, output_dir=tmp_path)
    assert [(r.rep, r.case_id) for r in results] == [
        (0, cases[0].id),
        (0, cases[1].id),
        (1, cases[0].id),
        (1, cases[1].id),
    ]


def test_tag_breakdown_counts_a_case_under_each_of_its_tags(cases, tmp_path):
    subset = [case for case in cases if case.id in {"waltz-violin", "zh-autumn-minor", "march-explicit"}]
    results, errors = run_eval(subset, scripted(), output_dir=tmp_path)
    by_tag = summarize(results, errors)["by_tag"]
    assert {tag: row["cases"] for tag, row in by_tag.items()} == {"free": 2, "en": 2, "zh": 1, "explicit": 1}
    assert all(row["final_pass_rate"] == 1.0 for row in by_tag.values())


# ---------- 落盘与续跑 ----------


def test_results_are_written_as_they_finish_and_resume_skips_them(cases, tmp_path):
    run_dir = tmp_path / "run"
    run_eval(cases[:3], scripted(), output_dir=tmp_path, run_dir=run_dir)
    lines = (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["case_id"] for line in lines] == [case.id for case in cases[:3]]

    factory = CountingFactory(scripted())
    results, errors = run_eval(cases[:5], factory, output_dir=tmp_path, run_dir=run_dir)
    assert factory.made == 2
    assert [r.case_id for r in results] == [case.id for case in cases[:5]]
    assert len((run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()) == 5


def test_call_failures_are_retried_on_resume(cases, tmp_path):
    run_dir = tmp_path / "run"
    results, errors = run_eval(
        cases[:2], lambda: RaisingBackend("connection"), output_dir=tmp_path, run_dir=run_dir
    )
    assert results == [] and len(errors) == 2
    assert len((run_dir / "errors.jsonl").read_text(encoding="utf-8").splitlines()) == 2
    assert not (run_dir / "results.jsonl").exists()

    results, errors = run_eval(cases[:2], scripted(), output_dir=tmp_path, run_dir=run_dir)
    assert len(results) == 2 and errors == []


def test_resume_ignores_results_outside_the_requested_set(cases, tmp_path):
    run_dir = tmp_path / "run"
    run_eval(cases[:4], scripted(), reps=2, output_dir=tmp_path, run_dir=run_dir)
    factory = CountingFactory(scripted())
    results, _ = run_eval(cases[:2], factory, reps=1, output_dir=tmp_path, run_dir=run_dir)
    assert factory.made == 0
    assert [(r.rep, r.case_id) for r in results] == [(0, cases[0].id), (0, cases[1].id)]


# ---------- 报告与命令行 ----------


def test_report_and_headline_carry_the_numbers(cases, tmp_path):
    results, errors = run_eval(cases[:4], scripted(flaws=True), output_dir=tmp_path)
    summary = summarize(results, errors)
    assert headline(summary).startswith("first-draft pass 0/4 = 0.0% (95% CI 0.0-49.0%) | final pass 4/4 = 100.0%")
    assert "rescued by revision 4/4" in headline(summary)

    report = render_report(summary, results, errors, {"name": "demo", "case_count": 4, "reps": 1, "max_revisions": 2})
    assert "| 第一稿通过率 | 0/4 = 0.0% (95% CI 0.0-49.0%) |" in report
    assert "| 修订后通过率 | 4/4 = 100.0% (95% CI 51.0-100.0%) |" in report
    assert "| `bar_duration` | 4 |" in report
    for case in cases[:4]:
        assert f"| {case.id} | 0 |" in report
    assert "不衡量旋律好不好听" in report


def test_report_lists_uncounted_errors(cases):
    errors = [EvalError(case_id="waltz-violin", rep=0, kind="rate_limit", message="slow down", latency_s=0.1)]
    report = render_report(summarize([], errors), [], errors, {"name": "demo"})
    assert "| waltz-violin | 0 | rate_limit | slow down |" in report


def test_cli_writes_a_run_directory(tmp_path, capsys):
    code = main(
        [
            "--cases", str(CASES_FILE),
            "--limit", "3",
            "--name", "smoke",
            "--results-dir", str(tmp_path / "results"),
            "--out", str(tmp_path / "music"),
        ]
    )
    assert code == 0
    run_dir = tmp_path / "results" / "smoke"
    assert len((run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()) == 3
    saved = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    assert saved["meta"]["backend"] == "scripted" and saved["summary"]["cases"] == 3
    assert "第一稿通过率" in (run_dir / "report.md").read_text(encoding="utf-8")
    assert len(list((tmp_path / "music").glob("*.mid"))) == 3

    out = capsys.readouterr().out
    assert "3 cases x 1 reps = 3 runs, 9-15 model calls" in out
    assert "first-draft pass 3/3 = 100.0%" in out


def test_cli_dry_run_calls_nothing(tmp_path, capsys):
    code = main(["--cases", str(CASES_FILE), "--dry-run", "--results-dir", str(tmp_path / "results")])
    assert code == 0
    assert not (tmp_path / "results").exists()
    out = capsys.readouterr().out
    assert "40 cases x 1 reps = 40 runs, 120-200 model calls" in out
    assert "march-explicit" in out


def test_cli_only_picks_cases_and_rejects_unknown_ids(tmp_path, capsys):
    common = ["--cases", str(CASES_FILE), "--dry-run", "--results-dir", str(tmp_path)]
    assert main([*common, "--only", "jig-explicit,waltz-violin"]) == 0
    assert "2 cases x 1 reps" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main([*common, "--only", "no-such-case"])


def test_cli_reports_when_nothing_could_be_scored(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(
        "composer.evaluate._backend",
        lambda args: ("raising", lambda: RaisingBackend("credentials")),
    )
    code = main(
        ["--cases", str(CASES_FILE), "--limit", "3", "--name", "nokey", "--results-dir", str(tmp_path)]
    )
    assert code == 1
    assert "nothing was scored" in capsys.readouterr().out


def test_agent_and_oneshot_revisers_are_both_scored(cases, tmp_path):
    agent, _ = run_eval(cases[:2], scripted(flaws=True), output_dir=tmp_path, reviser="agent")
    oneshot, _ = run_eval(cases[:2], scripted(flaws=True), output_dir=tmp_path, reviser="oneshot")

    assert all(r.final_pass for r in agent + oneshot)
    assert all(r.tool_calls >= 4 and r.rejected_tool_calls == 0 for r in agent)
    assert all(r.tool_calls == 0 for r in oneshot)
    summary = summarize(agent, [])
    assert summary["tool_calls"] == sum(r.tool_calls for r in agent)
    assert "修订 Agent 工具调用" in render_report(summary, agent, [], {"reviser": "agent"})
