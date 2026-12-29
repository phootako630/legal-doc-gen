"""pr-watch、review-packet、token-audit 三个 skill 的脚本：只测判断逻辑，不联网。"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

_SKILLS = Path(__file__).resolve().parents[2] / ".claude" / "skills"


def _load(rel: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(Path(rel).stem, _SKILLS / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


pr_status = _load("pr-watch/scripts/pr_status.py")
review_packet = _load("review-packet/scripts/review_packet.py")
audit = _load("token-audit/scripts/audit.py")


def _run(name: str, status: str = "completed", conclusion: str | None = "success", at: str = "1") -> dict:
    return {"name": name, "status": status, "conclusion": conclusion, "started_at": at}


def test_ci_summary_counts_only_the_latest_run_of_each_check():
    assert pr_status.ci_summary([_run("backend", conclusion="failure"), _run("backend", at="2")]) == "CI 1/1 通过"
    assert pr_status.ci_summary([_run("eval", "in_progress", None), _run("backend")]) == "CI 在跑：eval"
    # 失败的优先说，不等其余跑完
    assert pr_status.ci_summary([_run("eval", "in_progress", None), _run("backend", conclusion="failure")]) \
        == "CI 失败：backend"
    assert pr_status.ci_summary([]) == "CI 还没有记录"


def _snap(**kw: object) -> dict:
    return {"status": "待合并", "head": "abc1234", "conflict": "无冲突", "ci": "CI 3/3 通过", "threads": 0,
            "comments": {"1": ["u", "url1"]}, **kw}


def test_describe_reports_change_only_when_something_changed():
    assert pr_status.describe(1, _snap(), None)[0]  # 第一次查
    assert not pr_status.describe(1, _snap(), _snap())[0]
    changed, text = pr_status.describe(1, _snap(conflict="有冲突"), _snap())
    assert changed and "上次：无冲突" in text
    changed, text = pr_status.describe(1, _snap(comments={"1": ["u", "url1"], "2": ["v", "url2"]}), _snap())
    assert changed and "新评论：v url2" in text and "url1" not in text


def test_failed_lookup_is_not_reported_as_unchanged(tmp_path, monkeypatch, capsys):
    """查不到时不能说「无变化」，上次的记录也要留着。"""
    state = tmp_path / "s.json"
    state.write_text(json.dumps({"o/r#1": _snap()}), encoding="utf-8")

    def boom(path: str) -> dict:
        raise RuntimeError("HTTP 502")

    monkeypatch.setattr(pr_status, "gh", boom)
    monkeypatch.setattr("sys.argv", ["pr_status.py", "1", "--repo", "o/r", "--state", str(state)])
    pr_status.main()
    out = capsys.readouterr().out
    assert out.startswith("有变化") and "没查到" in out
    assert json.loads(state.read_text(encoding="utf-8")) == {"o/r#1": _snap()}


@pytest.mark.parametrize(("title", "body", "expected"), [
    ("到期补传（#453）", "Closes #453，参考 #300", [453]),
    ("改文案", "修复 #12\nfixes: #13", [12, 13]),
    ("改文案", None, []),
])
def test_linked_issues(title: str, body: str | None, expected: list[int]):
    assert review_packet.linked_issues({"number": 9, "title": title, "body": body}) == expected


def test_only_maintainers_and_review_bots_are_trusted():
    def comment(login: str, assoc: str) -> dict:
        return {"user": {"login": login}, "author_association": assoc}

    assert review_packet.trusted(comment("a", "OWNER"))
    assert review_packet.trusted(comment("chatgpt-codex-connector[bot]", "NONE"))
    assert not review_packet.trusted(comment("路人", "NONE"))


def test_turns_are_classified_by_wake_source_and_cache_state():
    def turn(**kw: object) -> dict:
        return {"origin": "task-notification", "out": 300, "all_out": 300, "calls": 3, "gap": 10, "write": 2000, **kw}

    assert audit.turn_kind(turn()) == "自动叫醒 · 空转"
    assert audit.turn_kind(turn(all_out=40_000)) == "自动叫醒 · 有活"  # 子 agent 干了活
    assert audit.turn_kind(turn(origin="human")) == "用户消息"
    assert audit.is_cold(turn(gap=240, write=250_000))
    assert not audit.is_cold(turn(gap=240, write=5000))  # 隔得久但上下文小
    assert not audit.is_cold(turn(gap=None, write=250_000))  # 会话第一轮


@pytest.mark.parametrize("script", [pr_status, review_packet], ids=["pr_status", "review_packet"])
def test_comments_are_read_past_the_first_page(script: ModuleType, monkeypatch):
    """超过 100 条评论时，后面的也要读到：漏了新评论会误报「无变化」。"""
    data = [{"id": n} for n in range(230)]

    def fake(path: str) -> list[dict]:
        page = int(path.rsplit("page=", 1)[1])
        return data[(page - 1) * 100:page * 100]

    monkeypatch.setattr(script, "gh", fake)
    assert script.pages("repos/o/r/issues/1/comments") == data


def test_audit_keeps_the_latest_usage_snapshot(tmp_path, monkeypatch):
    """同一会话在几份记录里各查过一次：按时间取最新的，和文件遍历顺序无关。"""
    def transcript(name: str, at: str, cost: int) -> Path:
        result = {"ccr": {"id": "s1", "created_at": "2026-12-01T00:00:00Z",
                          "external_metadata": {"usage": {"cost_usd": cost}}}}
        call = {"type": "tool_use", "id": name, "name": "mcp__claude-code-remote__get_session", "input": {}}
        back = {"type": "tool_result", "tool_use_id": name, "content": json.dumps(result)}
        path = tmp_path / f"{name}.jsonl"
        path.write_text("\n".join(json.dumps({"timestamp": at, "message": {"content": [b]}}) for b in (call, back)),
                        encoding="utf-8")
        return path

    new = transcript("new", "2026-12-20T00:00:00.000Z", 20)
    old = transcript("old", "2026-12-10T00:00:00.000Z", 5)
    for order in ([new, old], [old, new]):
        monkeypatch.setattr(audit, "ROOT", type("Root", (), {"glob": lambda self, _, order=order: order})())
        assert audit.Data().cost("s1") == 20
