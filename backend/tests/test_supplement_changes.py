# 「补充材料后有变化」（#598）怎样算变了，以及断点问题怎样算没变：两组纯函数。取值均为虚构。
import pytest

from app.services.breakpoint_answers import kept_answer, previous_values, with_answer
from app.services.supplement_changes import (
    filled_later,
    supplement_changes,
    system_values,
)


def _changed(key: str, old, new) -> bool:
    return bool(supplement_changes({key: old}, {key: new}, {}))


@pytest.mark.parametrize("key, old, new", [
    ("total_amount", "894934", "894,934.00元"),
    ("total_amount", "90万元", "900000"),
    ("unpaid_amount", "45000", "45,000.00元"),
    ("total_amount", "￥１００", "100.0"),
    ("acceptance_latest_date", "2023年5月1日", "2023-05-01"),
    ("elevator_qty", "3", "3台"),
    ("contract_no", "XX9000050-A", "ＸＸ9000050 － A"),
    ("project_site", "虚构市（梧桐路）1号", "虚构市 梧桐路１号。"),
    ("payment_clause_text", "验收合格后，支付100000元。", "验收合格后支付 100,000.00 元"),
    ("breach_interest_rate_text", "每日5.0%", "每日 5％"),
    ("payment_clause_text", "于2023年5月1日付清", "于2023-05-01付清"),
    ("contacts", "张三（138）", "张三(138)"),
    ("contract_title", None, " "),
])
def test_only_the_writing_differs(key, old, new):
    assert not _changed(key, old, new)


@pytest.mark.parametrize("key, old, new", [
    ("total_amount", "90万元", "90元"),
    ("total_amount", "100", "100.01"),
    ("unpaid_amount", "-5", "5"),
    ("breach_interest_rate_text", "每日1.5%", "每日15%"),
    ("breach_interest_rate_text", "5%", "5‰"),
    ("payment_clause_location", "第12.1条", "第121条"),
    ("payment_clause_location", "第4.10条", "第4.1条"),
    ("project_site", "1、2栋", "12栋"),
    ("project_site", "3-5号楼", "35号楼"),
    ("contract_no", "XX900005-01", "XX90000501"),
    ("contract_no", "0012", "12"),
    ("elevator_qty", "3", "13"),
    ("acceptance_latest_date", "2023年5月1日", "2023年5月11日"),
    ("contract_title", "", "虚构安装合同"),
    ("contract_title", "虚构安装合同", None),
])
def test_really_different(key, old, new):
    assert _changed(key, old, new)


def test_lawyer_values_decide_what_is_listed():
    old = {"a": "1", "b": "1", "c": "1", "d": "1", "e": "1"}
    new = {"a": "2", "b": "2", "c": "1", "d": "2", "e": "2", "new": "9"}
    edits = {"b": "3", "c": "3", "d": "2", "e": ""}
    listed = [(c.key, c.old, c.new, c.lawyer_value) for c in supplement_changes(old, new, edits)]
    assert listed == [("b", "1", "2", "3"), ("e", "1", "2", ""), ("a", "1", "2", None), ("new", None, "9", None)]


def test_lump_sum_penalty_turning_into_an_uncomputable_daily_one_is_listed():
    old = {"penalty_amount": "20000"}
    new = {"penalty_until_date": "2026-12-30", "penalty_amount": None, "penalty_daily_text": None, "penalty_start_date": None}
    assert [(c.key, c.old, c.new) for c in supplement_changes(old, new, {})] == [("penalty_amount", "20000", None)]


def test_before_the_run_was_finished_blanks_are_not_changes():
    """补充前停在断点：没有的 key、空着的派生字段和断点问的都是还没轮到，不列；抽取时就空着的、有旧值的照常比。"""
    fields = {
        "derived_blank": {"value": "推出的", "src": "", "derived": True},
        "derived_had": {"value": "新", "src": "", "derived": True},
        "answered": {"value": "3", "src": "律师确认"},
        "extracted": {"value": "抽到的", "src": "《合同》"},
        "new": {"value": "9", "src": ""},
        "contacts": [],
    }
    old = {"derived_blank": "", "derived_had": "旧", "answered": None, "extracted": None}
    changes = supplement_changes(old, system_values(fields), {}, filled_later(fields))
    assert [(c.key, c.old, c.new) for c in changes] == [("derived_had", "旧", "新"), ("extracted", None, "抽到的")]


def test_days_passing_is_not_a_change():
    """暂计日每天都变，按日违约金的金额跟着变：条件没变就不列；条件变了的照列。"""
    old = {"penalty_until_date": "2026-12-20", "penalty_amount": "2000.0", "penalty_daily_text": "每日200元",
           "penalty_start_date": "2026-12-11"}
    later = old | {"penalty_until_date": "2026-12-22", "penalty_amount": "2400.0"}
    assert supplement_changes(old, later, {}) == []
    dearer = later | {"penalty_daily_text": "每日300元", "penalty_amount": "3600.0"}
    assert [c.key for c in supplement_changes(old, dearer, {})] == ["penalty_amount", "penalty_daily_text"]
    # 一次性违约金没有暂计日，金额变了照列
    assert _changed("penalty_amount", "2000", "2400")


def test_system_values_are_what_the_review_page_shows():
    fields = {
        "total_amount": {"value": 100, "src": ""}, "contract_no": {"value": None},
        "contacts": [{"name": {"value": "张三"}, "phone": {"value": None}}, {}],
        "stages": {"value": [1, 2]}, "list": [1], "text": "x",
    }
    assert system_values(fields) == {"total_amount": "100", "contract_no": None, "contacts": "张三（？）"}


@pytest.mark.parametrize("value, shown", [
    (100000.0, "100000"), (638667.2, "638667.2"), (0.1 + 0.2, "0.30000000000000004"), (-0.5, "-0.5"),
    (0.00005, "0.00005"), (1e16, "10000000000000000"), (0.0, "0"), (3, "3"), ("100000.0", "100000.0"),
])
def test_numbers_are_written_as_in_the_field_table(value, shown):
    """律师在两处看到的是同一个数：整数金额不带「.0」。文字原样。"""
    assert system_values({"total_amount": {"value": value, "src": ""}}) == {"total_amount": shown}


def _pending(**changed) -> dict:
    return {
        "kind": "confirm", "question": "写几台？", "options": ["2", "4"], "field_keys": ["elevator_qty"],
        "field_options": {"elevator_qty": [{"value": "2", "source": "报告"}, {"value": "4", "source": "合同"}]},
    } | changed


def test_answer_is_kept_only_for_the_very_same_question():
    answers = with_answer([], _pending(), {"elevator_qty": "2"})
    other_source = {"elevator_qty": [{"value": "2", "source": "别处", "source_fields": ["x"]}, {"value": "4", "source": ""}]}
    assert kept_answer(_pending(field_options=other_source), answers) == {"elevator_qty": "2"}
    for changed in (
        {"kind": "conflict"}, {"question": "写几台"}, {"options": ["4", "2"]}, {"field_keys": ["elevator_qty", "x"]},
        {"field_options": {"elevator_qty": [{"value": "3"}, {"value": "4"}]}}, {"field_options": {}},
    ):
        assert kept_answer(_pending(**changed), answers) is None


def test_answer_missing_one_of_the_fields_is_not_kept():
    both = _pending(kind="conflict", field_keys=["elevator_qty", "elevator_qty_by_contract"])
    assert kept_answer(both, with_answer([], both, {"elevator_qty": "3"})) is None
    whole = {"elevator_qty": "3", "elevator_qty_by_contract": ""}
    assert kept_answer(both, with_answer([], both, whole)) == whole


def test_new_answer_replaces_the_one_about_the_same_fields():
    answers = with_answer([], _pending(), {"elevator_qty": "2"})
    ratio = _pending(field_keys=["payable_ratio"], field_options={})
    answers = with_answer(answers, ratio, {"payable_ratio": "95%"})
    conflict = _pending(kind="conflict")
    answers = with_answer(answers, conflict, {"elevator_qty": "3"})
    answers = with_answer(answers, _pending(question="改了"), {"elevator_qty": "4"})
    # 旧的冲突答案留着，但台数刚在确认断点重新答过，那一栏不再算数，冲突断点要重新问
    assert [e["answers"] for e in answers] == [{"payable_ratio": "95%"}, {}, {"elevator_qty": "4"}]
    assert kept_answer(conflict, answers) is None
    # 反过来不去：冲突断点后答，确认断点的答案照旧
    after = with_answer(answers, conflict, {"elevator_qty": "5"})
    assert kept_answer(_pending(question="改了"), after) == {"elevator_qty": "4"}
    keys = ["elevator_qty", "payable_ratio", "never"]
    assert previous_values(keys, {"payable_ratio": "100%"}, answers) == {"elevator_qty": "4", "payable_ratio": "100%"}
    assert previous_values(["elevator_qty"], {}, with_answer([], _pending(), {"elevator_qty": None})) == {"elevator_qty": ""}
