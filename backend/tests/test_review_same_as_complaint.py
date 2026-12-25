# 审核页显示的（提交的字段 + /api/validate 重新推出的）与起诉状用的是同一份（#422）：虚构案卷的审核字段逐个改，
# 比较各字段的值与出处、校验结论、起诉状正文。费率没识别出、争议条款转引战略合同等标记影响推导，改值后要留着
import asyncio
import copy
from pathlib import Path

import pytest

from app.services.complaint_renderer import prepare_fields, render_complaint
from app.services.review_checks import recheck
from app.services.validators import check_to_dict, run_all_checks
from scripts.case_eval.runner import run_case
from scripts.case_eval.scoring import REVIEW_FIELD_KEYS

FIXTURES = Path(__file__).resolve().parents[1] / "eval_fixtures"
CASES = ["虚构利息违约金连写案X", "虚构未识别费率案V", "虚构买卖案I", "虚构安装案A", "虚构两份合同案BD", "虚构附录未读案AG"]
VALUES = ["", "虚构值", "100", "日万分之三，累计不高于合同总价的10%"]


def _value_and_src(fields):
    return {k: (n.get("value"), n.get("src")) if isinstance(n, dict) else n for k, n in fields.items()}


def _assert_same(fields):
    before = copy.deepcopy(fields)
    checks, refreshed, _ = recheck(fields)
    shown, used = {**fields, **refreshed}, prepare_fields(fields)
    assert _value_and_src(shown) == _value_and_src(used)
    assert [check_to_dict(c) for c in checks] == [check_to_dict(c) for c in run_all_checks(used)]
    assert render_complaint(shown) == render_complaint(fields)
    assert fields == before


@pytest.mark.parametrize("name", CASES)
def test_edited_fixture(name):
    fields = asyncio.run(run_case(str(FIXTURES / name), strict=True))["fields"]
    for key in REVIEW_FIELD_KEYS:
        if key == "contacts" or not isinstance(fields.get(key), dict):
            continue
        for value in [fields[key]["value"], *VALUES]:
            _assert_same({**fields, key: {**fields[key], "value": value, "src": "律师人工确认修改"}})


@pytest.mark.parametrize("flag", ["strategic_ref", "strategic_supplement"])
@pytest.mark.parametrize("value", ["", "向工程所在地人民法院起诉。"])
def test_marked_dispute_clause(flag, value):
    _assert_same({"dispute_clause_text": {"value": value, "src": "律师人工确认修改", flag: True, "page": 3}})
