# 律师已确认 / 改过的判断（#221）：三种律师写回出处都算，只看出处、不看值；非律师出处、src 缺失、非 dict 都不算。
# 字段取值全部虚构。
import pytest

from app.agent.nodes import _apply_decisions
from app.services.lawyer_source import is_lawyer_confirmed, is_lawyer_src
from app.services.validators import check_elevator_qty

LAWYER_SRCS = [
    "律师确认",
    "律师确认修改",
    "律师人工确认修改",
    "律师确认：暂不确定，待补充",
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
    # 律师清空了值（审核页删掉 / 断点选暂不确定）也算律师已确认：派生字段不覆盖、断点不重问
    assert is_lawyer_confirmed({"value": value, "src": "律师人工确认修改"})


def test_conflict_decision_write_back_counts():
    fields = _apply_decisions(
        {"elevator_qty": {"value": "6", "src": "《某合同.pdf》第2页"}},
        {"elevator_qty": "5"},
    )
    assert is_lawyer_confirmed(fields["elevator_qty"])
    fields = _apply_decisions({}, {"payable_ratio": "95%"})
    assert is_lawyer_confirmed(fields["payable_ratio"])


def test_qty_check_needs_value_beyond_src():
    # 校验面板要「律师已确认按 N 台」，值由 check_elevator_qty 自己再看：清空按未确认，仍判冲突
    cleared = check_elevator_qty(6, 5, None, final_qty="", final_src="律师人工确认修改")
    assert not cleared.passed and "律师已确认" not in cleared.message
    confirmed = check_elevator_qty(
        6, 5, None, final_qty="5", final_src="律师人工确认修改"
    )
    assert confirmed.passed and "律师已确认按 5 台" in confirmed.message
