# 材料里有几份合同、其中有扫描件（#369）：按合同编号认本案合同，认准了只从那一份取，认不准留空、不当成「合同未约定」。
# 从按需读取一直跑到起诉状正文；OCR 与 LLM 一律打桩，材料全部虚构。
import asyncio
import copy
import json
from collections import Counter
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.services import file_store
from app.services.clause_source import drop_quoted_clauses
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import apply_derived_fields
from app.services.extraction import enrich_provenance

APPROVAL, INSTALL, SALE, STRATEGIC = "虚构审批表.pdf", "虚构安装合同.pdf", "虚构买卖合同.pdf", "虚构战略合同.pdf"
APPROVAL_TEXT = "诉讼审批表\n合同号\nXX9000050\n合同总额 200000 已付 150000 未付 50000"
UNCLEAR = "分不清哪一份是本案合同"
FILLER = "技术规格表，设备主要参数及土建要求，本页仅列参数表格。"


def _pages(number: str, pay: str, rate: str, dispute: str, date: str, qty: int, buyer: str) -> list[str]:
    """六页的合同：封面、目录、正文首页、条款、空白附件、签章页。"""
    return [
        f"虚构项目电梯合同\n合同编号：{number}\n（封面）本合同由双方于虚构市订立，共六页",
        "目录　一、工程概况　二、付款方式　三、违约责任　四、争议解决",
        f"第一条　工程概况：本合同共{qty}台电梯，施工地点见附件，双方共同遵守",
        f"第二条　付款方式：{pay}。\n第三条　{rate}。\n第四条　争议：{dispute}。",
        f"附件　{FILLER}",
        f"（以下无正文）甲方（盖章）：{buyer}　乙方（盖章）：虚构电梯有限公司　签订日期：{date}",
    ]


_OF = {
    INSTALL: ("XX9000050", "安装完成后甲方支付合同总价的100%", "甲方逾期付款的，每逾期一日按未付款的万分之三支付违约金",
              "向原告所在地人民法院起诉", "2024年1月8日", 6, "虚构安装甲方有限公司"),
    SALE: ("XX9000051", "发货前甲方支付设备款的70%", "甲方逾期付款的，每逾期一日按未付款的万分之五支付违约金",
           "提交虚构仲裁委员会仲裁", "2023年3月3日", 9, "虚构买卖甲方有限公司"),
}


def _nodes(name: str) -> dict:
    _, pay, rate, dispute, date, qty, buyer = _OF[name]
    values = {
        "payment_clause_location": "第二条", "payment_clause_text": pay, "payment_clause_summary": pay,
        "breach_clause_text": rate, "breach_interest_rate_text": f"每日{rate.split('的')[-1].removesuffix('支付违约金')}的标准",
        "breach_interest_clause_location": "第三条", "dispute_clause_location": "第四条", "dispute_clause_text": dispute,
        "arbitration_institution": "虚构仲裁委员会" if "仲裁" in dispute else None, "contract_sign_date": date,
        "contract_party_a": buyer, "contract_party_b": "虚构电梯有限公司", "elevator_qty_by_contract": qty,
    }
    return {k: {"value": v, "src": f"《{name}》"} for k, v in values.items()}


def _file(name: str, kind: str, pages: list[str], scanned: bool = False) -> dict:
    return {
        "filename": name, "identified_type": kind, "is_scanned": scanned, "page_count": len(pages),
        "text": "" if scanned else "\n\n".join(pages),
        "pages": [] if scanned else [{"page": n, "text": t} for n, t in enumerate(pages, 1)],
        "file_id": file_store.put(json.dumps(pages, ensure_ascii=False).encode()) if scanned else None,
    }


def _contract(name: str, scanned: bool = True, number: str | None = None, pages: list[str] | None = None) -> dict:
    no, *rest = _OF[name]
    return _file(name, "合同", pages or _pages(number or no, *rest), scanned)


def _case(*contracts: dict, approval: str = APPROVAL_TEXT, more: tuple[dict, ...] = ()) -> list[dict]:
    return [_file(APPROVAL, "审批表", [approval]), *contracts, *more]


def _strategic() -> dict:
    text = "战略合作协议\n第八条　货到付清全部价款。\n第九条　每逾期一日按万分之九支付违约金。\n第十条　提交战略仲裁委员会仲裁。质保期36个月"
    return _file(STRATEGIC, "战略合同", [text])


_STRATEGIC_NODES = {k: {"value": v, "src": f"《{STRATEGIC}》"} for k, v in {
    "payment_clause_location": "第八条", "payment_clause_text": "货到付清全部价款", "breach_interest_rate_text": "每日万分之九的标准",
    "breach_clause_text": "每逾期一日按万分之九支付违约金", "dispute_clause_text": "提交战略仲裁委员会仲裁", "warranty_period": "36个月",
}.items()}


class _Run:
    """跑完按需读取之后的各节点；记下识别了哪些页、定向抽取了哪些文件。"""

    def __init__(self, monkeypatch, files: list[dict], fields: dict | None = None, ocr_error: Exception | None = None,
                 extracted: dict | None = None, fail_names: tuple[str, ...] | None = None):
        self.ocred: list[tuple[str, int]] = []
        self.extracted: list[str] = []
        self.signed: list[str] = []
        names = {file_store.get(f["file_id"]): f["filename"] for f in files if f.get("file_id")}
        nodes = {INSTALL: _nodes(INSTALL), SALE: _nodes(SALE), STRATEGIC: _STRATEGIC_NODES, **(extracted or {})}

        async def ocr(pdf: bytes, page: int) -> str:
            self.ocred.append((names[pdf], page))
            if ocr_error and (fail_names is None or names[pdf] in fail_names):
                raise ocr_error
            return json.loads(pdf)[page - 1]

        async def sign(pdf: bytes, page: int) -> str:
            self.signed.append(names[pdf])
            return "{}"

        async def extract(file: dict) -> dict:
            self.extracted.append(file["filename"])
            found = nodes.get(file["filename"], {})
            # 签章页还没读到时抽不出签约日期和当事人，与真实抽取一致
            return {k: dict(n) for k, n in found.items()
                    if k not in ("contract_sign_date", "contract_party_a") or str(n["value"]) in file["text"]}

        monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
        monkeypatch.setattr(nodes_mod, "ocr_signature_page", sign)
        monkeypatch.setattr(nodes_mod, "_extract_clauses", extract)
        monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value="说明"))
        monkeypatch.setattr(nodes_mod, "interrupt", lambda _payload: {})
        given = {"total_amount": _from(200000), "paid_amount": _from(150000), "unpaid_amount": _from(50000), **(fields or {})}
        state = {"files": copy.deepcopy(files), "extracted_fields": copy.deepcopy(given)}
        enrich_provenance(state["extracted_fields"], state["files"])
        drop_quoted_clauses(state["extracted_fields"], state["files"])
        for node in ("ocr_augment_node", "signature_ocr_node", "contract_scan_node", "validate_node"):
            state |= asyncio.run(getattr(nodes_mod, node)(state))
        self.used = state.get("ocr_pages_used") or 0
        self.files = {f["filename"]: f for f in state["files"]}
        self.fields = state["extracted_fields"]
        self.text = render_complaint(self.fields)

    def value(self, key: str):
        return (self.fields.get(key) or {}).get("value")

    def src(self, key: str) -> str:
        return str((self.fields.get(key) or {}).get("src") or "")


def _from(value, name: str = APPROVAL) -> dict:
    return {"value": value, "src": f"《{name}》"}


def _assert_from(run: _Run, name: str) -> None:
    for key, node in _nodes(name).items():
        assert run.value(key) == node["value"], key
        assert node["value"] is None or name in run.src(key), key


def _assert_left_blank(run: _Run) -> None:
    """条款、签约日期、甲乙方、台数都留空，起诉状既没有按「未约定」写，也没有另一份或战略合同的条款。"""
    for key in _nodes(INSTALL):
        assert run.value(key) is None, key
        assert UNCLEAR in run.src(key) and "多份合同" in run.src(key), key
    assert run.value("interest_term") is None and run.value("interest_rate_basis") is None
    assert run.value("court_district") is None and "故原告向【待补充】人民法院提起" in run.text
    assert not any(word in run.text for word in ("LPR", "贷款市场报价利率", "被告住所地", "仲裁", "万分之", "70%", "货到付清"))
    assert f"【待补充】（材料里有多份合同，{UNCLEAR}，请核对）" in run.text
    said = {k: n["src"] for k, n in run.fields.items() if isinstance(n, dict) and "未约定" in str(n.get("src"))}
    assert all("不能认定" in src for src in said.values()), said


# ── 认准了 ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("order", [(SALE, INSTALL), (INSTALL, SALE)], ids=["买卖在前", "安装在前"])
def test_two_scans_give_the_same_result_in_either_order(monkeypatch, order):
    run = _Run(monkeypatch, _case(*(_contract(n) for n in order)))
    _assert_from(run, INSTALL)
    assert run.value("elevator_qty_contract") == 6 and run.value("interest_term") == "违约金"
    assert "2024年1月8日" in run.text and "2023年3月3日" not in run.text
    assert run.extracted == [INSTALL] and run.signed == [INSTALL]
    # 买卖合同只识别了开头几页；开头几页计入页数、不重复识别
    assert Counter(run.ocred) == Counter([*((SALE, n) for n in (1, 2, 3)), *((INSTALL, n) for n in range(1, 7))])
    assert run.used == len(run.ocred) + len(run.signed)


def test_the_number_decides_not_the_kind_of_contract(monkeypatch):
    run = _Run(monkeypatch, _case(_contract(INSTALL), _contract(SALE), approval=APPROVAL_TEXT.replace("9000050", "9000051")))
    _assert_from(run, SALE)


def test_citing_the_other_number_does_not_count(monkeypatch):
    pages = _pages(*_OF[SALE])
    pages[2] += "\n与合同编号：XX9000050的安装合同配套"
    run = _Run(monkeypatch, _case(_contract(SALE, pages=pages), _contract(INSTALL)))
    _assert_from(run, INSTALL)


def test_values_from_the_other_text_contract_are_replaced(monkeypatch):
    """初次抽取时只有买卖合同（文字版）有字，条款都取自它；编号对得上的是扫描的安装合同。"""
    given = {**_nodes(SALE), "contract_no": _from("XX9000051", SALE), "warranty_period": _from("发货", SALE),
             "defendant_name": _from("虚构买卖甲方有限公司", SALE)}
    run = _Run(monkeypatch, _case(_contract(SALE, scanned=False), _contract(INSTALL)), given)
    _assert_from(run, INSTALL)
    assert run.value("contract_no") == "XX9000050"
    # 安装合同里没读到的留空，出处写明去掉了什么
    assert run.value("warranty_period") is None and SALE in run.src("warranty_period")
    assert run.value("defendant_name") == "虚构安装甲方有限公司"
    assert "仲裁" not in run.text and "XX9000051" not in run.text


def test_text_case_contract_is_kept_and_the_scan_is_not_read_further(monkeypatch):
    run = _Run(monkeypatch, _case(_contract(SALE), _contract(INSTALL, scanned=False)), _nodes(INSTALL))
    _assert_from(run, INSTALL)
    assert run.ocred == [(SALE, n) for n in (1, 2, 3)] and run.extracted == []


@pytest.mark.parametrize("sale_scanned", [True, False])
def test_quoted_clause_is_read_from_the_case_contract(monkeypatch, sale_scanned):
    """审批表引述了付款条款（#366）：认准后从本案合同重新取。"""
    quote = _nodes(INSTALL)["payment_clause_text"]["value"]
    files = _case(_contract(SALE, sale_scanned), _contract(INSTALL, sale_scanned), approval=f"{APPROVAL_TEXT}\n沟通说明：{quote}")
    run = _Run(monkeypatch, files, {"payment_clause_text": _from(quote)})
    assert run.value("payment_clause_text") == quote
    assert INSTALL in run.src("payment_clause_text") and run.extracted == [INSTALL]


def test_breach_clause_not_reached_is_not_taken_as_not_agreed(monkeypatch):
    """认准了、但条款页识别失败：原来取自另一份的违约条款去掉，也不当成合同未约定。"""
    install = _contract(INSTALL)
    files = _case(_contract(SALE, scanned=False), install)
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_OCR_PAGES", 3)
    run = _Run(monkeypatch, files, _nodes(SALE), extracted={INSTALL: {}})
    assert run.value("breach_clause_text") is None and run.value("interest_rate_basis") is None
    assert "LPR" not in run.text and "万分之五" not in run.text


def test_vge_units_are_counted_in_the_case_contract_only(monkeypatch):
    """合同 6 台、验收 5 台：另一份合同设备清单里的家用电梯不算本案的。"""
    vge = "<table><tr><td>型号</td><td>台数</td></tr><tr><td>VGE-320</td><td>1</td></tr></table>"
    sale = _pages(*_OF[SALE])
    sale[1] += vge
    run = _Run(monkeypatch, _case(_contract(SALE, pages=sale), _contract(INSTALL)), {"elevator_qty_by_acceptance": _from(5)})
    assert "elevator_qty_vge" not in run.fields and run.value("elevator_qty_by_contract") == 6


def test_approval_amounts_follow_the_case_contract(monkeypatch):
    """审批表同时列买卖、安装两栏金额：按认准的那一份取。"""
    approval = (
        "诉讼审批表\n合同号\nXX9000050\n买卖合同总额 900,000 已付款金额 800,000 未付款金额 100,000\n"
        "安装合同总额 200,000 已付款金额 150,000 未付款金额 50,000"
    )
    files = _case(_contract(SALE), _contract(INSTALL), approval=approval)
    run = _Run(monkeypatch, files, {"total_amount": _from(1100000)})
    assert float(run.value("total_amount")) == 200000 and "安装合同栏" in run.src("total_amount")


# ── 认不准 ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("sale_no, install_no, approval, why", [
    ("XX9000051", "XX9000052", APPROVAL_TEXT, "没有一份的合同编号与审批表对得上"),
    ("XX9000051", "XX9000050-A", APPROVAL_TEXT, "没有一份的合同编号与审批表对得上"),
    ("XX9000050", "XX9000050", APPROVAL_TEXT, "有2份的合同编号与审批表对得上"),
    ("XX9000051", "XX9000050", APPROVAL_TEXT.replace("XX9000050", "XX9000050、XX9000051"), "有2份的合同编号与审批表对得上"),
    ("XX9000051", "XX9000050", APPROVAL_TEXT.replace("合同号\nXX9000050\n", ""), "审批表上没读到合同编号"),
], ids=["都对不上", "多一个后缀", "编号相同", "审批表列了两个", "审批表没有编号"])
@pytest.mark.parametrize("sale_first", [True, False])
def test_unclear_contracts_leave_the_fields_blank(monkeypatch, sale_no, install_no, approval, why, sale_first):
    contracts = [_contract(SALE, number=sale_no), _contract(INSTALL, number=install_no)]
    files = _case(*(contracts if sale_first else contracts[::-1]), approval=approval, more=(_strategic(),))
    # contract_no 是模型取的，不能拿来证明哪份是本案合同
    run = _Run(monkeypatch, files, {"contract_no": _from("XX9000050")})
    _assert_left_blank(run)
    assert why in run.src("payment_clause_text")
    assert SALE in run.src("payment_clause_text") and INSTALL in run.src("payment_clause_text")
    assert run.extracted == [] and run.signed == []


@pytest.mark.parametrize("error", [RuntimeError("OCR 不可用"), TimeoutError("超时")])
@pytest.mark.parametrize("failing", [None, (SALE,)], ids=["全部失败", "只有另一份失败"])
def test_ocr_failure_leaves_the_fields_blank(monkeypatch, error, failing):
    run = _Run(monkeypatch, _case(_contract(SALE), _contract(INSTALL), more=(_strategic(),)), ocr_error=error, fail_names=failing)
    _assert_left_blank(run)
    assert SALE in run.src("payment_clause_text") and "没有识别全" in run.src("payment_clause_text")


def test_page_limit_covers_the_first_pages(monkeypatch):
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_TOTAL_OCR_PAGES", 3)
    run = _Run(monkeypatch, _case(_contract(SALE), _contract(INSTALL)))
    _assert_left_blank(run)
    assert len(run.ocred) == run.used == 3 and "扫描识别页数已达上限" in run.src("payment_clause_text")


def test_values_already_taken_from_a_text_contract_are_kept_for_review(monkeypatch):
    files = _case(_contract(SALE, scanned=False, number="XX9000052"), _contract(INSTALL, number="XX9000053"), more=(_strategic(),))
    given = {**_nodes(SALE), "contract_sign_date": _from("2024-05-06"), "warranty_period": _from("36个月", STRATEGIC)}
    run = _Run(monkeypatch, [_file(APPROVAL, "审批表", [f"{APPROVAL_TEXT}\n签约时间 2024-05-06"]), *files[1:]], given)
    for key in ("payment_clause_text", "contract_party_a", "elevator_qty_by_contract", "dispute_clause_text"):
        assert run.value(key) == given[key]["value"] and UNCLEAR in run.src(key) and "待核实" in run.src(key), key
    assert run.value("contract_sign_date") == "2024-05-06" and UNCLEAR not in run.src("contract_sign_date")
    assert run.value("warranty_period") is None and "战略合同" in run.src("warranty_period")
    assert "合同未约定" not in run.src("handover_text")  # 移交条款可能写在没取的那份里


def test_text_contract_without_breach_clause_is_not_taken_as_not_agreed(monkeypatch):
    """文字版那份没有违约、争议条款：可能写在分不清的扫描合同里。"""
    pages = ["虚构项目电梯合同\n合同编号：XX9000052", "第二条　付款方式：发货前甲方支付设备款的70%。"]
    run = _Run(monkeypatch, _case(_contract(SALE, scanned=False, pages=pages), _contract(INSTALL, number="XX9000053")))
    assert run.value("interest_rate_basis") is None and run.value("court_district") is None
    assert "LPR" not in run.text and "被告住所地" not in run.text


def test_no_more_pages_are_read_for_the_quantity_check(monkeypatch):
    given = {"elevator_qty_by_contract": _from(9, SALE), "elevator_qty_by_acceptance": _from(6)}
    run = _Run(monkeypatch, _case(_contract(SALE, scanned=False, number="XX9000052"), _contract(INSTALL, number="XX9000053")), given)
    assert run.ocred == [(INSTALL, n) for n in (1, 2, 3)]


def test_price_table_of_an_unclear_contract_is_not_used(monkeypatch):
    table = (
        "一体化合同价格表（单位：元）\n| 序号 | 设备总价 |\n| 小计 | 150000 |\n"
        "| 序号 | 安装总价 |\n| 小计 | 50000 |\n| 总计 | 200000 |"
    )
    pages = [f"虚构项目合同\n合同编号：XX9000052\n{table}", FILLER]
    priced = _contract(SALE, scanned=False, pages=pages)
    assert nodes_mod.apply_integrated_contract_amounts(alone := {}, [priced]) is None and alone["contract_equipment_amount"]["value"]
    files = _case(priced, _contract(INSTALL, number="XX9000053"), approval=f"{APPROVAL_TEXT} 一体化")
    run = _Run(monkeypatch, files)
    assert run.value("contract_equipment_amount") is None and run.value("contract_install_amount") is None


# ── 只有一份合同 ──────────────────────────────────────────────────────────────
def test_single_contract_is_read_whatever_its_number(monkeypatch):
    run = _Run(monkeypatch, _case(_contract(INSTALL, number="XX9000099")))
    _assert_from(run, INSTALL)
    assert sorted(run.ocred) == [(INSTALL, n) for n in range(1, 7)] and UNCLEAR not in run.text


@pytest.mark.parametrize("name, marked", [("虚构移交单.pdf", True), ("虚构企查查截图.pdf", False)])
def test_unknown_material_marks_what_the_scan_supplied(monkeypatch, name, marked):
    """只有一份合同、另有类型不明的材料：照常取，提醒核对；工商登记材料不算。"""
    unknown = _file(name, "未知", [FILLER], scanned=True)
    nodes = {**_nodes(INSTALL), "warranty_period": _from("24个月", INSTALL)}
    given = {"acceptance_latest_date": _from("2024年2月1日"), "retention_unpaid_amount": _from("50000")}
    run = _Run(monkeypatch, _case(_contract(INSTALL), more=(unknown,)), given, extracted={INSTALL: nodes})
    _assert_from(run, INSTALL)
    for key in ("payment_clause_text", "contract_sign_date", "contract_party_a", "elevator_qty_by_contract"):
        assert (f"类型不明的材料《{name}》" in run.src(key)) is marked, key
    assert "类型不明" not in run.src("total_amount")
    # 提醒里的文件名（移交单）不能当成质保期的起算点
    assert "不是自验收合格之日起算" not in run.src("warranty_expiry_sentence") + run.src("penalty_start_date")


def test_fields_stay_blank_when_derived_again(monkeypatch):
    """律师在审核页改了别的字段、派生字段重算：仍不按未约定写。"""
    run = _Run(monkeypatch, _case(_contract(SALE), _contract(INSTALL, number="XX9000053")))
    apply_derived_fields(run.fields)
    assert run.value("interest_rate_basis") is None and "LPR" not in render_complaint(run.fields)
