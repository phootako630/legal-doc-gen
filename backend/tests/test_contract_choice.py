# 几份合同按编号认不准本案那一份时，抽取之前请律师指定（#635）：四种选择各自的结果、不合要求的选择、补充材料后沿用还是重新问。
# 经 HTTP 接口走真实的图；OCR 与模型一律打桩，材料全部虚构。订单读数的核对与合计见 test_order_totals.py。
import json
import re
from types import SimpleNamespace

import pytest

from app import config
from app.agent import nodes as nodes_mod
from app.services import case_snapshot, file_store, run_log
from app.services.contract_choice import listed_contracts
from app.services.doc_types import UNREAD_TYPE
from app.services.llm_client import LLMEmptyResponse
from scripts.case_eval.runner import _answers
from scripts.case_eval.snapshot_quality import decision_choices
from tests.supplement_case import (
    World,
    analyze,
    approval,
    fail,
    graph_values,
    request,
    supplement,
    word,
)
from tests.test_my_cases import _answer, _client, _generate, _listed

pytestmark = pytest.mark.usefixtures("accounts")

APPROVAL, MAIN, ORDER1, ORDER2 = "审批表.docx", "虚构主合同.pdf", "虚构订单一.pdf", "虚构订单二.pdf"
FILLER = "设备参数与安装要求，与付款、违约条款无关，文字足够长。"
PAYMENT = "第四条 付款：每张订单的电梯验收合格后30日内付清该订单金额的100%。"
BREACH = "第五条 违约：甲方逾期付款的，每逾期一日按未付款的万分之三支付违约金。"
DISPUTE = "第六条 争议：提交虚构仲裁委员会仲裁。"
WARRANTY = "第七条 质保期：自验收合格之日起24个月。"
MAIN_PAGES = {
    1: f"虚构年度电梯采购主合同\n（封面）本合同没有编号，{FILLER}",
    2: "第二条 全年暂定总价 9000000 元，暂定电梯 40 台，以各订单为准，双方共同遵守",
    3: f"第三条 技术规格：{FILLER}",
    4: f"{PAYMENT}\n{BREACH}\n{DISPUTE}\n{WARRANTY}",
    5: f"附件 {FILLER}",
    6: "以下无正文。甲方（盖章） 乙方（盖章） 签订日期：2022年2月26日",
}
CLAUSES = {
    "payment_clause_text": (PAYMENT, "第四条"), "breach_clause_text": (BREACH, "第五条"),
    "breach_interest_rate_text": ("每日万分之三的标准", "第五条"), "dispute_clause_text": (DISPUTE, "第六条"),
    "arbitration_institution": ("虚构仲裁委员会", "第六条"), "warranty_period": ("24个月", "第七条"),
    "contract_sign_date": ("2022年2月26日", "签章页"), "contract_total_in_contract": ("9000000", "第二条"),
    "elevator_qty_by_contract": ("40", "第二条"),
}
LOCATIONS = {"payment_clause_location": "第四条", "breach_interest_clause_location": "第五条", "dispute_clause_location": "第六条"}


def _is_extraction(prompt: str) -> bool:
    """初次抽取的提示词，不是定向抽取条款、读订单的，也不是最后的校验。"""
    return prompt.startswith("# Prompt A-2") and not prompt.startswith(("# Prompt A-2b", "# Prompt A-2c"))


def _order_page(no: str, qty: int, amount: str) -> str:
    return f"虚构电梯订单\n订单编号：{no}\n乘客电梯 {qty} 台 金额 {amount} 元\n商务条件与主合同一致，{FILLER}"


class _World(World):
    """在 supplement_case.World 上加：没有编号的主合同，和按订单原文抄数的模型。"""

    order_error: Exception | None = None

    def _reply(self, messages, json_mode=False):
        prompt = messages[0]["content"]
        if not prompt.startswith("# Prompt A-2c"):
            return super()._reply(messages, json_mode)
        self.prompts.append(prompt)
        if self.order_error:
            raise self.order_error
        rows = re.findall(r"(乘客电梯 (\d+) 台 金额 ([\d,.]+) 元)", prompt)
        return {"orders": [{"lines": [{"qty": q, "amount": a, "quote": row}]} for row, q, a in rows]}

    @staticmethod
    def _clauses(prompt: str) -> dict:
        if "虚构年度电梯采购主合同" not in prompt and "全年暂定总价" not in prompt:
            return World._clauses(prompt) if "安装电梯" in prompt else {}
        text = prompt.split("## 已 OCR 的合同文本")[1].split("## 抽取要求")[0]
        clause_no = {k: v for k, (v, where) in CLAUSES.items() if where in text or "签订日期" in text and where == "签章页"}
        found = clause_no | {k: where for k, where in LOCATIONS.items() if where in text}
        return {k: {"value": v, "src": f"《{MAIN}》{CLAUSES.get(k, ('', v))[1]}"} for k, v in found.items()}

    def main(self, name: str = MAIN, pages: dict[int, str] | None = None) -> dict:
        return self.scan(name, "合同", pages or MAIN_PAGES)

    def order(self, name: str, qty: int, amount: str) -> dict:
        return self.scan(name, "合同", {1: _order_page(f"DD-{name[4]}", qty, amount)})


def _text_order(name: str, qty: int, amount: str) -> dict:
    text = _order_page(f"DD-{name[4]}", qty, amount)
    return {
        "filename": name, "identified_type": "合同", "is_scanned": False, "text": text, "page_count": 1,
        "pages": [{"page": 1, "text": text}],
    }


@pytest.fixture
def world(monkeypatch, model) -> _World:
    world = _World(monkeypatch, model)
    world.fields = {"elevator_qty_by_approval": 5}
    return world


def _materials(world: _World) -> list[dict]:
    """审批表总额 400000 元、5 台；两张文字版订单合计 390000 元、5 台。"""
    return [approval(), world.main(), _text_order(ORDER1, 2, "150,000.00"), _text_order(ORDER2, 3, "240,000.00")]


def _choose(case: dict, choice: str, contract: str | None = None, orders: tuple[str, ...] = ()) -> dict:
    answer = {"choice": choice} | ({"contract": contract} if contract else {}) | ({"orders": list(orders)} if orders else {})
    res = _answer(_client(), case["run_id"], {"case_contract": answer}, version=case["version"])
    assert res.status_code == 200, res.text
    return res.json()


def _to_end(case: dict) -> dict:
    """之后的台数断点（没有验收报告）留空。"""
    while case["pending"] and case["pending"]["kind"] != "contract":
        decisions = dict.fromkeys(case["pending"]["field_keys"])
        case = _answer(_client(), case["run_id"], decisions, version=case["version"]).json()
    return case


def _main_and_orders(world: _World, files: list[dict] | None = None) -> dict:
    return _to_end(_choose(analyze(files or _materials(world)), "main_orders", MAIN, (ORDER1, ORDER2)))


def _value(case: dict, key: str):
    return (case["extracted_fields"].get(key) or {}).get("value")


def _src(case: dict, key: str) -> str:
    return str((case["extracted_fields"].get(key) or {}).get("src") or "")


def _checks(case: dict) -> dict[str, dict]:
    return {v["key"]: v for v in case["validations"]}


def _complaint(case: dict) -> str:
    return _generate(_client(), case).json()["complaint_text"]


# ── 停下来问 ─────────────────────────────────────────────────────────────────


def test_asks_before_extraction_when_the_case_contract_is_unclear(world):
    case = analyze(_materials(world))
    assert case["status"] == "pending" and world.prompts == []  # 还没有抽取
    pending = case["pending"]
    assert (pending["kind"], pending["field_keys"]) == ("contract", ["case_contract"])
    assert "3 份合同" in pending["question"] and "没有一份的合同编号与审批表对得上" in pending["question"]
    assert pending["contracts"] == [
        {"filename": MAIN, "is_scanned": True, "page_count": 6},
        {"filename": ORDER1, "is_scanned": False, "page_count": 1},
        {"filename": ORDER2, "is_scanned": False, "page_count": 1},
    ]
    assert pending["previous_values"] == {}
    [listed] = _listed(_client())
    assert listed["status"] == "pending"


def test_does_not_ask_when_the_number_is_clear_or_all_are_text(world):
    numbered = [approval(), world.contract(), world.contract("买卖合同.pdf", no="XX9000051")]
    case = analyze(numbered)
    assert (case["pending"] or {}).get("kind") != "contract" and _value(case, "elevator_qty_by_contract") == "4"
    texts = analyze([approval(), _text_order(ORDER1, 2, "150,000.00"), _text_order(ORDER2, 3, "240,000.00")])
    assert (texts["pending"] or {}).get("kind") != "contract"


# ── 一份主合同加几张订单 ─────────────────────────────────────────────────────


def test_clauses_come_from_the_main_contract_with_file_and_page(world):
    case = _main_and_orders(world)
    for key, value in {
        "payment_clause_text": PAYMENT, "breach_clause_text": BREACH, "dispute_clause_text": DISPUTE, "warranty_period": "24个月",
    }.items():
        assert _value(case, key) == value, key
        node = case["extracted_fields"][key]
        assert (node["source_file"], node["page"]) == (MAIN, 4) and f"《{MAIN}》" in node["src"], key
    sign = case["extracted_fields"]["contract_sign_date"]
    assert (sign["value"], sign["source_file"], sign["page"]) == ("2022年2月26日", MAIN, 6)
    assert case["contract_unclear"] is None and "分不清" not in json.dumps(case, ensure_ascii=False)
    # 约定仲裁：生成仲裁申请书
    assert _value(case, "document_kind") == "仲裁申请书" and "虚构仲裁委员会" in _complaint(case)


def test_total_of_the_main_contract_is_not_the_total_of_the_case(world):
    case = _main_and_orders(world)
    assert _value(case, "contract_total_stated") == 400000 and "9000000" not in _complaint(case)
    for key in ("contract_total_in_contract", "elevator_qty_by_contract"):
        assert _value(case, key) is None and "没有采用" in _src(case, key), key
    # 约定台数暂取审批表，标待核实；不和主合同暂定的 40 台比
    assert _value(case, "elevator_qty_contract") == 5 and "待核实" in _src(case, "elevator_qty_contract")
    assert "contract_total_match" not in {k for k, v in _checks(case).items() if v["needs_review"]}


def test_total_of_the_main_contract_is_not_the_original_price_of_a_supplement_agreement(world):
    """有补充协议时「合同总价」写合同正文的原价：主合同的暂定总价不能顶替，留空。"""
    extra = {"filename": "虚构补充协议.docx", "identified_type": "补充协议", "text": "虚构补充协议"}
    case = _main_and_orders(world, [*_materials(world), extra])
    assert _value(case, "contract_total_stated") is None and "没有采用" in _src(case, "contract_total_stated")
    assert "9000000" not in _complaint(case)


def test_amounts_taken_from_a_text_main_contract_are_dropped(world):
    """主合同是文字版、订单是扫描件：抽取时看得到主合同，模型把暂定总价、台数当成审批表的也不用。"""
    pages = [{"page": n, "text": t} for n, t in MAIN_PAGES.items()]
    main = {
        "filename": MAIN, "identified_type": "合同", "is_scanned": False, "page_count": 6, "pages": pages,
        "text": "\n\n".join(MAIN_PAGES.values()),
    }
    reply = world._reply

    def from_main(messages, json_mode=False):
        found = reply(messages, json_mode)
        if not _is_extraction(messages[0]["content"]):
            return found
        src = f"《{MAIN}》第二条"
        return found | {"total_amount": {"value": 9000000, "src": src}, "elevator_qty_by_approval": {"value": 40, "src": src}}

    nodes_mod.chat.reply = from_main
    files = [approval(), main, world.order(ORDER1, 2, "150,000.00"), world.order(ORDER2, 3, "240,000.00")]
    case = _main_and_orders(world, files)
    assert _value(case, "total_amount") is None and f"主合同《{MAIN}》" in _src(case, "total_amount")
    assert _value(case, "contract_total_stated") is None and "9000000" not in _complaint(case)
    assert _value(case, "elevator_qty_by_approval") is None and "没有采用" in _src(case, "elevator_qty_by_approval")
    assert not re.search(r"(?<!\d)40\s*台", _complaint(case) + "".join(c["message"] for c in _checks(case).values()))
    # 扫描的订单识别了、读到数；审批表的总额没取到，写明没有比对
    assert {(ORDER1, 1), (ORDER2, 1)} <= set(world.calls)
    assert "390,000.00 元" in _checks(case)["order_amount"]["message"] and "没有比对" in _checks(case)["order_amount"]["message"]


def test_order_totals_are_compared_with_the_approval_form(world):
    case = _main_and_orders(world)
    amount, qty = _checks(case)["order_amount"], _checks(case)["order_qty"]
    assert amount["needs_review"] and not amount["is_conflict"]
    for text in ("390,000.00 元", "400,000.00 元", "少 10,000.00 元", f"《{ORDER1}》150,000.00 元"):
        assert text in amount["message"], amount["message"]
    assert qty["needs_review"] and "读到 2 张订单" in qty["message"] and "5 台" in qty["message"] and "相同" in qty["message"]
    # 只提醒：起诉状金额仍是审批表的
    assert _value(case, "total_amount") == 400000 and _value(case, "claim_amount") == 100000


def test_order_reminder_follows_the_edits_on_the_review_page(world):
    case = _main_and_orders(world)
    fields = case["extracted_fields"] | {"total_amount": {"value": "390000", "src": "律师人工确认修改"}}
    body = {"validated_json": fields, "run_id": case["run_id"]}
    checks = {v["key"]: v for v in _client().post("/api/validate", json=body).json()["validations"]}
    assert checks["order_amount"]["needs_review"] and "您填写的合同总额相同" in checks["order_amount"]["message"]


def _long_order(world: _World, name: str = ORDER2, pages: int = 4) -> dict:
    """认编号时读开头 3 页，后面的到读订单时才读。"""
    rest = {n: f"虚构订单附件第{n}页，{FILLER}" for n in range(2, pages + 1)}
    return world.scan(name, "合同", {1: _order_page("DD-2", 3, "240,000.00"), **rest})


def _mixed_order(_world: _World) -> dict:
    order = _text_order(ORDER2, 3, "240,000.00")
    return order | {"page_count": 2, "pages": [*order["pages"], {"page": 2, "text": ""}]}


@pytest.mark.parametrize("make, broken, said", [
    (lambda w: w.order(ORDER2, 3, "240,000.00"), "fail", "第1页识别失败"),
    (lambda w: w.order(ORDER2, 3, "240,000.00"), "partial", "第1页没认全"),
    (_long_order, "lost", "上传材料取不到，第4页没有读到"),
    (_long_order, "budget", "扫描识别页数已达上限，第4页没有识别"),
    (_mixed_order, None, "第2页读不出文字（可能是扫描页），系统没有识别"),
])
def test_unread_order_says_why_and_is_not_counted_as_zero(world, monkeypatch, make, broken, said):
    order = make(world)
    if broken in ("fail", "partial"):
        setattr(world, broken, {(ORDER2, 1)})
    if broken == "budget":  # 全案的页数在认编号时用完
        monkeypatch.setattr(nodes_mod, "AGENT_MAX_TOTAL_OCR_PAGES", 6)
    asked = analyze([approval(), world.main(), _text_order(ORDER1, 2, "150,000.00"), order])
    if broken == "lost":
        file_store.remove(order["file_id"])
    case = _to_end(_choose(asked, "main_orders", MAIN, (ORDER1, ORDER2)))
    check = _checks(case)["order_amount"]
    assert check["needs_review"] and "没有与审批表比对" in check["message"] and f"《{ORDER2}》（{said}）" in check["message"]
    assert f"《{ORDER1}》150,000.00 元" in check["message"] and "合计" not in check["message"]


@pytest.mark.parametrize("error, said", [
    (LLMEmptyResponse("虚构的空返回"), "模型没有返回可用的内容"),
    (RuntimeError("虚构的模型故障"), "系统读取时出错"),
])
def test_order_the_model_failed_to_read_says_why(world, error, said):
    world.order_error = error
    case = _main_and_orders(world)
    assert f"《{ORDER2}》（{said}）" in _checks(case)["order_amount"]["message"]
    assert _value(case, "payment_clause_text") == PAYMENT  # 分析照常跑完


def test_order_pages_have_their_own_limit(world, monkeypatch):
    """误选了整本合同当订单时，不会把主合同的页数用完。"""
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_ORDER_OCR_PAGES", 2)
    case = _main_and_orders(world, [approval(), world.main(), _long_order(world, ORDER1, 8), _text_order(ORDER2, 3, "240,000.00")])
    read = [n for name, n in world.calls if name == ORDER1]
    assert len(read) == 5  # 认编号时读过开头 3 页，再加 2 页
    assert "扫描识别页数已达上限，第6–8页没有识别" in _checks(case)["order_amount"]["message"]
    assert _value(case, "dispute_clause_text") == DISPUTE


# ── 只诉其中一份 ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("chosen", [MAIN, "安装合同.pdf"])
def test_choosing_one_contract_equals_uploading_only_that_one(world, chosen):
    install = world.contract(no="XX9000059")
    materials = {MAIN: world.main(), "安装合同.pdf": install}
    asked = analyze([approval(), *materials.values()])
    world.prompts.clear()
    case = _to_end(_choose(asked, "single", chosen))
    prompts = list(world.prompts)
    world.prompts.clear()
    alone = _to_end(analyze([approval(), materials[chosen]]))
    assert prompts == world.prompts
    for part in ("extracted_fields", "validations", "readiness", "contract_unclear"):
        assert case[part] == alone[part], part
    assert _complaint(case) == _complaint(alone)
    assert "order_amount" not in _checks(case)


# ── 合并起诉、不确定 ─────────────────────────────────────────────────────────


def test_merge_and_unsure_go_on_without_reading_the_scanned_contracts(world):
    cases = []
    for choice in ("merge", "unsure"):
        world.prompts.clear()
        case = _to_end(_choose(analyze(_materials(world)), choice))
        assert case["status"] == "review" and case["contract_unclear"]["contracts"] == [MAIN, ORDER1, ORDER2]
        assert "分不清" in _src(case, "payment_clause_text") and _value(case, "payment_clause_text") is None
        assert _value(case, "total_amount") == 400000 and "order_amount" not in _checks(case)
        cases.append((case["extracted_fields"], case["validations"], _complaint(case), list(world.prompts)))
    assert cases[0] == cases[1]
    assert not any(p.startswith(("# Prompt A-2b", "# Prompt A-2c")) for p in cases[0][3])


# ── 不合要求的选择 ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("answer, said", [
    (None, "没有收到"),
    ("虚构主合同.pdf", "没有收到"),
    ({}, "没有收到"),
    ({"choice": "主合同"}, "没有收到"),
    ({"choice": "single"}, "请选择本案诉的是哪一份合同"),
    ({"choice": "single", "contract": "别的.pdf"}, "不在这个案件的材料里"),
    ({"choice": "single", "contract": APPROVAL}, "不在这个案件的材料里"),
    ({"choice": "single", "contract": MAIN, "orders": [ORDER1]}, "不能再选订单"),
    ({"choice": "main_orders", "orders": [ORDER1]}, "请选择哪一份是主合同"),
    ({"choice": "main_orders", "contract": MAIN}, "至少选择一份订单"),
    ({"choice": "main_orders", "contract": MAIN, "orders": []}, "至少选择一份订单"),
    ({"choice": "main_orders", "contract": MAIN, "orders": [MAIN, ORDER1]}, "不能既是主合同又是订单"),
    ({"choice": "main_orders", "contract": MAIN, "orders": ["别的.pdf"]}, "不在这个案件的材料里"),
    ({"choice": "main_orders", "contract": MAIN, "orders": ORDER1}, "没有收到"),
    ({"choice": "main_orders", "contract": [MAIN], "orders": [ORDER1]}, "没有收到"),
])
def test_invalid_choice_is_refused_and_the_case_still_waits(world, answer, said):
    case = analyze(_materials(world))
    res = _answer(_client(), case["run_id"], {"case_contract": answer}, version=0)
    assert res.status_code == 422 and said in res.json()["detail"]
    after = _client().get(f"/api/case/{case['run_id']}").json()
    assert (after["status"], after["version"], after["pending"]) == ("pending", 0, case["pending"])
    assert world.prompts == []


def test_page_can_tell_which_choice_took_effect(world):
    """回答没被接受时（如另一个窗口先答了），页面对照这一项，说明这次的选择有没有生效。"""
    case = analyze(_materials(world))
    assert case["contract_choice"] is None
    done = _to_end(_choose(case, "single", MAIN))
    late = _answer(_client(), case["run_id"], {"case_contract": {"choice": "unsure"}}, version=case["version"])
    assert late.status_code == 409
    assert done["contract_choice"] == late.json()["case"]["contract_choice"] == {"choice": "single", "contract": MAIN}


# ── 补充材料 ─────────────────────────────────────────────────────────────────


def _again(case: dict, **change) -> dict:
    return _to_end(supplement(case["run_id"], **change))


def test_choice_is_kept_when_the_contracts_did_not_change(world):
    run_id = _main_and_orders(world)["run_id"]
    world.take_calls()
    kept = _again({"run_id": run_id}, add=[world.report(1)])
    assert kept["status"] == "review" and _value(kept, "dispute_clause_text") == DISPUTE
    assert "少 10,000.00 元" in _checks(kept)["order_amount"]["message"]
    assert world.take_calls() == [("1号梯报告.pdf", 1)]  # 主合同识别过的页不再送


@pytest.mark.parametrize("choice", ["merge", "unsure"])
def test_merge_and_unsure_are_kept_too(world, choice):
    case = _to_end(_choose(analyze(_materials(world)), choice))
    kept = _again(case, add=[word("说明.docx")])
    assert kept["status"] == "review" and kept["contract_unclear"]


@pytest.mark.parametrize("change", ["加一份订单", "去掉一份订单", "订单改成别的类型", "同名但内容不同"])
def test_changed_contracts_are_asked_again(world, change):
    run_id = _main_and_orders(world)["run_id"]
    given = {
        "加一份订单": {"add": [_text_order("虚构订单三.pdf", 1, "10,000.00")]},
        "去掉一份订单": {"drop": {ORDER2}},
        "订单改成别的类型": {"retype": {ORDER2: UNREAD_TYPE}},
        "同名但内容不同": {"drop": {ORDER2}, "add": [_text_order(ORDER2, 3, "250,000.00")]},
    }[change]
    asked = supplement(run_id, **given)
    assert asked["pending"]["kind"] == "contract"
    before = asked["pending"]["previous_values"]["case_contract"]
    assert before == f"一份主合同加几张订单（主合同《{MAIN}》，订单《{ORDER1}》、《{ORDER2}》）"


def test_lawyers_contract_stands_even_if_the_number_becomes_clear(world):
    """律师指定过，又换了编号清楚的审批表：合同没变，仍按律师指定的，不改按编号认。"""
    blank = {**approval(), "text": approval()["text"].replace("XX9000050", "（未填）")}
    files = [blank, world.contract(), world.contract("买卖合同.pdf", no="XX9000051")]
    case = _to_end(_choose(analyze(files), "single", "买卖合同.pdf"))
    numbered = {**approval(), "filename": "新审批表.docx"}
    kept = _again(case, add=[numbered], drop={APPROVAL})
    assert "《买卖合同.pdf》" in _src(kept, "payment_clause_text")
    # 当时选的是「不确定」：现在编号认得准了，就按编号认
    unsure = _to_end(_choose(analyze(files), "unsure"))
    clear = _again(unsure, add=[numbered], drop={APPROVAL})
    assert "《安装合同.pdf》" in _src(clear, "payment_clause_text") and clear["contract_unclear"] is None


def test_failed_supplement_keeps_the_choice(world):
    run_id = _main_and_orders(world)["run_id"]
    case = fail(world, run_id, add=[word("说明.docx")])
    assert case["status"] == "review" and _value(case, "dispute_clause_text") == DISPUTE
    assert request(run_id)["kept"]


# ── 其他 ─────────────────────────────────────────────────────────────────────


def test_log_and_snapshot(world, monkeypatch):
    """日志只记断点类型与 key，不记文件名、台数金额；快照记下选择，质量统计只看选了哪一种。"""
    monkeypatch.setattr(config, "SNAPSHOT_ENABLED", True)
    world.order_error = RuntimeError("虚构的模型故障")
    run_id = _main_and_orders(world)["run_id"]
    with open(run_log.RUN_LOG_PATH, encoding="utf-8") as f:
        log = f.read()
    assert "order_read_failed" in log and '"pending_kind": "contract"' in log
    assert not [word for word in ("虚构主合同", "虚构订单", "main_orders", "9000000") if word in log]
    choices, _ = decision_choices(case_snapshot.load(run_id))
    assert ("contract", "case_contract", "一份主合同加几张订单") in choices


def test_contracts_without_a_saved_original_are_told_apart_by_text(world):
    """升级前开始的分析没有 source_ids，Word 没有暂存编号。"""
    a, b = (word("合同.docx", "合同", text) for text in ("甲", "乙"))
    [one], [other] = listed_contracts([a], None), listed_contracts([b], None)
    assert one["content"] != other["content"] and listed_contracts([dict(a)], [None]) == [one]
    assert listed_contracts([a], ["同一原件"]) == listed_contracts([b], ["同一原件"])


def test_extraction_sees_neither_the_orders_nor_the_choice(world):
    case = _main_and_orders(world)
    files = graph_values(case["run_id"])["files"]
    assert [f["filename"] for f in files if f.get("main_contract")] == [MAIN]
    assert [f["filename"] for f in files if f.get("order")] == [ORDER1, ORDER2]
    [first] = filter(_is_extraction, world.prompts)
    # 抽取只看得到主合同（扫描件，还没有文字），看不到订单的数字和律师的选择
    assert "150,000.00" not in first and "main_contract" not in first and "case_contract" not in first


def test_eval_answers_unsure_unless_the_case_says_otherwise():
    asked = SimpleNamespace(field_keys=["case_contract"])
    ratio = SimpleNamespace(field_keys=["payable_ratio"])
    chosen = {"case_contract": {"choice": "single", "contract": MAIN}}
    assert _answers(asked, {}, {}, 0) == {"case_contract": {"choice": "unsure"}}
    assert _answers(asked, {}, chosen, 0) == chosen
    # 线上导出的：升级前的没有这一轮，升级后的有；都不占其他断点的轮次
    old = {"decision_rounds": [{"payable_ratio": "95%"}]}
    new = {"decision_rounds": [chosen, {"payable_ratio": "95%"}]}
    assert _answers(asked, old, {}, 0) == {"case_contract": {"choice": "unsure"}} and _answers(asked, new, {}, 0) == chosen
    assert _answers(ratio, old, {}, 0) == _answers(ratio, new, {}, 0) == {"payable_ratio": "95%"}
