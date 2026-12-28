# 线上快照 → 抽取质量信号（#74）：改动分类、审核页状态还原、静默错误、断点候选选择、就绪度、报告不含取值；
# 审核时长与点开材料后是否修改（#244，读运行日志）；两边都没填上的字段、读不出的快照（#455；定稿的统计见
# test_snapshot_quality_drafts.py）。全部虚构数据。
import asyncio
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import fitz
import pytest

from app import config
from app.agent import nodes as nodes_mod
from app.agent.runner import get_case, run_analyze, run_resume
from app.routers.generate import GenerateRequest, generate
from app.routers.material import MaterialViewRequest, material_view
from app.services import case_snapshot, file_store, run_log
from scripts import snapshot_quality as cli
from scripts.case_eval import snapshot_quality as sq

SECRET_VALUES = ("虚构甲乙置业有限公司", "虚构甲乙置业发展有限公司", "HT-虚构-001", "张某某")


@pytest.fixture
def snap(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    monkeypatch.setattr(config, "SNAPSHOT_DIR", str(tmp_path / "snapshots"))
    monkeypatch.setattr(config, "BRANCH_INFO_PATH", str(tmp_path / "无.json"))
    return tmp_path / "snapshots"


def _save(case: dict) -> str:
    run_id = uuid.uuid4().hex
    case_snapshot._save(run_id, {"run_id": run_id, "started_at": 1_800_000_000, "files": [], **case})
    return run_id


def _node(value, src="《审批表.pdf》合同买方名称", channel="text", confidence=90):
    return {"value": value, "src": src, "channel": channel, "confidence": confidence}


DELIVERED = {
    "defendant_name": _node("虚构甲乙置业有限公司"),
    "total_amount": _node(1000.0),
    "unpaid_amount": _node(300.0),
    "elevator_qty": _node(3),
    "contract_no": _node("HT-虚构-001", src="《合同.pdf》第1页（OCR）", channel="ocr", confidence=50),
    "defendant_legal_rep": {"value": None, "src": ""},
    "contacts": [{"name": {"value": "虚构联系人"}, "phone": {"value": "13800000000"}}],
    # 审核页不显示的中间字段：律师导出时也会原样带回，不计入统计（#163 评审）
    "elevator_qty_by_approval": _node(3),
    "internet_lookup_status": _node("未查询"),
}
FINAL = {
    **DELIVERED,
    "defendant_name": {"value": "虚构甲乙置业发展有限公司", "src": "律师填写"},  # 标正常却被改 → 静默错误
    "total_amount": {"value": "1,000", "src": "律师填写"},  # 写法不同、数值相同 → 不算改
    "unpaid_amount": {"value": 400.0, "src": "律师填写"},  # 冲突字段被改 → 不算静默错误
    "contract_no": {"value": "", "src": ""},  # 待核实字段被清空
    "defendant_legal_rep": {"value": "张某某", "src": "律师填写"},  # 缺失字段被补填
    "elevator_qty_by_approval": {"value": 4, "src": "规则改写"},  # 审核页不显示：不算律师改动
}
REVIEW = {
    "validations": [
        {"key": "amount_consistency", "is_conflict": True, "related_fields": ["unpaid_amount"]},
        {"key": "qty_consistency", "is_conflict": True, "related_fields": []},
        {"key": "credit_code", "is_conflict": False, "related_fields": ["defendant_name"]},
    ],
    "readiness": 80,
}
DECISIONS = [
    {"answers": {"total_amount": 1000.0}, "pending": {
        "kind": "conflict", "field_keys": ["total_amount"],
        "field_options": {"total_amount": [{"value": "900", "source": "甲"}, {"value": "1000", "source": "乙"}]}}},
    {"answers": {"unpaid_amount": 123}, "pending": {
        "kind": "conflict", "field_keys": ["unpaid_amount"],
        "field_options": {"unpaid_amount": [{"value": "300", "source": "甲"}, {"value": "400", "source": "乙"}]}}},
]


def _cases(snap) -> list[dict]:
    cases, unreadable = sq.load_cases(str(snap))
    assert unreadable == 0
    return cases


def test_edit_kind():
    assert sq.edit_kind(None, "") is None
    assert sq.edit_kind(None, "甲") == "补填"
    assert sq.edit_kind("甲", " ") == "清空"
    assert sq.edit_kind("甲", "乙") == "修改"
    assert sq.edit_kind(1000.0, "1,000") is None and sq.edit_kind("ＡＢ １", "AB1") is None


def test_review_status_matches_review_page():
    conflicts = sq.conflict_keys(REVIEW["validations"])
    assert conflicts == {"unpaid_amount", "elevator_qty"}  # 台数一致性对应展示字段 elevator_qty
    status = {k: sq.review_status(v, conflicts, k) for k, v in DELIVERED.items() if k in sq.REVIEW_FIELD_KEYS}
    assert status == {
        "defendant_name": "normal", "total_amount": "normal", "unpaid_amount": "conflict",
        "elevator_qty": "conflict", "contract_no": "ocr_uncertain", "defendant_legal_rep": "missing",
        "contacts": "normal",
    }
    assert sq.review_status({"value": "x", "src": "金额不一致"}, set(), "k") == "conflict"


def test_summary_and_report(snap):
    _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW, "decisions": DECISIONS})
    # 旧快照：没记校验结论与候选项（#162 之前）
    _save({"delivered": DELIVERED, "final": FINAL, "decisions": [{"answers": {"total_amount": 1000.0}}]})
    _save({"delivered": DELIVERED, "final": None})  # 律师还没导出起诉状：不统计

    s = sq.summarize(_cases(snap))
    assert s["cases"] == 2 and s["with_review"] == 1
    assert s["edits_per_case"] == [4, 4]
    assert dict(s["per_key"]["defendant_name"]) == {"cases": 2, "修改": 2}
    assert s["per_key"]["total_amount"]["修改"] == 0
    assert "elevator_qty_by_approval" not in s["per_key"] and "internet_lookup_status" not in s["per_key"]
    assert s["silent"] == {"defendant_name": 1}  # 旧快照还原不出状态，不计入
    assert dict(s["by_status"]["conflict"]) == {"n": 2, "edited": 1}
    assert dict(s["by_status"]["missing"]) == {"n": 1, "edited": 1}
    # 交付有值的字段：修改 / 清空才算改；通道与 confidence 分段
    assert dict(s["by_channel"]["OCR"]) == {"n": 2, "edited": 2}
    assert dict(s["by_conf"]["0–59"]) == {"n": 2, "edited": 2}
    assert dict(s["by_conf"]["80–100"]) == {"n": 8, "edited": 4}
    assert dict(s["by_conf"]["无"]) == {"n": 2, "edited": 0}  # 联系人没有 confidence
    assert s["choices"][("conflict", "total_amount")] == {"候选 2": 1}
    assert s["choices"][("conflict", "unpaid_amount")] == {"自填": 1}
    assert s["old_rounds"] == 1
    assert s["delivered_ready"] == [80] and len(s["final_ready"]) == 2

    report = sq.render(s)
    assert "| `defendant_name` | 2 | 0 | 0 | 2 | 100% |" in report
    assert "| `defendant_name` | 1 |" in report  # 静默错误
    assert "另有 1 个旧快照没记校验结论" in report and "另有 1 轮作答来自旧快照" in report
    for value in SECRET_VALUES:
        assert value not in report  # 报告只有字段 key 与计数


def test_same_choice_hint(snap):
    rnd = {"answers": {"total_amount": 900}, "pending": {"kind": "conflict", "options": ["900", "1000"]}}
    for _ in range(3):
        _save({"delivered": DELIVERED, "final": DELIVERED, "delivered_review": REVIEW, "decisions": [rnd]})
    report = sq.render(sq.summarize(_cases(snap)))
    assert "| conflict | `total_amount` | 3 | 候选 1 3 | 几乎总选同一个，可考虑改成规则 |" in report
    assert "（律师没改过任何字段）" in report


def test_empty(snap):
    assert "还没有生成过起诉状的案件" in sq.render(sq.summarize(_cases(snap)))


def test_cli_since_and_out(snap, tmp_path, monkeypatch, capsys):
    _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW, "started_at": 1_700_000_000})
    _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW, "started_at": 1_900_000_000})
    out = tmp_path / "report.md"
    monkeypatch.setattr("sys.argv", ["x", str(snap), "--since", "2027-01-01", "--out", str(out)])
    cli.main()
    assert "案件：1 个" in capsys.readouterr().out
    assert "案件：1 个" in out.read_text(encoding="utf-8")


def _report(snap, monkeypatch, capsys, *options: str) -> str:
    monkeypatch.setattr("sys.argv", ["x", str(snap), *options])
    cli.main()
    return capsys.readouterr().out


def _section(report: str, title: str) -> str:
    return report.split(f"\n## {title}")[1].split("\n## ")[0]


UNFILLED = "系统和律师都没填上的字段"


def test_fields_left_blank_by_both(snap, monkeypatch, capsys):
    """两边都空的才算；系统空、律师补了的，和系统有、律师清空了的，仍在「律师改得最多的字段」里，不混进来。"""
    delivered = {
        **DELIVERED,
        "court_district": _node(None),
        "project_site": _node("虚构甲乙项目"),
        "install_address": _node(None),
        "elevator_qty_by_contract": _node(None),  # 审核页不显示：不列
    }
    final = {**delivered, "defendant_legal_rep": _node("张某某"), "project_site": _node(""), "court_district": _node(" ")}
    _save({"delivered": delivered, "final": final})
    final = {**final, "install_address": _node("虚构路 1 号"), "contacts": []}
    _save({"delivered": {**delivered, "contacts": [{"name": {"value": None}, "phone": None}]}, "final": final})
    report = _report(snap, monkeypatch, capsys)

    blank = _section(report, UNFILLED)
    assert "| `court_district` | 2 | 100% | 0 |" in blank
    assert "| `install_address` | 1 | 50% | 0 |" in blank
    assert "| `contacts` | 1 | 50% | 0 |" in blank
    assert "| `penalty_cap` | 2 | 100% | 2 |" in blank  # 模型没返回这一项，也没人填
    for key in ("defendant_legal_rep", "project_site", "defendant_name", "elevator_qty_by_contract"):
        assert f"`{key}`" not in blank
    edited = _section(report, "律师改得最多的字段")
    assert "| `defendant_legal_rep` | 2 | 2 | 0 | 0 | 100% |" in edited
    assert "| `project_site` | 2 | 0 | 2 | 0 | 100% |" in edited
    for value in (*SECRET_VALUES, "虚构路", "虚构甲乙项目", "虚构联系人"):
        assert value not in report


def test_fields_still_to_be_filled_on_both_sides(snap, monkeypatch, capsys):
    """值里还带着【待补充】的单独一列，不并进两边都空；一边空、一边带着的也在这一列，两列合起来不漏。"""
    sentence, filled = "故原告向【待补充】人民法院提起诉讼。", "故原告向虚构区人民法院提起诉讼。"
    pairs = {
        "jurisdiction_text": (sentence, sentence),
        "addressee": ("【待补充】人民法院", None),  # 律师清空了
        "warranty_expiry_sentence": (None, "质保期【待补充】"),  # 律师写了，仍没填上
        "supplement_sentence": (sentence, filled),  # 律师补上了
        "breach_clause_text": (filled, sentence),  # 系统给了，不是两边都没填上
        "court_district": (None, None),
    }
    delivered = {**DELIVERED, **{key: _node(before) for key, (before, _) in pairs.items()}}
    final = {**delivered, **{key: _node(after) for key, (_, after) in pairs.items()}}
    _save({"delivered": delivered, "final": final})
    _save({"delivered": {**delivered, "addressee": _node(None)}, "final": final})
    report = _report(snap, monkeypatch, capsys)
    unfilled = _section(report, UNFILLED)
    assert "| `court_district` | 2 | 100% | 0 | 0 |" in unfilled
    assert "| `penalty_cap` | 2 | 100% | 2 | 0 |" in unfilled
    assert "| `jurisdiction_text` | 0 | 0% | 0 | 2 |" in unfilled
    assert "| `warranty_expiry_sentence` | 0 | 0% | 0 | 2 |" in unfilled
    assert "| `addressee` | 1 | 50% | 0 | 1 |" in unfilled
    assert "supplement_sentence" not in unfilled and "breach_clause_text" not in unfilled
    assert "虚构区" not in report and "故原告" not in report


@pytest.mark.parametrize(
    "damage",
    [
        pytest.param("{张某某", id="不是 JSON"),
        pytest.param("[1]", id="不是一个案件"),
        pytest.param({"started_at": "张某某"}, id="时间不对"),
        pytest.param({"final": ["张某某"]}, id="最终字段不对"),
        pytest.param({"delivered_review": ["张某某"]}, id="校验结论不对"),
        pytest.param({"decisions": ["张某某"]}, id="断点记录不对"),
    ],
)
@pytest.mark.parametrize("options", [(), ("--since", "2027-01-01")], ids=["全部", "按日期"])
def test_damaged_snapshot_is_skipped_and_counted(snap, monkeypatch, capsys, damage, options):
    whole = {"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW, "decisions": DECISIONS}
    _save(whole)
    expected = _report(snap, monkeypatch, capsys, *options)
    assert "读不出" not in expected.split("## ")[0]
    run_id = _save({**whole, **damage} if isinstance(damage, dict) else whole)
    if isinstance(damage, str):
        (snap / "cases" / run_id / "case.json").write_text(damage, encoding="utf-8")
    report = _report(snap, monkeypatch, capsys, *options)
    title, line, *rest = [x for x in report.splitlines() if x]
    assert "1 件" in line and "读不出" in line
    assert [title, *rest] == [x for x in expected.splitlines() if x]  # 其余案件的统计一个数都没变


def test_only_damaged_snapshots(snap, monkeypatch, capsys):
    run_id = _save({"delivered": DELIVERED, "final": FINAL})
    (snap / "cases" / run_id / "case.json").write_text("{", encoding="utf-8")
    assert "1 件" in _report(snap, monkeypatch, capsys)


def test_end_to_end_from_live_flow(snap, monkeypatch):
    """线上流程写出的快照（#162 起记了校验结论与断点候选）直接能统计：律师选了冲突断点的候选、改了被告名称。"""
    fields = {
        "defendant_name": {"value": "虚构甲乙置业有限公司", "src": "《审批表.pdf》"},
        "total_amount": {"value": 1000.0, "src": "《审批表.pdf》"},
        "paid_amount": {"value": 600.0, "src": "《审批表.pdf》"},
        "unpaid_amount": {"value": 300.0, "src": "《审批表.pdf》"},  # 不勾稽 → 冲突断点
    }
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[fields, "说明\n---HIGHLIGHT---\n- 1"]))

    async def go():
        run_log.set_user("lawyer-a")
        files = [{"filename": "审批表.pdf", "text": "审批表 虚构甲乙置业有限公司 1000 600 300"}]
        state = await run_analyze(files, True, "lawyer-a")
        resumed = await run_resume(state.run_id, {"total_amount": 900.0}, "lawyer-a")
        final = {k: dict(v) for k, v in resumed.extracted_fields.items()}
        final["defendant_name"] = {"value": "虚构甲乙置业发展有限公司", "src": "律师填写"}
        await generate(GenerateRequest(validated_json=final, run_id=state.run_id))

    asyncio.run(go())
    s = sq.summarize(_cases(snap))
    assert s["cases"] == 1 and s["with_review"] == 1
    assert s["per_key"]["defendant_name"]["修改"] == 1
    picked = s["choices"][("conflict", "total_amount")]
    assert sum(picked.values()) == 1 and sq.CUSTOM not in picked  # 900 是断点给出的候选（另两项推出的值）
    assert s["delivered_ready"] and s["final_ready"]
    report = sq.render(s)
    for value in SECRET_VALUES:
        assert value not in report


def test_final_readiness_counts_unresolved_conflicts():
    """律师停在断点直接导出、金额仍不勾稽：重新校验仍是冲突，不能显示成就绪（#163 评审）。"""
    base = {
        "total_amount": {"value": 1000.0, "src": "x"},
        "paid_amount": {"value": 600.0, "src": "x"},
        "unpaid_amount": {"value": 300.0, "src": "x"},
    }
    unresolved = sq.final_readiness(base)
    resolved = sq.final_readiness({**base, "unpaid_amount": {"value": 400.0, "src": "律师填写"}})
    assert unresolved is not None and resolved is not None and unresolved < resolved


# ── 审核时长与点开材料（#244）：虚构快照 + 虚构运行日志 ─────────────────────────────
T0 = 1_800_000_000


def _event(run_id: str, event: str, at: float, **data) -> str:
    ts = datetime.fromtimestamp(at, UTC).isoformat(timespec="milliseconds")
    return json.dumps({"ts": ts, "run_id": run_id, "event": event, **data}, ensure_ascii=False)


def _view(run_id: str, at: float, field: str, outcome: str = "ok") -> str:
    return _event(run_id, "source_page_view", at, field=field, page=1, outcome=outcome)


def _write_log(path, lines: list[str]) -> None:
    with open(path, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def test_review_duration_counts_from_first_delivery(snap, tmp_path):
    """停在断点交到审核页即开始计时；续审、刷新再记的 run_state 不重新计时；取第一次生成起诉状。"""
    run_id = _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW})
    other = uuid.uuid4().hex
    log = tmp_path / "logs" / "run_log.jsonl"
    log.parent.mkdir()
    # 按天切分出的旧日志与当天日志一并读取
    _write_log(tmp_path / "logs" / "run_log-2027-01-15.jsonl", [
        _event(run_id, "run_start", T0),
        _event(run_id, "run_state", T0 + 100, pending_kind="conflict"),  # 停在断点：律师已在审核页作答
        _event(other, "run_state", T0 + 50),  # 别的案件
        "这一行不是 JSON",
    ])
    _write_log(log, [
        _event(run_id, "resume", T0 + 400, decided_keys=["total_amount"]),
        _event(run_id, "run_state", T0 + 400, pending_kind=None),  # 续审
        _event(run_id, "run_state", T0 + 500, pending_kind=None),  # 刷新页面
        _event(run_id, "lawyer_edits", T0 + 700, edited=4, fields={}),
        _event(run_id, "lawyer_edits_unavailable", T0 + 9000),  # 之后再次导出：不算
    ])
    logs = sq.load_review_logs({run_id}, str(log))
    assert set(logs) == {run_id}
    assert sq.review_seconds(logs[run_id]) == 600
    s = sq.summarize(_cases(snap), logs)
    assert s["durations"] == [600] and s["no_log"] == 0


def test_percentiles():
    minutes = [m * 60 for m in range(10, 0, -1)]
    assert sq.percentile(minutes, 0.5) == 5.5 * 60
    assert sq.percentile(minutes, 0.9) == pytest.approx(9.1 * 60)
    assert sq.percentile([300], 0.5) == sq.percentile([300], 0.9) == 300


def test_opened_fields_and_silent_errors(snap):
    """点开后修改、点开后未改、未点开、读不到日志的案件单独计数、静默错误中点开过的占比；没导出的案件不计入。"""
    opened = _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW, "generated_at": T0 + 5000})
    unopened = _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW, "generated_at": T0 + 5000})
    no_generate = _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW})  # 日志里缺生成
    _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW})  # 日志已清：一条都没有
    not_exported = _save({"delivered": DELIVERED, "final": None})
    lines = [
        _event(opened, "run_start", T0 - 120),
        _event(opened, "run_state", T0),
        _view(opened, T0 + 60, "defendant_name"),  # 静默错误字段，点开两次后被改
        _view(opened, T0 + 90, "defendant_name"),
        _view(opened, T0 + 120, "total_amount"),  # 点开后没改
        _view(opened, T0 + 130, "contract_no", outcome="not_found"),  # 没看到材料页：不算点开
        _event(opened, "lawyer_edits", T0 + 600),
        _view(opened, T0 + 6000, "elevator_qty"),  # 最后一次导出之后：不算
        _event(unopened, "run_start", T0 - 120),
        _event(unopened, "run_state", T0),
        _event(unopened, "lawyer_edits", T0 + 1200),
        _event(no_generate, "run_start", T0 - 120),
        _event(no_generate, "run_state", T0),
        _view(no_generate, T0 + 60, "defendant_name"),
        _event(not_exported, "run_start", T0 - 120),
        _event(not_exported, "run_state", T0),
        _event(not_exported, "lawyer_edits", T0 + 30),
    ]
    cases = _cases(snap)
    s = sq.summarize(cases, sq.review_logs(lines, {c["run_id"] for c in cases}))
    assert s["cases"] == 4 and s["no_log"] == 2
    assert sorted(s["durations"]) == [600, 1200]  # 没导出的案件不计入
    assert dict(s["opened"]) == {
        "defendant_name": {"cases": 1, "views": 2, "edited": 1},
        "total_amount": {"cases": 1, "views": 1, "edited": 0},
    }
    # 静默错误（defendant_name，四个案件各一个）：有日志的两个里点开过一个；读不到日志的两个单独计数
    assert dict(s["silent_views"]) == {"logged": 2, "opened": 1, "no_log": 2}

    report = sq.render(s)
    assert "整体修改率：审核页字段 28 个，律师改了（补填 / 清空 / 修改）16 个，57%" in report
    assert "被抓到的静默错误：4 个" in report
    assert "审核时长：中位数 15.0 分钟，P90 19.0 分钟（2 个案件）" in report
    assert "## 点开材料后是否修改（仅作字段级参考，界面改版前后不可比）" in report
    assert "| `defendant_name` | 1 | 2 | 1 | 100% |" in report
    assert "| `total_amount` | 1 | 1 | 0 | 0% |" in report
    assert "`contract_no` | 1 |" not in report and "`elevator_qty` | 1 |" not in report
    assert "静默错误中律师点开过材料页的：1 / 2 个（50%）" in report
    assert "另有 2 个案件读不到完整的运行日志（超过运行日志保留期、日志未开启或时间对不上），不计入审核时长" in report
    assert "另有 2 个案件读不到完整的运行日志，未计入本节（其中静默错误 2 个）" in report
    for value in SECRET_VALUES:
        assert value not in report


def _material_view(run_id: str, at: float, field: str | None) -> str:
    return _event(run_id, "field_material_view", at, field=field)


def test_opened_fields_read_workspace_views_and_legacy_source_page_views(snap):
    """审核工作区每次选中字段记一条 field_material_view（#246）；旧日志里的 source_page_view（outcome=ok）照样算点开。"""
    run_id = _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW, "generated_at": T0 + 5000})
    lines = [
        _event(run_id, "run_start", T0 - 120),
        _event(run_id, "run_state", T0),
        _material_view(run_id, T0 + 60, "defendant_name"),
        _material_view(run_id, T0 + 70, "defendant_name"),
        _material_view(run_id, T0 + 80, None),  # 不合规的 key 记为 null：不算
        _view(run_id, T0 + 90, "total_amount"),  # 升级前的旧日志
        _view(run_id, T0 + 95, "contract_no", outcome="not_found"),
        _event(run_id, "lawyer_edits", T0 + 600),
        _material_view(run_id, T0 + 6000, "elevator_qty"),  # 最后一次导出之后：不算
    ]
    s = sq.summarize(_cases(snap), sq.review_logs(lines, {run_id}))
    assert dict(s["opened"]) == {
        "defendant_name": {"cases": 1, "views": 2, "edited": 1},
        "total_amount": {"cases": 1, "views": 1, "edited": 0},
    }
    report = sq.render(s)
    assert "选中字段" in report and "field_material_view" not in report


def test_without_run_log_every_case_is_unknown(snap):
    _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW})
    s = sq.summarize(_cases(snap))
    assert s["no_log"] == 1 and s["durations"] == [] and not s["opened"]
    report = sq.render(s)
    assert "审核时长：无数据" in report and "律师没有点开过任何字段的材料页" in report
    assert "静默错误中律师点开过材料页的：0 / 0 个（—）" in report


def test_cli_reads_run_log(snap, tmp_path, monkeypatch, capsys):
    run_id = _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW})
    _write_log(run_log.RUN_LOG_PATH, [_event(run_id, "run_start", T0 - 120), _event(run_id, "run_state", T0),
                                      _event(run_id, "lawyer_edits", T0 + 600)])
    monkeypatch.setattr("sys.argv", ["x", str(snap)])  # 默认读 RUN_LOG_PATH
    cli.main()
    assert "中位数 10.0 分钟" in capsys.readouterr().out
    elsewhere = tmp_path / "别处" / "run_log.jsonl"
    elsewhere.parent.mkdir()
    _write_log(elsewhere, [_event(run_id, "run_start", T0 - 120), _event(run_id, "run_state", T0),
                           _event(run_id, "lawyer_edits", T0 + 1200)])
    monkeypatch.setattr("sys.argv", ["x", str(snap), "--run-log", str(elsewhere)])
    cli.main()
    assert "中位数 20.0 分钟" in capsys.readouterr().out


def test_review_log_from_live_flow(snap, monkeypatch):
    """线上流程真实写出的运行日志：停在断点交付、刷新、续审、在审核工作区选中字段、生成起诉状，统计能对上。"""
    monkeypatch.setattr(run_log, "RUN_LOG_ENABLED", True)
    fields = {
        "defendant_name": {"value": "虚构甲乙置业有限公司", "src": "《审批表.pdf》"},
        "total_amount": {"value": 1000.0, "src": "《审批表.pdf》"},
        "paid_amount": {"value": 600.0, "src": "《审批表.pdf》"},
        "unpaid_amount": {"value": 300.0, "src": "《审批表.pdf》"},  # 不勾稽 → 冲突断点
    }
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[fields, "说明\n---HIGHLIGHT---\n- 1"]))
    doc = fitz.open()
    doc.new_page(width=200, height=200)
    scan = {"filename": "虚构合同扫描件.pdf", "identified_type": "未知", "text": "", "is_scanned": True,
            "page_count": 1, "file_id": file_store.put(doc.tobytes())}

    async def go() -> str:
        run_log.set_user("lawyer-a")
        files = [{"filename": "审批表.pdf", "text": "审批表 虚构甲乙置业有限公司 1000 600 300"}, scan]
        state = await run_analyze(files, True, "lawyer-a")
        assert state.pending is not None  # 停在断点交付
        await get_case(state.run_id, "lawyer-a")  # 刷新页面
        resumed = await run_resume(state.run_id, {"total_amount": 900.0}, "lawyer-a")
        await material_view(state.run_id, MaterialViewRequest(field="defendant_name"))
        final = {k: dict(v) for k, v in resumed.extracted_fields.items()}
        final["defendant_name"] = {"value": "虚构甲乙置业发展有限公司", "src": "律师填写"}
        await generate(GenerateRequest(validated_json=final, run_id=state.run_id))
        return state.run_id

    run_id = asyncio.run(go())
    raw = [json.loads(line) for line in Path(run_log.RUN_LOG_PATH).read_text(encoding="utf-8").splitlines()]
    states = [datetime.fromisoformat(r["ts"]).timestamp() for r in raw
              if r["event"] == "run_state" and r["run_id"] == run_id]
    # 交付、刷新、续审各一条；选中字段时 material-view 只核对会话归属、不取案件状态，不记 run_state（#331）
    assert len(states) == 3
    assert sum(1 for r in raw if r["event"] == "run_start" and r["run_id"] == run_id) == 1  # 日志完整的锚点
    cases = _cases(snap)
    logs = sq.load_review_logs({run_id})
    assert logs[run_id].delivered_at == min(states)
    s = sq.summarize(cases, logs)
    assert len(s["durations"]) == 1 and s["no_log"] == 0
    assert dict(s["opened"]) == {"defendant_name": {"cases": 1, "views": 1, "edited": 1}}
    assert dict(s["silent_views"]) == {"logged": 1, "opened": 1}


# ── 日志完整以 run_start 为锚（#244 评审）：刷新、续审也记 run_state，交付当天的日志被清掉时不能拿它们顶替 ──


def test_refresh_without_run_start_is_no_log(snap):
    """只读到后来刷新留下的 run_state 与生成：交付那条已不在，不能当成交到审核页。"""
    run_id = _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW})
    lines = [
        _event(run_id, "run_state", T0 + 86400),  # 第 1 天刷新
        _view(run_id, T0 + 86400 + 60, "contract_no"),
        _event(run_id, "lawyer_edits", T0 + 2 * 86400),  # 第 2 天生成
    ]
    s = sq.summarize(_cases(snap), sq.review_logs(lines, {run_id}))
    assert s["no_log"] == 1 and s["durations"] == [] and not s["opened"]


def _write_days(path: str, days: dict) -> None:
    """按「UTC 日期 → 日志行」写按天切分的日志文件（命名同 run_log 的切分规则）。"""
    stem, ext = os.path.splitext(path)
    for day, lines in days.items():
        _write_log(f"{stem}-{day.isoformat()}{ext}", lines)


def _at(day, hour: int) -> float:
    return datetime(day.year, day.month, day.day, hour, tzinfo=UTC).timestamp()


def test_purged_delivery_day_is_no_log(snap, tmp_path):
    """真实的 run_log.purge_old 删掉交付当天的日志后，案件算读不到日志；不删时按交付当天计时。"""
    run_id = _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW})
    path = str(tmp_path / "logs" / "run_log.jsonl")
    os.makedirs(os.path.dirname(path))
    today = datetime.now(UTC).date()
    d0, d1, d2 = (today - timedelta(days=n) for n in (91, 90, 89))
    _write_days(path, {
        d0: [_event(run_id, "run_start", _at(d0, 1)), _event(run_id, "run_state", _at(d0, 2)),
             _view(run_id, _at(d0, 3), "contract_no")],
        d1: [_event(run_id, "run_state", _at(d1, 2))],  # 刷新
        d2: [_event(run_id, "lawyer_edits", _at(d2, 2))],
    })
    cases = _cases(snap)
    s = sq.summarize(cases, sq.load_review_logs({run_id}, path))
    assert s["durations"] == [48 * 3600] and s["no_log"] == 0
    assert dict(s["opened"]) == {"contract_no": {"cases": 1, "views": 1, "edited": 1}}

    assert run_log.purge_old(90, path) == 1  # 只删最旧那一整天：交付当天
    s = sq.summarize(cases, sq.load_review_logs({run_id}, path))
    assert s["no_log"] == 1 and s["durations"] == [] and not s["opened"]


def test_purged_first_generate_is_no_log(snap, tmp_path):
    """第一次生成也落在被删的那天，之后刷新、重新导出：读到的只有后来的记录，同样算读不到日志。"""
    run_id = _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW})
    path = str(tmp_path / "logs" / "run_log.jsonl")
    os.makedirs(os.path.dirname(path))
    today = datetime.now(UTC).date()
    d0, d1 = today - timedelta(days=91), today - timedelta(days=90)
    _write_days(path, {
        d0: [_event(run_id, "run_start", _at(d0, 1)), _event(run_id, "run_state", _at(d0, 2)),
             _event(run_id, "lawyer_edits", _at(d0, 3))],
        d1: [_event(run_id, "run_state", _at(d1, 2)), _event(run_id, "lawyer_edits", _at(d1, 3))],
    })
    run_log.purge_old(90, path)
    s = sq.summarize(_cases(snap), sq.load_review_logs({run_id}, path))
    assert s["no_log"] == 1 and s["durations"] == []


def test_invalid_duration_is_no_log(snap):
    """第一次生成早于记到的第一条 run_state（时钟回拨等）：时长无效，算读不到日志，点开也不计入。"""
    bad = _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW})
    good = _save({"delivered": DELIVERED, "final": FINAL, "delivered_review": REVIEW})
    lines = [
        _event(bad, "run_start", T0),
        _event(bad, "lawyer_edits", T0 + 100),
        _event(bad, "run_state", T0 + 600),
        _view(bad, T0 + 50, "defendant_name"),
        _event(good, "run_start", T0),
        _event(good, "run_state", T0 + 60),
        _event(good, "lawyer_edits", T0 + 660),
    ]
    cases = _cases(snap)
    s = sq.summarize(cases, sq.review_logs(lines, {bad, good}))
    assert s["durations"] == [600] and s["no_log"] == 1 and not s["opened"]
    assert len(s["durations"]) + s["no_log"] == len(cases)
    assert dict(s["silent_views"]) == {"logged": 1, "opened": 0, "no_log": 1}
