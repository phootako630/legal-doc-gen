# 律师已确认 / 改过的判断（#221）：三种律师写回出处都算，只看出处、不看值；非律师出处、src 缺失、非 dict 都不算。
# 字段取值全部虚构。
import ast
from pathlib import Path

import pytest

from app.agent.nodes import _apply_decisions
from app.services import derived_fields
from app.services.extraction import _SRC_REWRITE_MARK_KEYS
from app.services.lawyer_source import (
    LAWYER_SRC_PREFIX,
    is_lawyer_confirmed,
    is_lawyer_src,
    without_old_location,
)
from app.services.validators import check_elevator_qty

LAWYER_SRCS = [
    "律师确认",
    "律师确认修改",
    "律师人工确认修改",
    "律师确认：系统提问时留空",
    "律师确认修改：冲突确认时留空",
    "律师确认：暂不确定，待补充",  # 以下两句是 #589 之前存下的案件写的，照样认得出
    "律师确认修改：冲突确认时留空，待补充",
]


@pytest.mark.parametrize("src", LAWYER_SRCS)
def test_lawyer_write_back_srcs(src):
    assert is_lawyer_src(src)
    assert is_lawyer_confirmed({"value": "12", "src": src})


@pytest.mark.parametrize(
    "src",
    [
        "《某电梯安装合同.pdf》第3页第二条",
        "《某审批表.pdf》第1页（OCR识别，请核实）",
        "按律师规则取盖章页记载的最晚日期",  # 出处中间提到「律师」不算
        " 律师确认",  # 不去空白，同改动前
        "",
        None,
    ],
)
def test_non_lawyer_srcs(src):
    assert not is_lawyer_src(src)
    assert not is_lawyer_confirmed({"value": "12", "src": src})


@pytest.mark.parametrize(
    "node", [None, "律师确认", 12, ["律师确认"], {}, {"value": "12"}]
)
def test_missing_src_or_not_dict(node):
    assert not is_lawyer_confirmed(node)


@pytest.mark.parametrize("value", [None, "", "  "])
def test_cleared_value_still_lawyer_confirmed(value):
    # 律师清空了值（审核页删掉 / 断点里留空）也算律师已确认：派生字段不覆盖、断点不重问
    assert is_lawyer_confirmed({"value": value, "src": "律师人工确认修改"})


def test_conflict_decision_write_back_counts():
    fields = _apply_decisions(
        {"elevator_qty": {"value": "6", "src": "《某合同.pdf》第2页"}},
        {"elevator_qty": "5"},
    )
    assert is_lawyer_confirmed(fields["elevator_qty"])
    fields = _apply_decisions({}, {"payable_ratio": "95%"})
    assert is_lawyer_confirmed(fields["payable_ratio"])


@pytest.mark.parametrize("value", [None, "", "  "])
def test_conflict_decision_left_blank_says_so(value):
    for fields in ({"unpaid_amount": {"value": 1, "src": "《虚构审批表.pdf》第1页"}}, {}):
        node = _apply_decisions(fields, {"unpaid_amount": value})["unpaid_amount"]
        assert node["src"] == "律师确认修改：冲突确认时留空" and is_lawyer_confirmed(node)
    assert _apply_decisions({}, {"unpaid_amount": 0})["unpaid_amount"]["src"] == "律师确认修改"


def test_old_location_dropped_only_from_lawyer_nodes():
    marks = {"channel": "ocr", "unrecognized_standard": True, "strategic_ref": True, "quoted": True}
    node = {"value": "虚构值", "src": "律师人工确认修改", "page": 3, "anchor": "旧", "anchor_literal": True,
            "source_file": "虚构合同.pdf", "source_candidates": ["虚构合同.pdf"], "verified": True, "confidence": 90,
            **dict.fromkeys(_SRC_REWRITE_MARK_KEYS, "旧记号"), **marks}
    assert without_old_location(node) == {"value": "虚构值", "src": "律师人工确认修改", **marks}
    assert "page" in node  # 不改传入的字段
    extracted = {**node, "src": "《虚构合同.pdf》第3页"}
    assert without_old_location(extracted) is extracted
    assert without_old_location("虚构值") == "虚构值"


def test_qty_check_needs_value_beyond_src():
    # 「需处理」清单的「请留意」要写「律师已确认按 N 台」，值由 check_elevator_qty 自己再看：清空按未确认，仍判冲突
    cleared = check_elevator_qty(6, 5, None, final_qty="", final_src="律师人工确认修改")
    assert not cleared.passed and "律师已确认" not in cleared.message
    confirmed = check_elevator_qty(
        6, 5, None, final_qty="5", final_src="律师人工确认修改"
    )
    assert confirmed.passed and "律师已确认按 5 台" in confirmed.message


def test_derived_srcs_never_start_like_a_lawyer_edit():
    """
    系统自己写的派生字段出处不能以「律师」开头：会被当成律师填的值，之后不再重推（PR #430 评审）。
    直接查 derived_fields.py 里的字符串：除 docstring、f-string 中段和拿来比对的（startswith 的参数）外，都不能以「律师」开头。
    从上游字段照抄来的出处不在此列（#433）。
    """
    tree = ast.parse(Path(derived_fields.__file__).read_text(encoding="utf-8"))
    skipped = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    skipped |= {id(part) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for part in n.values[1:]}
    skipped |= {
        id(arg) for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "startswith"
        for arg in n.args
    }
    offenders = [
        f"第 {n.lineno} 行：{n.value[:20]}"
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
        and id(n) not in skipped and n.value.startswith(LAWYER_SRC_PREFIX)
    ]
    assert not offenders, "系统写的出处不能以「律师」开头，改成「按律师规则：……」：" + "；".join(offenders)
