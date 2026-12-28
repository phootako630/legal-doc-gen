# 抽取质量报告里的定稿统计（#455）：线上流程（上传 → 分析 → 断点 → 生成）→ 提交定稿 → 跑报告脚本，只看打印出的报告。
# 与定稿端到端测试（test_final_draft）、快照统计测试（test_snapshot_quality）同一做法。全部虚构数据。
import base64
import json
import os
import re
import time
from pathlib import Path

import pytest

from app import config
from app.services import case_snapshot, final_draft
from scripts import snapshot_quality as cli
from scripts.case_eval.snapshot_export import export_case
from tests.test_final_draft import (  # noqa: F401 — drafts_on、online 是夹具
    CONTRACT_NO,
    DEFENDANT,
    FILENAME,
    _analyzed,
    _case,
    _client,
    _generate,
    _revised,
    _submit,
    _url,
    drafts_on,
    online,
)
from tests.test_final_draft_export import _edit

pytestmark = pytest.mark.usefixtures("accounts")
COLLECTED, EDITED = "定稿收集情况", "可能在 Word 里改过的字段"


@pytest.fixture
def report(monkeypatch, capsys):
    """跑一遍报告脚本，返回打印的全部内容；屏幕上（含错误输出）都不能有取值，也不能动快照。"""

    def run(*options: str, untouched: bool = True) -> str:
        def stored() -> dict:
            return {p: (p.stat().st_mtime_ns, p.is_file() and p.read_bytes()) for p in Path(config.SNAPSHOT_DIR).rglob("*")}

        before = stored()
        monkeypatch.setattr("sys.argv", ["x", config.SNAPSHOT_DIR, *options])
        capsys.readouterr()
        cli.main()
        printed = capsys.readouterr()
        for secret in (DEFENDANT, CONTRACT_NO, FILENAME, "虚构", "310", "final_draft", "Error"):
            assert secret not in printed.out + printed.err, secret
        assert stored() == before or not untouched
        return printed.out

    return run


def _section(text: str, title: str) -> str:
    return text.split(f"\n## {title}")[1].split("\n## ")[0]


def _numbers(text: str, label: str) -> list[int]:
    """「- 标签：…」那一行里的各个件数；没有这一行为空。"""
    lines = [x for x in _section(text, COLLECTED).splitlines() if x.startswith(f"- {label}")]
    return [int(n) for x in lines for n in re.findall(r"(\d+) 件", x)]


def _rows(text: str) -> dict[str, int]:
    return {key: int(n) for key, n in re.findall(r"^\| `(\w+)` \| (\d+) \|$", _section(text, EDITED), re.MULTILINE)}


def _folder(run_id: str) -> Path:
    return Path(case_snapshot.case_dir(run_id))


def test_counts_and_fields_edited_in_word(report, tmp_path):
    c = _client()
    _case(c)  # 没交
    unmodified, _ = _case(c)
    c.post(f"{_url(unmodified)}/unmodified")
    first, word = _case(c)
    _submit(c, first, _edit(word, ("300", "310")))
    second, word = _case(c, contract_sign_date="2024年3月5日")
    _submit(c, second, _edit(word, ("300", "310"), ("2024年3月5日", "2024年3月6日")))
    wording, word = _case(c)
    _submit(c, wording, _revised(word))  # 只加了一段话
    withdrawn, word = _case(c)
    _submit(c, withdrawn, _edit(word, ("300", "310")))
    c.delete(_url(withdrawn))
    c.post("/api/analyze", json={"files": []})  # 没生成过的不算

    text = report()
    assert _numbers(text, "已生成") == [6]
    assert _numbers(text, "已交定稿") == [4, 3, 1]  # 合计、上传的、标记未修改的
    assert "67%" in _section(text, COLLECTED)
    assert _numbers(text, "交过之后又重新生成") == [0]
    assert "3 件" in _section(text, EDITED)
    assert _rows(text) == {"claim_amount": 2, "unpaid_amount": 2, "contract_sign_date": 1}
    # 与导出时的提示是同一个判断
    exported = [export_case(config.SNAPSHOT_DIR, run_id, str(tmp_path / "out")) for run_id in (first, second, wording)]
    hinted = [key for info in exported for key in info["final_draft"]["maybe_edited"]]
    assert _rows(text) == {key: hinted.count(key) for key in hinted}


def test_replaced_drafts_count_once_as_the_latest(report):
    c = _client()
    to_unmodified, word = _case(c)
    _submit(c, to_unmodified, _edit(word, ("300", "310")))
    c.post(f"{_url(to_unmodified)}/unmodified")
    replaced, word = _case(c)
    c.post(f"{_url(replaced)}/unmodified")
    _submit(c, replaced, _edit(word, ("300", "310")))
    _submit(c, replaced, word)  # 重新上传：金额没改的这一份
    text = report()
    assert _numbers(text, "已交定稿") == [2, 1, 1] and _rows(text) == {}


def test_regenerated_after_submitting(report):
    """交过之后又重新生成的仍算已交，另外列出；字段按交上时对应的那一次比，不拿重新生成后的取值比。"""
    c = _client()
    uploaded = _analyzed(c)
    word = base64.b64decode(_generate(c, uploaded)["docx_base64"])
    _submit(c, uploaded["run_id"], _revised(word))
    _generate(c, uploaded, claim_amount="777777")
    unmodified = _analyzed(c)
    _generate(c, unmodified)
    c.post(f"{_url(unmodified['run_id'])}/unmodified")
    _generate(c, unmodified)
    text = report()
    assert _numbers(text, "已生成") == [2] and _numbers(text, "已交定稿") == [2, 1, 1]
    assert _numbers(text, "交过之后又重新生成") == [2]
    assert _rows(text) == {}


def test_snapshots_from_before_the_feature(report, monkeypatch):
    c = _client()
    monkeypatch.setattr(config, "FINAL_DRAFT_ENABLED", False)
    _case(c)
    text = report()
    assert _numbers(text, "已生成") == [1] and _numbers(text, "已交定稿") == [0, 0, 0] and _rows(text) == {}
    assert "0%" in _section(text, COLLECTED)

    # 功能打开之前生成、打开之后才交的，没有当时的全文：重新生成后照样比，并说明
    old, word = _case(c)
    monkeypatch.setattr(config, "FINAL_DRAFT_ENABLED", True)
    _submit(c, old, _edit(word, ("300", "310")))
    text = report()
    assert _rows(text) == {"claim_amount": 1, "unpaid_amount": 1}
    note = _section(text, EDITED)
    assert "按现在的模板重新生成" in note and "原告信息表" in note


def test_case_without_delivered_fields_still_counts_as_generated(report):
    """生成时没取到系统交付的字段：比不了律师改了什么，但生成过、交过都是真的。"""
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, _edit(word, ("300", "310")))
    path = _folder(run_id) / "case.json"
    case = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**case, "delivered": None, "delivered_review": None}), encoding="utf-8")
    text = report()
    assert "还没有生成过起诉状" not in text
    assert _numbers(text, "已生成") == [1, 1] and _numbers(text, "已交定稿") == [1, 1, 0]
    assert _rows(text) == {"claim_amount": 1, "unpaid_amount": 1}
    _case(c)
    text = report()
    assert _numbers(text, "已生成") == [2, 1]
    [first] = [x for x in text.splitlines() if x.startswith("- 案件：1 个")]  # 与「已生成」差的那一件，开头就写明不含
    assert "生成过起诉状" in first and "记到了系统交付的字段" in first


def test_broken_drafts_do_not_stop_the_report(report):
    """记录损坏的不知道交的是什么，不算进已交；文件不见了、坏了、文字比不了的仍算已交，只是不进字段统计。"""
    c = _client()

    def submitted(**fields: str) -> tuple[str, Path]:
        run_id, word = _case(c, **fields)
        _submit(c, run_id, _edit(word, ("300", "310")))
        [stored] = _folder(run_id).glob("*.docx")
        return run_id, stored

    submitted()
    bad_record, _ = submitted()
    [record] = [p for p in _folder(bad_record).glob("*.json") if p.name != "case.json"]
    record.write_text('{"虚构": ', encoding="utf-8")
    _, lost = submitted()
    lost.unlink()
    _, damaged = submitted()
    damaged.write_bytes(b"PK\x03\x04" + "虚构".encode())
    huge, word = _case(c, elevator_qty="3")
    assert _submit(c, huge, _edit(word, ("300", "310"), ("3台", "9" * 1_000_000 + "台"))).status_code == 200

    started = time.monotonic()
    text = report()
    assert time.monotonic() - started < 10
    assert _numbers(text, "已生成") == [5] and _numbers(text, "已交定稿") == [4, 4, 0]
    assert _numbers(text, "另有") == [1]
    assert _rows(text) == {"claim_amount": 1, "unpaid_amount": 1}
    assert "另有 3 件" in _section(text, EDITED)  # 文件不见了的、坏了的，和上百万位数字的


def test_draft_replaced_while_the_report_runs(report, monkeypatch):
    """读到记录之后、读文件之前，律师恰好重新上传，旧文件已删：再读一次，按新的那一份统计。"""
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, word)
    load, replaced = final_draft._load_record, []

    def slow(wanted: str):
        record = load(wanted)
        if not replaced:
            replaced.append(True)
            assert _submit(c, run_id, _edit(word, ("300", "310"))).status_code == 200
        return record

    monkeypatch.setattr(final_draft, "_load_record", slow)
    text = report(untouched=False)
    assert replaced and _numbers(text, "已交定稿") == [1, 1, 0]
    assert _rows(text) == {"claim_amount": 1, "unpaid_amount": 1} and "出错" not in _section(text, EDITED)


def test_missing_file_after_regenerating(report):
    """文件不见了的，记录里的状态照样统计：交过之后又重新生成的那一行也算上。"""
    c = _client()
    case = _analyzed(c)
    _submit(c, case["run_id"], base64.b64decode(_generate(c, case)["docx_base64"]))
    _generate(c, case)
    [stored] = _folder(case["run_id"]).glob("*.docx")
    stored.unlink()
    text = report()
    assert _numbers(text, "已交定稿") == [1, 1, 0] and _numbers(text, "交过之后又重新生成") == [1]
    assert "另有 1 件" in _section(text, EDITED)


def test_since_applies_to_drafts_too(report):
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, _edit(word, ("300", "310")))
    path = _folder(run_id) / "case.json"
    case = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**case, "started_at": 1_700_000_000}), encoding="utf-8")
    _case(c)
    text = report("--since", "2024-01-01")
    assert _numbers(text, "已生成") == [1] and _numbers(text, "已交定稿") == [0, 0, 0] and _rows(text) == {}


def test_unreadable_folder_entries_are_ignored(report):
    """只有定稿、没有 case.json 的残留目录不是案件。"""
    c = _client()
    run_id, word = _case(c)
    _submit(c, run_id, word)
    _case(c)
    os.remove(_folder(run_id) / "case.json")
    assert _numbers(report(), "已生成") == [1]
