"""parallel-issues 看板脚本：测判断和合并试算，不联网。"""
from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / ".claude" / "skills" / "parallel-issues" / "scripts" / "board.py"
_spec = importlib.util.spec_from_file_location("board", _SCRIPT)
board = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(board)


def test_mentioned_files_resolves_names_and_ignores_ambiguous_ones():
    tracked = ["backend/app/a.py", "backend/app/x/util.py", "backend/app/y/util.py", "backend/app/z/util.py",
               "backend/tests/test_a.py", "README.md"]
    text = "改 `a.py:12` 和 backend/app/x/util.py；`util.py` 有三个；测试 test_a.py，文档 README.md，没有的 no.py"
    assert board.mentioned_files(text, tracked) == {"backend/app/a.py", "backend/app/x/util.py"}


@pytest.mark.parametrize(("title", "body", "expected"), [
    ("到期补传（#453）", None, {453}),
    ("改文案", "Closes #12，参考 #300", {12}),
    ("撤回 #88 的改动", "见 #90", set()),  # 只是提到，不是在做
])
def test_linked(title: str, body: str | None, expected: set[int]):
    assert board.linked({"number": 9, "title": title, "body": body}) == expected


def _comment(body: str, assoc: str = "OWNER") -> dict:
    return {"body": body, "author_association": assoc, "html_url": body}


def test_open_question_closes_only_on_a_maintainer_decision():
    ask = _comment("需要维护者决定\n选 A 还是 B")
    assert board.open_question([ask]) == ask["html_url"]
    assert board.open_question([ask, _comment("维护者决定（2026-12-28）：选 A")]) is None
    assert board.open_question([ask, _comment("维护者决定：选 B", "NONE")]) == ask["html_url"]  # 路人不算
    assert board.open_question([_comment("需要维护者决定", "NONE")]) is None


def test_batch_avoids_files_in_progress_and_within_the_batch():
    cands = [(1, {"p/a.py"}), (2, {"p/b.py"}), (3, {"p/b.py", "p/c.py"}), (4, {"p/d.py"})]
    batch, skipped = board.pick_batch(cands, {"p/a.py": "#100"})
    assert batch == [2, 4]
    assert "#100" in skipped[1] and "#2" in skipped[3]


def test_batch_is_capped():
    batch, skipped = board.pick_batch([(n, {f"{n}.py"}) for n in range(6)], {})
    assert len(batch) == board.MAX_BATCH and len(skipped) == 6 - board.MAX_BATCH


def test_try_merge_finds_real_conflicts_only(tmp_path, monkeypatch):
    """同一个文件改不同的地方不算冲突；先合一个再合另一个才撞的，要能算出来。"""
    monkeypatch.chdir(tmp_path)

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True,
                       capture_output=True)

    lines = [f"{n}\n" for n in range(20)]
    git("init", "-q", "-b", "master")
    Path("f").write_text("".join(lines))
    git("add", "f")
    git("commit", "-qm", "0")
    for branch, at in (("a", 1), ("b", 1), ("c", 18)):
        git("checkout", "-q", "-b", branch, "master")
        Path("f").write_text("".join([*lines[:at], branch + "\n", *lines[at + 1:]]))
        git("commit", "-qam", branch)

    after_a, files = board.try_merge("master", "a")
    assert after_a and not files
    assert board.try_merge("master", "b")[0]  # 单独合没有冲突
    assert board.try_merge(after_a, "b") == (None, ["f"])
    assert board.try_merge(after_a, "c")[0]
