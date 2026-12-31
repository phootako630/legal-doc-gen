# 材料里有几份合同、其中有扫描件（#369）：按合同编号认本案合同，认准了只从那一份取，认不准留空、不当成「合同未约定」。
# 从认本案合同、初次抽取一直跑到起诉状正文；OCR 与 LLM 一律打桩，材料全部虚构。
import asyncio
import copy
import json
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from app.agent import nodes as nodes_mod
from app.agent.runner import run_analyze, run_resume
from app.main import app
from app.services import file_store
from app.services.complaint_renderer import render_complaint
from app.services.derived_fields import (
    _CONTRACT_BASIS,
    _DERIVERS,
    apply_derived_fields,
    contract_unclear_fields,
)
from app.services.extraction import build_combined_text
from app.services.page_reads import read_and_unread
from app.services.review_checks import recheck, recheck_edited, still_unclear_fields

APPROVAL, INSTALL, SALE, STRATEGIC = "虚构审批表.pdf", "虚构安装合同.pdf", "虚构买卖合同.pdf", "虚构战略合同.pdf"
APPROVAL_TEXT = "诉讼审批表\n合同号\nXX9000050\n合同总额 200000 已付 150000 未付 50000"
MENTION = "沟通说明：同项目买卖合同编号：XX9000051，已另行结清"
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


def _file(name: str, kind: str, pages: list[str], scanned: bool = False, layer: tuple[int, ...] = ()) -> dict:
    """layer：扫描件里有文字层的页，初次抽取时模型看得到。"""
    known = [{"page": n, "text": t} for n, t in enumerate(pages, 1) if not scanned or n in layer]
    return {
        "filename": name, "identified_type": kind, "is_scanned": scanned, "page_count": len(pages),
        "text": "\n\n".join(p["text"] for p in known), "pages": known,
        "file_id": file_store.put(json.dumps(pages, ensure_ascii=False).encode()) if scanned else None,
    }


def _contract(name: str, scanned: bool = True, number: str | None = None, pages: list[str] | None = None,
              layer: tuple[int, ...] = ()) -> dict:
    no, *rest = _OF[name]
    return _file(name, "合同", pages or _pages(number or no, *rest), scanned, layer)


def _case(*contracts: dict, approval: str = APPROVAL_TEXT, more: tuple[dict, ...] = ()) -> list[dict]:
    return [_file(APPROVAL, "审批表", [approval]), *contracts, *more]


def _strategic() -> dict:
    text = "战略合作协议\n第八条　货到付清全部价款。\n第九条　每逾期一日按万分之九支付违约金。\n第十条　提交战略仲裁委员会仲裁。质保期36个月"
    return _file(STRATEGIC, "战略合同", [text])


_STRATEGIC_NODES = {k: {"value": v, "src": f"《{STRATEGIC}》"} for k, v in {
    "payment_clause_location": "第八条", "payment_clause_text": "货到付清全部价款", "breach_interest_rate_text": "每日万分之九的标准",
    "breach_clause_text": "每逾期一日按万分之九支付违约金", "dispute_clause_text": "提交战略仲裁委员会仲裁", "warranty_period": "36个月",
}.items()}


_LEADER = {"payment": "payment_clause_text", "breach": "breach_clause_text", "arbitration": "dispute_clause_text", "dispute": "dispute_clause_text"}


def _read(nodes: dict, text: str) -> dict:
    """模型从这些文字里能抽出的字段：条款位置、归纳、利率、仲裁机构随所在条款的原文。"""
    def seen(key: str, node: dict) -> bool:
        leader = next((k for p, k in _LEADER.items() if key.startswith(p)), key)
        value = nodes.get(leader, node)["value"]
        return (f"共{value}台" if key == "elevator_qty_by_contract" else str(value)) in text
    return {k: dict(n) for k, n in nodes.items() if n["value"] is not None and seen(k, n)}


class _Run:
    """
    跑完认本案合同之后的各节点；记下初次抽取看到的材料、识别了哪些页、定向抽取了哪些文件。初次抽取时模型先看 prefer 那份
    合同，再看其余的，只看得到有文字的；fields 是它从其他材料取到的（写在没给它看的材料上的不算）。
    """

    def __init__(self, monkeypatch, files: list[dict], fields: dict | None = None, ocr_error: Exception | None = None,
                 extracted: dict | None = None, fail_names: tuple[str, ...] | None = None,
                 prefer: str = SALE, fail_pages: tuple[int, ...] | None = None):
        self.ocred: list[tuple[str, int]] = []
        self.extracted: list[str] = []
        self.signed: list[str] = []
        names = {file_store.get(f["file_id"]): f["filename"] for f in files if f.get("file_id")}
        nodes = {INSTALL: _nodes(INSTALL), SALE: _nodes(SALE), STRATEGIC: _STRATEGIC_NODES, **(extracted or {})}

        async def ocr(pdf: bytes, page: int) -> str:
            self.ocred.append((names[pdf], page))
            if ocr_error and (fail_names is None or names[pdf] in fail_names) and (fail_pages is None or page in fail_pages):
                raise ocr_error
            return json.loads(pdf)[page - 1]

        async def sign(pdf: bytes, page: int) -> str:
            self.signed.append(names[pdf])
            return "{}"

        async def extract(file: dict) -> dict:
            self.extracted.append(file["filename"])
            return _read(nodes.get(file["filename"], {}), "".join(p["text"] for p in file["pages"]))

        async def chat(_messages, json_mode: bool = False):
            hidden = {f["filename"] for f in files} - {n for n, t in self.shown.items() if t}
            found = {k: dict(n) for k, n in given.items() if not any(f"《{n_}》" in n["src"] for n_ in hidden)}
            for name in sorted((n for n in self.shown if n in nodes and n != STRATEGIC), key=lambda n: n != prefer):
                found = {**_read(nodes[name], self.shown[name]), **found}
            return found

        def combined(shown: list[dict]) -> str:
            self.shown = {f["filename"]: f["text"] for f in shown}
            self.prompt = build_combined_text(shown)
            return self.prompt

        monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
        monkeypatch.setattr(nodes_mod, "ocr_signature_page", sign)
        monkeypatch.setattr(nodes_mod, "_extract_clauses", extract)
        monkeypatch.setattr(nodes_mod, "chat", chat)
        monkeypatch.setattr(nodes_mod, "build_combined_text", combined)
        monkeypatch.setattr(nodes_mod, "interrupt", lambda _payload: {})
        given = {"total_amount": _from(200000), "paid_amount": _from(150000), "unpaid_amount": _from(50000), **(fields or {})}
        state = {"files": copy.deepcopy(files), "scanned_filenames": [f["filename"] for f in files if f["is_scanned"]]}
        for node in ("case_contract_node", "extract_node", "ocr_augment_node", "signature_ocr_node", "contract_scan_node", "validate_node"):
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


def _assert_left_blank(run: _Run, more: str = "") -> None:
    """条款、签约日期、甲乙方、台数都留空，起诉状既没有按「未约定」写，也没有另一份或战略合同的条款。"""
    for key in _nodes(INSTALL):
        assert run.value(key) is None, key
        assert UNCLEAR in run.src(key) and "多份合同" in run.src(key), key
    assert run.value("interest_term") is None and run.value("interest_rate_basis") is None
    assert run.value("court_district") is None and "故原告向【待补充】人民法院提起" in run.text
    assert not any(word in run.text for word in ("LPR", "贷款市场报价利率", "被告住所地", "仲裁", "万分之", "70%", "货到付清"))
    assert f"【待补充】（材料里有多份合同，{UNCLEAR}，请核对{more}）" in run.text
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
    assert read_and_unread(run.files[SALE]) == ([1, 2, 3], [4, 5, 6])  # 材料面板照样列出读过的页


def test_the_number_decides_not_the_kind_of_contract(monkeypatch):
    run = _Run(monkeypatch, _case(_contract(INSTALL), _contract(SALE), approval=APPROVAL_TEXT.replace("9000050", "9000051")))
    _assert_from(run, SALE)


def test_citing_the_other_number_does_not_count(monkeypatch):
    pages = _pages(*_OF[SALE])
    pages[2] += "\n与合同编号：XX9000050的安装合同配套"
    run = _Run(monkeypatch, _case(_contract(SALE, pages=pages), _contract(INSTALL)))
    _assert_from(run, INSTALL)


def test_the_other_text_contract_is_not_shown_to_the_first_extraction(monkeypatch):
    """买卖合同是文字版、编号对得上的是扫描的安装合同：初次抽取看不到买卖合同，也看不到刚识别的开头几页。"""
    given = {"contract_no": _from("XX9000051", SALE), "warranty_period": _from("发货", SALE)}
    run = _Run(monkeypatch, _case(_contract(SALE, scanned=False), _contract(INSTALL)), given)
    _assert_from(run, INSTALL)
    assert SALE not in run.prompt and run.shown == {APPROVAL: APPROVAL_TEXT, INSTALL: ""}
    assert run.value("warranty_period") is None and run.value("defendant_name") == "虚构安装甲方有限公司"
    assert "仲裁" not in run.text and "XX9000051" not in run.text


def test_text_case_contract_is_kept_and_the_scan_is_not_read_further(monkeypatch):
    run = _Run(monkeypatch, _case(_contract(SALE), _contract(INSTALL, scanned=False)), _nodes(INSTALL))
    _assert_from(run, INSTALL)
    assert run.ocred == [(SALE, n) for n in (1, 2, 3)] and run.extracted == [] and run.used == 3


@pytest.mark.parametrize("sale_scanned", [True, False])
def test_quoted_clause_is_read_from_the_case_contract(monkeypatch, sale_scanned):
    """审批表引述了付款条款（#366）：认准后从本案合同重新取。"""
    quote = _nodes(INSTALL)["payment_clause_text"]["value"]
    files = _case(_contract(SALE, sale_scanned), _contract(INSTALL, sale_scanned), approval=f"{APPROVAL_TEXT}\n沟通说明：{quote}")
    run = _Run(monkeypatch, files, {"payment_clause_text": _from(quote)})
    assert run.value("payment_clause_text") == quote
    assert INSTALL in run.src("payment_clause_text") and run.extracted == [INSTALL]


def test_breach_clause_not_reached_is_not_taken_as_not_agreed(monkeypatch):
    """认准了、但页数用完没读到条款页：原来取自另一份的违约条款去掉，也不当成合同未约定。"""
    install = _contract(INSTALL)
    files = _case(_contract(SALE, scanned=False), install)
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_OCR_PAGES", 3)
    run = _Run(monkeypatch, files, _nodes(SALE), extracted={INSTALL: {}})
    assert run.value("breach_clause_text") is None and run.value("interest_rate_basis") is None
    assert "LPR" not in run.text and "万分之五" not in run.text


_VGE = "<table><tr><td>型号</td><td>台数</td></tr><tr><td>VGE-320</td><td>1</td></tr></table>"


def test_vge_units_are_counted_in_the_case_contract_only(monkeypatch):
    """合同 6 台、验收 5 台：另一份合同设备清单里的家用电梯不算本案的。"""
    sale = _pages(*_OF[SALE])
    sale[1] += _VGE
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


# ── 认准了：从初次抽取起，等同于只上传了本案合同 ────────────────────────────────────────
_CLAUSE_PAGES = (1, 3, 4, 6)  # 部分扫描件：封面、台数页、条款页、签章页有文字层
_KINDS = {"文字版": {"scanned": False}, "扫描件": {}, "部分扫描": {"layer": _CLAUSE_PAGES}}


@pytest.mark.parametrize("sale, install", [
    (a, b) for a in _KINDS for b in _KINDS if (a, b) != ("文字版", "文字版")
], ids=lambda kind: kind)
@pytest.mark.parametrize("more", [(), (STRATEGIC,)], ids=["", "另有战略合同"])
def test_same_result_as_uploading_only_the_case_contract(monkeypatch, sale, install, more):
    case, more = _contract(INSTALL, **_KINDS[install]), tuple(_strategic() for _ in more)
    given = {"contract_no": _from("XX9000050")}
    alone = _Run(monkeypatch, _case(case, more=more), given)
    run = _Run(monkeypatch, _case(_contract(SALE, **_KINDS[sale]), case, more=more), given)
    assert run.prompt == alone.prompt
    assert {k: run.value(k) for k in run.fields} == {k: alone.value(k) for k in alone.fields} and run.text == alone.text
    _assert_from(run, INSTALL)


def _same_as_alone(monkeypatch, case: dict, given: dict | None = None, failing: tuple[int, ...] = ()) -> _Run:
    """本案合同与买卖合同一起上传，failing 这几页识别失败：字段、出处、起诉状正文、读过的页与只上传本案合同时相同。"""
    how = {"ocr_error": TimeoutError("超时"), "fail_pages": failing}
    alone = _Run(monkeypatch, _case(case), given, **how)
    run = _Run(monkeypatch, _case(_contract(SALE), case), given, **how)
    assert run.fields == alone.fields and run.text == alone.text
    assert read_and_unread(run.files[INSTALL]) == read_and_unread(alone.files[INSTALL])
    return run


def _short(p: list[str]) -> list[str]:
    return [f"{p[0]}\n{p[2]}", p[1], f"{p[3]}\n{p[5]}", p[4]]


@pytest.mark.parametrize("pages, failing", [
    (_short(_pages(*_OF[INSTALL])), (4,)),
    ([*_pages(*_OF[INSTALL])[:3], FILLER, FILLER, _pages(*_OF[INSTALL])[3], FILLER, _pages(*_OF[INSTALL])[5]], (4, 5)),
], ids=["条款在开头3页", "条款在后面批次"])
def test_failed_pages_after_the_first_ones_do_not_drop_the_contract(monkeypatch, pages, failing):
    """开头几页认合同时已识别，同一批剩下的页全部失败：不算整批失败，不当成合同未约定（PR #403 第 3 轮评审）。"""
    run = _same_as_alone(monkeypatch, _contract(INSTALL, pages=pages), failing=failing)
    _assert_from(run, INSTALL)
    assert run.value("interest_term") == "违约金" and "贷款市场报价利率" not in run.text


_PRICE_TABLE = (
    "一体化合同价格表（单位：元）\n| 序号 | 设备总价 |\n| 小计 | 150000 |\n"
    "| 序号 | 安装总价 |\n| 小计 | 50000 |\n| 总计 | 200000 |"
)


def test_first_pages_are_kept_when_the_quantity_check_has_nothing_left_to_read(monkeypatch):
    """条款已从文字层取全，补读台数时只差认合同时识别过的第 2 页（价格表）：照样写回，校验时用得上。"""
    pages = _pages(*_OF[INSTALL])
    pages[1] = _PRICE_TABLE
    case = _contract(INSTALL, pages=pages, layer=(1, 3, 4, 5, 6))
    run = _same_as_alone(monkeypatch, case, {"elevator_qty_by_acceptance": _from(5), "contract_type": _from("一体化合同")})
    assert float(run.value("contract_equipment_amount")) == 150000 and float(run.value("contract_install_amount")) == 50000


def test_failed_pages_in_the_quantity_check_do_not_stop_it_early(monkeypatch):
    """补读台数时同理：第 2 页认合同时已识别，第 5–9 页失败，照样读到第 10 页的设备清单。"""
    pages = [*_pages(*_OF[INSTALL])[:4], *[FILLER] * 5, _VGE, FILLER, _pages(*_OF[INSTALL])[5]]
    case = _contract(INSTALL, pages=pages, layer=(1, 3, 4, 12))
    run = _same_as_alone(monkeypatch, case, {"elevator_qty_by_acceptance": _from(5)}, failing=(5, 6, 7, 8, 9))
    assert run.value("elevator_qty_vge") == 1


def test_values_also_found_in_the_case_contract_are_not_mixed_up(monkeypatch):
    """另一份的条标题没写「第X条」、台数写汉字，模型写的「第二条」「3台」只在本案合同里碰巧找得到（PR #403 第 2 轮评审）。"""
    sale = _pages(*_OF[SALE])
    sale[2], sale[3] = "一　本合同共三台电梯，双方共同遵守", sale[3].replace("第二条", "二").replace("第三条", "三").replace("第四条", "四")
    install = _pages(*_OF[INSTALL])
    install[2] += "，其中客梯3台、货梯3台"
    install[3] = install[3].replace("第四条", "第六条").replace("第三条", "第五条").replace("第二条", "第二条　工期：六十日。\n第三条")
    where = {"payment_clause_location": "第三条", "breach_interest_clause_location": "第五条", "dispute_clause_location": "第六条"}
    nodes = {
        SALE: {**_nodes(SALE), "elevator_qty_by_contract": _from(3, SALE)},
        INSTALL: {**_nodes(INSTALL), **{k: _from(v, INSTALL) for k, v in where.items()}},
    }
    files = _case(_contract(SALE, pages=sale, layer=_CLAUSE_PAGES), _contract(INSTALL, scanned=False, pages=install))
    run = _Run(monkeypatch, files, extracted=nodes)
    assert {k: run.value(k) for k in where} == where and run.value("elevator_qty_contract") == 6
    assert "依据合同第三条约定" in run.text


@pytest.mark.parametrize("src", ["第二条", "《虚构案件材料.pdf》第二条"], ids=["没写文件名", "写成合并文件名"])
@pytest.mark.parametrize("install_no", ["XX9000050", "XX9000053"], ids=["认准", "认不准"])
def test_sources_that_do_not_name_the_contract(monkeypatch, src, install_no):
    """出处认不出是哪份合同、材料是从合并文件拆出的：另一份的值照样进不来；认不准时都提醒分不清。"""
    names = {SALE: "虚构案件材料(原2-7页).pdf", INSTALL: "虚构案件材料(原8-13页).pdf"}
    contracts = [_contract(SALE, layer=_CLAUSE_PAGES), _contract(INSTALL, scanned=False, number=install_no)]
    files = _case(*({**f, "filename": names[f["filename"]], "origin": {"filename": "虚构案件材料.pdf", "pages": []}} for f in contracts))
    nodes = {names[n]: {k: {**node, "src": src} for k, node in _nodes(n).items()} for n in names}
    run = _Run(monkeypatch, files, extracted=nodes)
    for key, node in _nodes(INSTALL).items():
        assert run.value(key) == node["value"], key
        assert node["value"] is None or (UNCLEAR in run.src(key)) is (install_no == "XX9000053"), key
    assert "万分之五" not in run.text and "70%" not in run.text


def test_pages_read_for_the_other_contract_do_not_crowd_out_the_case_contract(monkeypatch):
    """合同页数上限只够读一份：认另一份用掉的页不占它，不让战略合同的条款顶上。"""
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_OCR_PAGES", 6)
    run = _Run(monkeypatch, _case(_contract(SALE), _contract(INSTALL), more=(_strategic(),)))
    _assert_from(run, INSTALL)
    assert run.used == 10 and "仲裁" not in run.text


def test_two_text_contracts_next_to_a_scan_are_not_mixed(monkeypatch):
    third = _file("虚构维保合同.pdf", "合同", _pages("XX9000052", *_OF[SALE][1:]), scanned=True)
    files = _case(_contract(SALE, scanned=False), _contract(INSTALL, scanned=False), third)
    run = _Run(monkeypatch, files)
    _assert_from(run, INSTALL)
    assert SALE not in run.prompt


def test_text_contracts_are_all_shown_as_before(monkeypatch):
    """几份都是文字版：初次抽取看到的不变，由模型自己选；审批表双栏金额也不按编号取。"""
    approval = (
        "诉讼审批表\n合同号\nXX9000050\n买卖合同总额 900,000 已付款金额 800,000 未付款金额 100,000\n"
        "安装合同总额 200,000 已付款金额 150,000 未付款金额 50,000"
    )
    files = _case(_contract(SALE, scanned=False), _contract(INSTALL, scanned=False), approval=approval)
    run = _Run(monkeypatch, files, {"total_amount": _from(1100000)})
    assert run.prompt == build_combined_text(files) and run.value("payment_clause_text") == _nodes(SALE)["payment_clause_text"]["value"]
    assert float(run.value("total_amount")) == 1100000


@pytest.mark.parametrize("absent", ["违约", "争议"])
def test_clause_absent_from_the_case_contract_reads_as_a_single_contract(monkeypatch, absent):
    """本案合同确实没约定：与只上传这一份时写的一样，不拿另一份的补。"""
    pages = _pages(*_OF[INSTALL])
    pages[3] = "\n".join(line for line in pages[3].splitlines() if ("支付违约金" if absent == "违约" else "争议") not in line)
    case = _contract(INSTALL, scanned=False, pages=pages)
    registry = _file("虚构企查查.pdf", "未知", ["企查查\n企业名称：虚构安装甲方有限公司\n注册地址：江苏省南京市秦淮区虚构路9号"])
    given = {"contract_no": _from("XX9000050"), "defendant_address": _from("江苏省南京市秦淮区虚构路9号", "虚构企查查.pdf")}
    alone = _Run(monkeypatch, _case(case, more=(registry,)), given)
    run = _Run(monkeypatch, _case(_contract(SALE, layer=_CLAUSE_PAGES), case, more=(registry,)), given)
    assert run.text == alone.text
    assert ("贷款市场报价利率" if absent == "违约" else "秦淮区人民法院") in run.text


def test_case_contract_is_kept_across_a_breakpoint(monkeypatch):
    """走真实的图与 checkpoint：台数断点恢复后仍只看本案合同，不重复识别。"""
    files = _case(_contract(SALE), _contract(INSTALL))
    names, ocred = {file_store.get(f["file_id"]): f["filename"] for f in files if f["file_id"]}, Counter()

    async def ocr(pdf: bytes, page: int) -> str:
        ocred[names[pdf], page] += 1
        return json.loads(pdf)[page - 1]

    async def extract(file: dict) -> dict:
        return _read(_nodes(file["filename"]), file["text"])

    async def chat(_messages, json_mode: bool = False):
        return {"total_amount": _from(200000), "elevator_qty_by_acceptance": _from(5)}

    for name, stub in (("ocr_page", ocr), ("_extract_clauses", extract), ("chat", chat)):
        monkeypatch.setattr(nodes_mod, name, stub)
    paused = asyncio.run(run_analyze(files, False))
    assert paused.pending is not None and paused.extracted_fields["elevator_qty_by_contract"]["value"] == 6
    done = asyncio.run(run_resume(paused.run_id, {"elevator_qty": "6"}))
    assert done.pending is None and done.extracted_fields["payment_clause_text"]["value"] == _nodes(INSTALL)["payment_clause_text"]["value"]
    assert ocred == Counter([*((SALE, n) for n in (1, 2, 3)), *((INSTALL, n) for n in range(1, 7))])


# ── 认不准 ────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("sale_no, install_no, approval, why", [
    ("XX9000051", "XX9000052", APPROVAL_TEXT, "没有一份的合同编号与审批表对得上"),
    ("XX9000051", "XX9000050-A", APPROVAL_TEXT, "没有一份的合同编号与审批表对得上"),
    ("XX9000050", "XX9000050", APPROVAL_TEXT, "有2份的合同编号与审批表对得上"),
    ("XX9000051", "XX9000050", APPROVAL_TEXT.replace("XX9000050", "XX9000050、XX9000051"), "审批表写了几个合同编号"),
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
    if "对得上" not in why:  # 审批表的编号不是恰好一个：看了合同也认不准，不识别
        assert run.ocred == [] and run.used == 0


def _analyzed(monkeypatch, install_no: str):
    """走真实的图分析两份文字版合同；返回案件与重算接口（edits 为律师在审核页改的字段）。"""
    files = _case(_contract(SALE), _contract(INSTALL, number=install_no), approval=APPROVAL_TEXT)

    async def ocr(pdf: bytes, page: int) -> str:
        return json.loads(pdf)[page - 1]

    async def chat(_messages, json_mode: bool = False):
        return {"total_amount": _from(200000)}

    async def extract(file: dict) -> dict:
        return _read(_nodes(file["filename"]), file["text"])

    for name, stub in (("ocr_page", ocr), ("_extract_clauses", extract), ("chat", chat)):
        monkeypatch.setattr(nodes_mod, name, stub)
    case = asyncio.run(run_analyze(files, False))
    if case.pending:  # 认不准时问律师是哪一份（#635），这里答「不确定」
        case = asyncio.run(run_resume(case.run_id, {"case_contract": {"choice": "unsure"}}))

    def validate(**edits: str) -> list[str]:
        fields = case.extracted_fields | {k: {"value": v, "src": "律师确认修改"} for k, v in edits.items()}
        body = {"validated_json": fields, "run_id": case.run_id, "edited_originals": {k: case.extracted_fields[k] for k in edits}}
        return TestClient(app).post("/api/validate", json=body).json()["contract_unclear_fields"]

    return case, validate


def test_the_page_is_told_which_fields_wait_for_the_case_contract(monkeypatch):
    """审核页把它们合成一件事（#586）：哪几份、为什么、哪些字段；律师填了争议条款，由它推的管辖法院不再等。"""
    case, validate = _analyzed(monkeypatch, "XX9000053")
    unclear = case.contract_unclear
    assert unclear is not None and unclear.contracts == [SALE, INSTALL]
    assert "没有一份的合同编号与审批表对得上" in unclear.reason
    assert {"payment_clause_text", "dispute_clause_text", "court_district"} <= set(unclear.fields)
    assert "total_amount" not in unclear.fields and set(validate()) == set(unclear.fields)
    after = validate(dispute_clause_text="争议由江苏省南京市秦淮区人民法院管辖")
    assert not {"document_kind", *_COURT} & set(after) and "payment_clause_text" in after
    # 律师改过的仍在内：填好的审核页本来就不列，又清空了的要归在这件事里
    assert "dispute_clause_text" in after


def test_nothing_waits_when_the_case_contract_is_known(monkeypatch):
    case, validate = _analyzed(monkeypatch, "XX9000050")
    assert case.contract_unclear is None and validate() == []


# 审批表另写了合同分公司、台数、质保金和补充协议；乙方换成像原告的分公司（原告名称才会取它）
_BRANCH = "日立电梯（中国）有限公司虚构分公司"
_MORE_APPROVAL = f"{APPROVAL_TEXT}\n合同分公司 集团/营销网络/虚构分公司\n质保金 10000\n台数 6\n验收日期 2024-06-01"
_MORE_FIELDS = {
    "plaintiff_branch_raw": _from("集团/营销网络/虚构分公司"), "contract_type": _from("安装合同"), "supplement_agreement": _from("虚构补充协议"),
    "retention_unpaid_amount": _from(10000), "acceptance_latest_date": _from("2024-06-01"),
    "elevator_qty_by_approval": _from(6), "elevator_qty_by_acceptance": _from(6), "defendant_name": _from("虚构安装甲方有限公司"),
}
_COURT = {"court_district", "jurisdiction_text", "addressee"}
_REGISTRY = {"plaintiff_credit_code", "plaintiff_person_in_charge", "plaintiff_address"}
_BREACH_TERMS = {"interest_term", "interest_rate_basis"}


def _two_scans(monkeypatch, fields: dict | None = None) -> _Run:
    """两份扫描合同都对不上编号：合同字段一概没取。"""
    given = _MORE_FIELDS if fields is None else fields
    return _Run(monkeypatch, _case(_contract(SALE), _contract(INSTALL, number="XX9000053"), approval=_MORE_APPROVAL), given)


def _text_and_scan(monkeypatch) -> _Run:
    """安装合同是文字版、买卖合同是扫描件，都对不上编号：取自文字版的保留、待核实。"""
    pages = [t.replace("虚构电梯有限公司", _BRANCH) for t in _pages("XX9000053", *_OF[INSTALL][1:])]
    nodes = _nodes(INSTALL) | {"contract_party_b": _from(_BRANCH, INSTALL)}
    files = _case(_contract(INSTALL, scanned=False, pages=pages), _contract(SALE), approval=_MORE_APPROVAL)
    return _Run(monkeypatch, files, _MORE_FIELDS, extracted={INSTALL: nodes})


def test_fields_derived_from_an_unclear_contract_wait_with_it(monkeypatch):
    """两份扫描：由没取的合同字段推出的派生字段，出处没写这个原因的也在内；与合同无关的、信息表里没有的不在内。"""
    waiting = set(contract_unclear_fields(_two_scans(monkeypatch).fields))
    assert {
        "plaintiff_name_final", "elevator_qty_contract", "document_kind", "handover_text", "payable_ratio",
        "contract_total_stated", "payment_cite_location", "payment_cite_text", *_BREACH_TERMS, *_COURT,
    } <= waiting
    assert not {"elevator_qty", "supplement_sentence", "total_amount", "plaintiff_phone", *_REGISTRY} & waiting


def test_plaintiff_left_blank_waits_with_the_contract(monkeypatch):
    """审批表没写合同分公司、原告名称空着没有出处：原告三栏查不了信息表，也是因为合同没取。"""
    fields = {k: v for k, v in _MORE_FIELDS.items() if k != "plaintiff_branch_raw"} | {"plaintiff_name_final": {"value": None, "src": ""}}
    run = _two_scans(monkeypatch, fields)
    assert run.value("plaintiff_name_final") is None and run.src("plaintiff_name_final") == ""
    assert {"plaintiff_name_final", *_REGISTRY} <= set(contract_unclear_fields(run.fields))


def test_fields_derived_from_the_text_contract_wait_with_it(monkeypatch):
    """一份文字版、一份扫描：由文字版合同推出的值也要等认准了再核对。"""
    run = _text_and_scan(monkeypatch)
    assert run.value("plaintiff_name_final") == _BRANCH and UNCLEAR not in run.src("plaintiff_name_final")
    waiting = set(contract_unclear_fields(run.fields))
    assert {
        "plaintiff_name_final", "defendant_name", "contract_total_stated", "payable_ratio", "handover_text",
        "payment_cite_text", "interest_rate_basis", "breach_clause_sentence", "court_district", "jurisdiction_text",
    } <= waiting
    assert not {"elevator_qty", "supplement_sentence", "total_amount", *_REGISTRY} & waiting


def _after(fields: dict, **edits: str) -> set[str]:
    """律师在审核页改了这些字段、重算之后仍在等的。"""
    edited = fields | {k: {**(fields.get(k) or {}), "value": v, "src": "律师人工确认修改"} for k, v in edits.items()}
    originals = {k: fields[k] for k in edits}
    fresh = {k: node for result in recheck_edited(edited, originals) for k, node in result.refreshed.items()}
    return set(still_unclear_fields(recheck(edited).fields, originals | fresh))


@pytest.mark.parametrize("edits, released, still", [
    ({"dispute_clause_text": "争议由江苏省南京市秦淮区人民法院管辖"}, {"document_kind", *_COURT}, {"dispute_clause_text"}),
    # 工程地点也没取，但条款写的是被告所在地，与它无关
    ({"dispute_clause_text": "由被告所在地人民法院管辖"}, {"document_kind", *_COURT}, {"project_site"}),
    ({"dispute_clause_text": "由工程所在地人民法院管辖"}, {"document_kind"}, _COURT),
    ({"dispute_clause_text": "由工程所在地人民法院管辖", "project_site": "江苏省南京市秦淮区虚构路1号"}, _COURT, set()),
    ({"dispute_clause_text": "由合同签订地人民法院管辖"}, {"document_kind"}, _COURT),
    ({"dispute_clause_text": "提交虚构仲裁委员会仲裁"}, {"document_kind", *_COURT}, {"arbitration_institution"}),
    ({"dispute_clause_text": "申请仲裁"}, {"document_kind", "court_district"}, {"jurisdiction_text", "addressee"}),
    ({"dispute_clause_text": ""}, set(), {"dispute_clause_text", "document_kind", *_COURT}),
    ({"document_kind": "仲裁申请书"}, _COURT, {"dispute_clause_text"}),  # 律师定了文书类型，机构请律师填，不等合同
    ({"contract_party_b": _BRANCH}, {"plaintiff_name_final"}, {"payment_clause_text"}),
    ({"breach_interest_rate_text": "每日万分之三"}, _BREACH_TERMS, {"breach_clause_text"}),
    ({"payment_clause_text": "安装完成后甲方支付合同总价的100%"}, {"payment_cite_text", "payable_ratio"}, {"payment_cite_location", "handover_text"}),
    ({"payment_clause_text": "1.1 安装完成后甲方支付合同总价的100%"}, {"payment_cite_text", "payment_cite_location"}, {"payment_clause_location"}),
    ({"contract_total_in_contract": "180000"}, {"contract_total_stated"}, set()),
], ids=["点名法院", "被告所在地", "工程所在地没取", "工程所在地已填", "签订地没取", "写了仲裁机构", "没写仲裁机构", "清空", "定为仲裁",
        "合同乙方", "违约利率", "付款条款", "付款条款带编号", "原合同总价"])
def test_filling_a_contract_field_releases_what_it_settles(monkeypatch, edits, released, still):
    fields = _two_scans(monkeypatch).fields
    before = set(contract_unclear_fields(fields))
    after = _after(fields, **edits)
    assert released <= before and not released & after
    assert still <= after


@pytest.mark.parametrize("key", ["court_district", "elevator_qty_contract", "plaintiff_name_final"])
def test_editing_a_derived_field_releases_nothing_else(monkeypatch, key):
    fields = _two_scans(monkeypatch).fields
    assert _after(fields, **{key: "虚构填写"}) == set(contract_unclear_fields(fields))


def test_daily_penalty_waits_for_the_payment_term(monkeypatch):
    """律师填了按日计付的违约金：每日金额定了，起算日还要看没取的付款条款，暂计金额跟着等。"""
    run = _two_scans(monkeypatch)
    rate = {"breach_interest_rate_text": "每逾期一日支付违约金200元"}
    after = _after(run.fields, **rate)
    assert "penalty_daily_text" not in after and {"penalty_start_date", "penalty_amount"} <= after
    paid = _after(run.fields, **rate, payment_clause_text="验收合格后30日内支付合同总价的100%")
    assert not {"penalty_start_date", "penalty_amount"} & paid


# 不由合同字段推出，或合同字段只影响附注、措辞，不因分不清合同而等的派生字段
_NOT_FROM_CONTRACT = {
    "plaintiff_rep_label", "plaintiff_phone", "contract_action", "price_term", "elevator_qty", "penalty_until_date", "debt_term",
    "supplement_sentence", "paid_note", "unpaid_note", "payable_amount",
}


def test_every_derived_field_says_whether_it_depends_on_the_contract():
    """新加派生字段必须归类：漏了的话，分不清合同时它会散在「需处理」清单的外面。"""
    assert set(_CONTRACT_BASIS).isdisjoint(_NOT_FROM_CONTRACT)
    assert set(_CONTRACT_BASIS) | _NOT_FROM_CONTRACT == {key for key, _, _ in _DERIVERS}


def test_sources_say_the_contract_is_unclear_not_unread(monkeypatch):
    """不是没读到，是分不清哪一份、没有取：出处写明，仍标待核实，不被当成冲突；取值照旧。"""
    run = _two_scans(monkeypatch)
    for key, value in {
        "plaintiff_name_final": _BRANCH, "elevator_qty_contract": 6, "document_kind": "民事起诉状", "handover_text": "已全部移交被告",
        "payable_ratio": "100%", "contract_total_stated": None,
    }.items():
        src = run.src(key)
        assert run.value(key) == value, key
        assert src.count(UNCLEAR) == 1 and "未取" in src and ("待核实" in src or value is None), src
        assert not any(word in src for word in ("未识别", "冲突", "不一致")), src
    assert f"合同总价为¥【待补充】（材料里有多份合同，{UNCLEAR}，请核对）" in run.text


@pytest.mark.parametrize("error", [RuntimeError("OCR 不可用"), TimeoutError("超时")])
@pytest.mark.parametrize("failing", [None, (SALE,)], ids=["全部失败", "只有另一份失败"])
def test_ocr_failure_leaves_the_fields_blank(monkeypatch, error, failing):
    run = _Run(monkeypatch, _case(_contract(SALE), _contract(INSTALL), more=(_strategic(),)), ocr_error=error, fail_names=failing)
    _assert_left_blank(run)
    assert SALE in run.src("payment_clause_text") and "第1–3页没有识别到" in run.src("payment_clause_text")


def test_page_limit_covers_the_first_pages(monkeypatch):
    monkeypatch.setattr(nodes_mod, "AGENT_MAX_TOTAL_OCR_PAGES", 3)
    run = _Run(monkeypatch, _case(_contract(SALE), _contract(INSTALL)))
    _assert_left_blank(run, "；扫描识别页数已达上限，可能未读到")
    assert len(run.ocred) == run.used == 3 and "扫描识别页数已达上限" in run.src("payment_clause_text")
    assert "依据合同【待补充】（材料里有多份合同，分不清哪一份是本案合同，请核对；扫描识别页数已达上限" in run.text


def test_values_already_taken_from_a_text_contract_are_kept_for_review(monkeypatch):
    files = _case(_contract(SALE, scanned=False, number="XX9000052"), _contract(INSTALL, number="XX9000053"), more=(_strategic(),))
    given = {**_nodes(SALE), "contract_sign_date": _from("2024-05-06"), "warranty_period": _from("36个月", STRATEGIC)}
    run = _Run(monkeypatch, [_file(APPROVAL, "审批表", [f"{APPROVAL_TEXT}\n签约时间 2024-05-06"]), *files[1:]], given)
    for key in ("payment_clause_text", "contract_party_a", "elevator_qty_by_contract", "dispute_clause_text"):
        assert run.value(key) == given[key]["value"] and UNCLEAR in run.src(key) and "待核实" in run.src(key), key
    assert run.value("contract_sign_date") == "2024-05-06" and UNCLEAR not in run.src("contract_sign_date")
    assert run.value("warranty_period") is None and STRATEGIC not in run.prompt
    assert "合同未约定" not in run.src("handover_text")  # 移交条款可能写在没取的那份里


def test_values_from_a_partly_scanned_contract_are_cleared(monkeypatch):
    """都对不上，其中一份部分页有文字层：那几页也不给初次抽取看。"""
    files = _case(_contract(SALE, number="XX9000061", layer=_CLAUSE_PAGES), _contract(INSTALL, number="XX9000062"))
    given = {**_nodes(SALE), "contract_no": _from("XX9000061", SALE), "defendant_name": _from("虚构买卖甲方有限公司", SALE),
             "contract_type": _from("买卖合同", SALE)}
    run = _Run(monkeypatch, files, given)
    _assert_left_blank(run)
    for key in ("contract_no", "defendant_name", "contract_type", "payment_clause_text"):
        assert run.value(key) is None, key
    assert run.shown == {APPROVAL: APPROVAL_TEXT, SALE: "", INSTALL: ""}
    assert "民 事 起 诉 状" in run.text and "XX9000061" not in run.text


@pytest.mark.parametrize("approval, install_no", [
    (f"{APPROVAL_TEXT}\n{MENTION}", "XX9000056"), (f"{APPROVAL_TEXT}\n{MENTION}".replace("XX9000050", "（模糊）"), "XX9000050"),
], ids=["本案编号认错一位", "合同号栏没读到"])
def test_a_number_mentioned_in_the_approval_text_does_not_pick_the_contract(monkeypatch, approval, install_no):
    files = _case(_contract(SALE), _contract(INSTALL, number=install_no), approval=approval)
    run = _Run(monkeypatch, files, {"contract_no": _from("XX9000050")})
    _assert_left_blank(run)
    assert run.value("contract_no") == "XX9000050"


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


def test_vge_units_of_an_unclear_contract_are_not_counted(monkeypatch):
    """分不清合同时出现过 VGE 只提醒核对：台数是没有取，不是没认出来。"""
    pages = _pages("XX9000052", *_OF[SALE][1:])
    pages[1] += _VGE
    given = {"elevator_qty_by_contract": _from(9, SALE), "elevator_qty_by_acceptance": _from(6)}
    run = _Run(monkeypatch, _case(_contract(SALE, scanned=False, pages=pages), _contract(INSTALL, number="XX9000053")), given)
    assert run.value("elevator_qty_vge") is None and "elevator_qty_vge" in contract_unclear_fields(run.fields)
    assert UNCLEAR in run.src("elevator_qty_vge") and "未能自动识别" not in run.src("elevator_qty_vge")


def test_price_table_of_an_unclear_contract_is_not_used(monkeypatch):
    pages = [f"虚构项目合同\n合同编号：XX9000052\n{_PRICE_TABLE}", FILLER]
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


@pytest.mark.parametrize("scanned", [True, False], ids=["部分扫描件", "文字版"])
def test_unknown_material_marks_values_already_taken_from_the_scan(monkeypatch, scanned):
    """初次抽取已从部分页有文字层的扫描合同取全，不再识别新页：同样提醒；文字版合同的值不提醒。"""
    unknown = _file("虚构移交单.pdf", "未知", [FILLER], scanned=True)
    contract = _contract(INSTALL, scanned=scanned, layer=(1, 3, 4, 6))
    run = _Run(monkeypatch, _case(contract, more=(unknown,)), _nodes(INSTALL))
    _assert_from(run, INSTALL)
    assert run.ocred == [] and run.extracted == []
    for key in ("payment_clause_text", "contract_sign_date", "elevator_qty_by_contract"):
        assert run.src(key).count("类型不明的材料") == scanned, key


def test_fields_stay_blank_when_derived_again(monkeypatch):
    """律师在审核页改了别的字段、派生字段重算：仍不按未约定写。"""
    run = _Run(monkeypatch, _case(_contract(SALE), _contract(INSTALL, number="XX9000053")))
    apply_derived_fields(run.fields)
    assert run.value("interest_rate_basis") is None and "LPR" not in render_complaint(run.fields)
