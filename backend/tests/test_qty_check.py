# 台数核对（律师补充确认单第 2 题）：VGE 家用电梯计数 + 合同与验收报告台数不一致时的断点
import asyncio
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.agent.runner import run_analyze, run_resume
from app.services import file_store
from app.services.complaint_renderer import render_complaint
from app.services.equipment_list import count_vge_units

_MD_TABLE = """第四部分 合同计价清单
| 序号 | 设备名称 | 型号 | 载重 (kg) | 数量 (台) | 单价 |
| :---: | :---: | :---: | :---: | :---: | :---: |
| 1 | 住宅电梯 | LGE-S1000 | 1000 | 10 | 28720 |
| 2 | 家用电梯 | VGE-320 | 320 | 1 | 50000 |
| 3 | 商业电梯 | HGE-S1600 | 1600 | 4 | 31520 |
"""
_HTML_TABLE = (
    "<table><tr><td>序号</td><td>型号</td><td>台数</td></tr>"
    "<tr><td>1</td><td>VGE-A</td><td>2</td></tr>"
    "<tr><td>2</td><td>LGE-B</td><td>3</td></tr></table>"
)


def test_count_vge_markdown():
    assert count_vge_units(_MD_TABLE) == (1, True)


def test_count_vge_html():
    assert count_vge_units(_HTML_TABLE) == (2, True)


def test_count_vge_absent():
    assert count_vge_units("型号 LGE-S1000 数量 10") == (0, False)


def test_count_vge_seen_but_unparsed():
    # 横排表认不出列：只报告出现过 VGE，台数交律师
    assert count_vge_units("| 编号 | 2#DT1 |\n| 型号规格 | VGE-320 |") == (0, True)


# 文字版 PDF 的设备清单（#112）：空格 / 制表符对齐的纯文字，虚构
_PLAIN_TABLE = """二、设备清单
序号  型号      层站      台数
1    HGP       18/18/18  3
2    VGE-2     3/3/3     1
合计                     4
"""


def test_count_vge_plain_text_space_aligned():
    # 层站「3/3/3」「18/18/18」不能当台数；合计行不重复计
    assert count_vge_units(_PLAIN_TABLE) == (1, True)


def test_count_vge_plain_text_tab_separated():
    text = "序号\t型号\t载重\t数量\n1\tVGE 320\t320\t2台\n2\tLGE-1000\t1000\t5台\n"
    assert count_vge_units(text) == (2, True)


def test_count_vge_plain_text_misaligned_row_not_guessed():
    # VGE 行切出的列数与表头不同（层站与台数粘在一起）：不猜，交给律师
    text = "序号  型号      层站      台数\n1    VGE-2     3/3/3 1\n"
    assert count_vge_units(text) == (0, True)


def test_count_vge_plain_text_partial_count_not_returned():
    # 第一行对齐、第二行单空格切不出列：只数到一部分，不能当完整结果（#137 评审）
    text = "序号  型号      层站      台数\n1    VGE-2     3/3/3     1\n2 VGE-320 3/3/3 1\n"
    assert count_vge_units(text) == (0, True)


def test_count_vge_plain_text_prose_after_table_ignored():
    # 表格之后的正文提到 VGE 不算一行清单
    text = _PLAIN_TABLE + "说明：VGE 型号为家用电梯，无需取得监督检验报告。\n"
    assert count_vge_units(text) == (1, True)


_SIGNED_PAGE = "甲方（盖章）\n乙方（盖章）：某电梯公司\n签订日期：2024年2月26日"


def _run(monkeypatch, extracted, files, ocr=None):
    monkeypatch.setattr(
        nodes_mod,
        "chat",
        AsyncMock(side_effect=[extracted, "无\n---HIGHLIGHT---\n"]),
    )
    if ocr is not None:
        monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
    return asyncio.run(run_analyze(files, True))


def _qty(contract, acceptance):
    return {
        "elevator_qty_by_contract": {"value": contract, "src": "《合同》"},
        "elevator_qty_by_acceptance": {"value": acceptance, "src": "《验收报告》"},
        # 条款与签章页信息齐全，不触发条款 / 签章页 OCR
        "contract_sign_date": {"value": "2024年2月26日", "src": "《合同》盖章页"},
        "contract_party_b": {"value": "某电梯公司", "src": "《合同》盖章页"},
        "payment_clause_text": {"value": "x", "src": "《合同》"},
        "breach_interest_rate_text": {"value": "x", "src": "《合同》"},
        "dispute_clause_text": {"value": "向工程所在地法院起诉", "src": "《合同》"},
    }


def test_vge_explains_difference_no_pause(monkeypatch):
    # 合同 15 台含 VGE 1 台，验收报告 14 台 → 不暂停，按 14 台并提醒家用电梯
    files = [{"filename": "合同.docx", "identified_type": "合同", "text": _MD_TABLE}]
    extracted = _qty(15, 14)
    extracted["elevator_qty_by_contract"]["value"] = 15
    state = _run(monkeypatch, extracted, files)
    assert state.pending is None
    f = state.extracted_fields
    assert f["elevator_qty_vge"]["value"] == 1
    assert f["elevator_qty"]["value"] == 14
    assert "家用电梯" in f["elevator_qty"]["src"]
    assert f["elevator_qty_contract"]["value"] == 15
    # 校验面板写明差额是家用电梯（#208）
    qty = next(v for v in state.validations if v["key"] == "qty_consistency")
    assert "VGE 家用电梯 1 台" in qty["message"] and "以验收报告" not in qty["message"]


def _qty_message(state) -> str:
    return next(v["message"] for v in state.validations if v["key"] == "qty_consistency")


def test_lawyer_picks_contract_qty_panel_follows(monkeypatch):
    # 合同 15、报告 12、没有 VGE：律师在台数断点选 15 后，起诉状写 15 台，
    # 校验面板写「律师已确认按 15 台」，不再写「以验收报告 12 台为准」（#208）
    files = [{"filename": "合同.docx", "identified_type": "合同", "text": "无设备清单"}]
    state = _run(monkeypatch, _qty(15, 12), files)
    assert state.pending is not None and state.pending.field_keys == ["elevator_qty"]
    resumed = asyncio.run(run_resume(state.run_id, {"elevator_qty": "15"}))
    assert resumed.pending is None
    msg = _qty_message(resumed)
    assert "律师已确认按 15 台" in msg and "合同 15 台" in msg and "验收报告 12 台" in msg
    assert "以验收报告" not in msg
    assert "15台电梯均于" in render_complaint(resumed.extracted_fields)


def test_text_contract_plain_list_vge_no_pause(monkeypatch):
    # 文字版合同的设备清单是空格对齐的纯文字（#112）：合同 4 台含 VGE 1 台、验收 3 台 → 不再停在台数断点
    files = [{"filename": "合同.pdf", "identified_type": "合同", "text": _PLAIN_TABLE}]
    state = _run(monkeypatch, _qty(4, 3), files)
    assert state.pending is None
    f = state.extracted_fields
    assert f["elevator_qty_vge"]["value"] == 1
    assert f["elevator_qty"]["value"] == 3


def test_mismatch_pauses_then_lawyer_decides(monkeypatch):
    files = [{"filename": "合同.docx", "identified_type": "合同", "text": "无设备清单"}]
    state = _run(monkeypatch, _qty(15, 13), files)
    assert state.pending is not None
    assert state.pending.field_keys == ["elevator_qty"]
    assert state.pending.options == ["13", "15"]
    assert "补充协议" in state.pending.question and "漏传" in state.pending.question

    resumed = asyncio.run(run_resume(state.run_id, {"elevator_qty": "13"}))
    assert resumed.pending is None
    assert resumed.extracted_fields["elevator_qty"]["value"] == "13"
    assert resumed.extracted_fields["elevator_qty"]["src"] == "律师确认"


@pytest.mark.parametrize("blank", ["", "  ", None])
def test_mismatch_left_blank_stays_missing(monkeypatch, blank):
    # 律师在台数断点留空：写【待补充】，不拿没人确认过的验收报告台数顶上，也不再停下来问（#545）。
    # 「使用说明」页（frontend/src/components/guide/LawyerGuide.tsx「回答提问」）照此告诉律师，改了这里要一起改
    files = [{"filename": "合同.docx", "identified_type": "合同", "text": "无设备清单"}]
    extracted = _qty(15, 13)
    extracted["elevator_qty"] = {"value": 13, "src": "《验收报告》"}  # 模型预填的值也不能留下
    state = _run(monkeypatch, extracted, files)
    assert state.pending is not None and state.pending.field_keys == ["elevator_qty"]
    assert "提交时让输入框空着，该处写【待补充】" in state.pending.question  # 输入框预填 13，不改就提交会记成律师确认

    resumed = asyncio.run(run_resume(state.run_id, {"elevator_qty": blank}))
    assert resumed.pending is None
    assert resumed.extracted_fields["elevator_qty"] == {"value": None, "src": "律师确认：暂不确定，待补充"}
    text = render_complaint(resumed.extracted_fields)
    assert "【待补充】台电梯均于" in text and "13台" not in text
    # 校验面板的说明与起诉状一致
    msg = _qty_message(resumed)
    assert "起诉状写【待补充】" in msg and "按验收报告" not in msg


# 文字版清单里 VGE 行切出的列数与表头不同：台数数不准（虚构）
_MISALIGNED_VGE = "序号  型号      层站      台数\n1    VGE-2     3/3/3 1\n"


def test_vge_not_explaining_difference_pauses_with_note(monkeypatch):
    # 合同 15 台含 VGE 1 台，验收报告只有 12 台：差额不是家用电梯，照样暂停，问题末尾附 VGE 台数
    files = [{"filename": "合同.pdf", "identified_type": "合同", "text": _MD_TABLE}]
    state = _run(monkeypatch, _qty(15, 12), files)
    assert state.pending is not None and state.pending.field_keys == ["elevator_qty"]
    assert "另：合同中有 VGE 型号（家用电梯，无需验收报告）1 台。" in state.pending.question
    assert "补充协议" in state.pending.question


def test_vge_uncounted_pauses_and_asks_to_check(monkeypatch):
    # VGE 行实际 1 台、正好等于差额（4 − 3），但台数数不准：不猜是家用电梯，暂停并请律师核对 VGE 台数
    files = [{"filename": "合同.pdf", "identified_type": "合同", "text": _MISALIGNED_VGE}]
    state = _run(monkeypatch, _qty(4, 3), files)
    assert state.pending is not None and state.pending.field_keys == ["elevator_qty"]
    assert "台数请核对" in state.pending.question
    assert "补充协议" in state.pending.question


def test_vge_seen_but_uncounted_marks_pending_review(monkeypatch):
    files = [{"filename": "合同.pdf", "identified_type": "合同", "text": _MISALIGNED_VGE}]
    state = _run(monkeypatch, _qty(4, 3), files)
    vge = state.extracted_fields["elevator_qty_vge"]
    assert vge["value"] is None and "待核实" in vge["src"]


def test_mismatch_ocrs_rest_of_scanned_contract(monkeypatch):
    # 扫描合同只 OCR 过前 2 页 → 补读剩余页找到设备清单（第 3 页）
    fid = file_store.put(b"%PDF-fake")
    files = [
        {
            "filename": "合同.pdf",
            "identified_type": "合同",
            "is_scanned": True,
            "file_id": fid,
            "page_count": 3,
            # 第 1 页（盖章页）已识别：签约日期能在原文锚定，不再触发签章页 OCR（#150）
            "text": _SIGNED_PAGE,
            "pages": [{"page": 1, "text": _SIGNED_PAGE}],
        }
    ]

    async def fake_ocr(_pdf, n):
        return _MD_TABLE if n == 3 else "正文"

    ocr = AsyncMock(side_effect=fake_ocr)
    state = _run(monkeypatch, _qty(15, 14), files, ocr=ocr)
    assert state.pending is None
    assert ocr.await_count == 2  # 补读第 2、3 页
    assert state.extracted_fields["elevator_qty_vge"]["value"] == 1


def test_resume_does_not_repeat_ocr(monkeypatch):
    # 断点恢复时 LangGraph 从头重跑被打断的节点：OCR 在断点之前的节点里做完，
    # 律师作答后不会再识别一遍（#70 验收标准）
    fid = file_store.put(b"%PDF-fake")
    files = [
        {
            "filename": "合同.pdf",
            "identified_type": "合同",
            "is_scanned": True,
            "file_id": fid,
            "page_count": 3,
            "text": _SIGNED_PAGE,
            "pages": [{"page": 1, "text": _SIGNED_PAGE}],
        }
    ]
    ocr = AsyncMock(return_value="正文，无设备清单")
    state = _run(monkeypatch, _qty(15, 13), files, ocr=ocr)
    assert state.pending is not None and state.pending.field_keys == ["elevator_qty"]
    before = ocr.await_count
    assert before > 0

    resumed = asyncio.run(run_resume(state.run_id, {"elevator_qty": "13"}))
    assert resumed.pending is None
    assert ocr.await_count == before


# 没有验收报告台数（新案卷核对）：签约台数不能证明已验收，不自动写进「N 台均于……验收合格」，
# 暂停请律师确认；问题里列出各来源台数及原出处，并区分「没有报告」与「报告没数出台数」
def _no_acceptance(approval, contract):
    extracted = _qty(contract, None)
    extracted.pop("elevator_qty_by_acceptance")
    extracted["elevator_qty_by_approval"] = {"value": approval, "src": "《审批表.pdf》签约台数"}
    extracted["elevator_qty_by_contract"]["src"] = "《合同.pdf》第二条（OCR识别，请核实）"
    return extracted


def test_no_acceptance_report_pauses_with_sources(monkeypatch):
    files = [{"filename": "合同.docx", "identified_type": "合同", "text": "无设备清单"}]
    state = _run(monkeypatch, _no_acceptance(8, 8), files)
    p = state.pending
    assert p is not None and p.field_keys == ["elevator_qty"]
    assert p.options == ["8"]  # 两个来源一致只给一个候选
    assert "材料中没有验收报告" in p.question
    assert "审批表写 8 台：《审批表.pdf》签约台数" in p.question
    assert "合同写 8 台：《合同.pdf》第二条（OCR识别，请核实）" in p.question
    assert "提交时让输入框空着，该处写【待补充】" in p.question
    assert not state.extracted_fields.get("elevator_qty", {}).get("value")  # 暂停前不自动填

    resumed = asyncio.run(run_resume(state.run_id, {"elevator_qty": "8"}))
    assert resumed.pending is None
    assert resumed.extracted_fields["elevator_qty"] == {"value": "8", "src": "律师确认"}


def test_no_acceptance_unanswered_stays_missing(monkeypatch):
    files = [{"filename": "合同.docx", "identified_type": "合同", "text": "无设备清单"}]
    state = _run(monkeypatch, _no_acceptance(8, 8), files)
    resumed = asyncio.run(run_resume(state.run_id, {"elevator_qty": ""}))  # 律师没选、直接继续
    assert not (resumed.extracted_fields.get("elevator_qty") or {}).get("value")  # 宁缺勿造：留【待补充】


def test_uploaded_report_not_counted_keeps_reason():
    fields = _no_acceptance(6, 8)
    fields["elevator_qty_by_acceptance"] = {
        "value": None,
        "src": "扫描验收报告未识别（扫描识别页数已达上限，可能不全）",
    }
    files = [{"filename": "验收报告.pdf", "identified_type": "验收报告"}]
    p = nodes_mod._qty_without_acceptance_pending(fields, files)
    assert p is not None and p["options"] == ["6", "8"]
    assert p["question"].startswith(
        "已上传验收报告，但没有数出验收台数（扫描验收报告未识别（扫描识别页数已达上限，可能不全））"
    )
    assert "没有验收报告" not in p["question"]


def test_no_acceptance_pause_skipped_when_not_needed():
    base = _no_acceptance(8, 8)
    assert nodes_mod._qty_without_acceptance_pending({**base, "elevator_qty": {"value": "8", "src": "律师确认"}}, []) is None
    with_report = {**base, "elevator_qty_by_acceptance": {"value": 8, "src": "《验收报告》"}}
    assert nodes_mod._qty_without_acceptance_pending(with_report, []) is None
    bare = {k: v for k, v in base.items() if not k.startswith("elevator_qty")}
    assert nodes_mod._qty_without_acceptance_pending(bare, []) is None  # 没有任何台数：不问，留【待补充】


def test_model_prefilled_qty_without_acceptance_still_asks(monkeypatch):
    # 抽取模型预填了 elevator_qty（实为签约台数）、没有验收台数：不能绕过律师确认（#168 复审）。
    # 预填值在派生时清空；停在断点或律师没作答时，起诉状都留【待补充】，不写「8 台电梯均于……验收合格」
    files = [{"filename": "合同.docx", "identified_type": "合同", "text": "无设备清单"}]
    extracted = _no_acceptance(8, 8)
    extracted["elevator_qty"] = {"value": 8, "src": "《审批表.pdf》签约台数"}
    state = _run(monkeypatch, extracted, files)
    p = state.pending
    assert p is not None and p.field_keys == ["elevator_qty"] and p.options == ["8"]
    assert "审批表写 8 台：《审批表.pdf》签约台数" in p.question
    # 律师停在断点直接导出：渲染时重新派生，预填值被清掉
    assert "8 台电梯均于" not in render_complaint(state.extracted_fields)

    resumed = asyncio.run(run_resume(state.run_id, {"elevator_qty": ""}))
    assert resumed.pending is None
    assert resumed.extracted_fields["elevator_qty"]["value"] is None
    assert "8 台电梯均于" not in render_complaint(resumed.extracted_fields)


def _qty_check_of(state) -> dict:
    return next(v for v in state.validations if v["key"] == "qty_consistency")


def test_no_acceptance_lawyer_picks_qty_no_second_conflict_pause(monkeypatch):
    # 没有验收报告、审批表 6 台 vs 合同 5 台：律师在台数断点选定后即不算冲突（维护者决定，#213；律师未明确，待确认单（十一）第 15 题），
    # validate 不再因台数冲突再停一次；面板写「律师已确认按 5 台」并保留各来源台数，起诉状不标高亮冲突
    files = [{"filename": "合同.docx", "identified_type": "合同", "text": "无设备清单"}]
    state = _run(monkeypatch, _no_acceptance(6, 5), files)
    assert state.pending is not None and state.pending.kind == "confirm"
    assert state.pending.options == ["6", "5"]

    resumed = asyncio.run(run_resume(state.run_id, {"elevator_qty": "5"}))
    assert resumed.pending is None
    assert resumed.extracted_fields["elevator_qty"] == {"value": "5", "src": "律师确认"}
    qty = _qty_check_of(resumed)
    assert qty["passed"] is True and qty["needs_review"] is True
    assert qty["message"] == "台数不一致：审批表 6 台；合同 5 台。律师已确认按 5 台。"
    out = render_complaint(resumed.extracted_fields)
    assert "5台电梯均于" in out and "【高亮冲突：5】" not in out


def test_no_acceptance_unanswered_conflict_then_lawyer_sets_qty(monkeypatch):
    # 律师在台数断点没选：仍判冲突、暂停（回归）；在冲突断点定了台数（「律师确认修改」）后不再标冲突
    files = [{"filename": "合同.docx", "identified_type": "合同", "text": "无设备清单"}]
    state = _run(monkeypatch, _no_acceptance(6, 5), files)
    conflict = asyncio.run(run_resume(state.run_id, {"elevator_qty": ""}))
    p = conflict.pending
    assert p is not None and p.kind == "conflict" and "elevator_qty" in p.field_keys
    assert _qty_check_of(conflict)["passed"] is False

    resumed = asyncio.run(run_resume(conflict.run_id, {"elevator_qty": "6"}))
    assert resumed.pending is None
    assert resumed.extracted_fields["elevator_qty"]["src"] == "律师确认修改"
    qty = _qty_check_of(resumed)
    assert qty["passed"] is True and qty["message"].endswith("律师已确认按 6 台。")
    out = render_complaint(resumed.extracted_fields)
    assert "6台电梯均于" in out and "【高亮冲突：6】" not in out
