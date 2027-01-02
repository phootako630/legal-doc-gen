# 战略 / 框架合同：按需读取排在主合同之后（补充协议不读）、只差签章页时不读战略合同；主合同争议条款只转引战略合同时，
# 去战略合同里找；战略合同不提供本案字段。虚构数据。
import asyncio
from unittest.mock import AsyncMock

import pytest

from app.agent import nodes as nodes_mod
from app.agent.nodes import _clause_ocr_targets
from app.services import file_store
from app.services.complaint_renderer import rendered_paragraph
from app.services.derived_fields import apply_derived_fields
from app.services.doc_search import dispute_source
from app.services.extraction import (
    apply_strategic_guards,
    enrich_provenance,
    is_label_only_location,
    mark_label_only_dispute_location,
    refers_to_strategic,
)

_REFERRAL = "本合同的货款结算和支付、违约责任、争议的解决、解除合同与其他约定按“战略合同”内相关条款执行。"
_STRATEGIC_TEXT = "电梯采购战略合同\n第三条 争议解决：因本合同引起的争议，提交南京仲裁委员会仲裁。"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (_REFERRAL, True),
        ("争议解决方式按双方签订的框架协议执行", True),
        # 「诉讼 / 仲裁」后接「期间」「费」的是套话，不是主合同自己的约定（#547）
        ("争议按战略合同执行。诉讼期间双方应继续履行合同。", True),
        ("争议解决方式按战略合同约定执行，诉讼费用由败诉方承担。", True),
        ("争议按战略合同执行。仲裁期间双方应继续履行合同。", True),
        ("争议提交南京仲裁委员会仲裁；其他事项按战略合同执行", False),  # 本身写了仲裁机构
        ("争议提交虚构仲裁委员会仲裁，仲裁费用由败诉方承担；其他事项按战略合同执行", False),
        ("其他事项按战略合同执行。协商不成的，提起诉讼，诉讼费用由败诉方承担", False),
        ("其他事项按战略合同执行。争议向工程所在地人民法院提起诉讼，诉讼费用由败诉方承担", False),
        ("向工程所在地人民法院提起诉讼", False),
        (None, False),
        # 转引的是「其他事项」、主合同自己约定了起诉：按主合同（#554）
        ("协商不成的，向甲方所在地起诉；其他事项按战略合同执行。", False),
        ("协商不成的，可依法起诉；其他事项按战略合同执行。", False),
        ("可依法向人民法院起诉，其他事项按战略合同执行。", False),
        ("除争议解决外的其他事项按战略合同执行；协商不成的，可依法起诉。", False),
        ("争议解决：其他事项按战略合同执行，\n协商不成的，可依法起诉。", False),
        ("违约责任按战略合同执行，争议向甲方所在地起诉。", False),
        ("本合同未约定的，按双方依法签订的《战略合作协议》执行；协商不成的，可依法起诉。", False),
        # 自己写了、同一句又提到战略合同，交过去的不是明确的其他事项：不判断，留给律师
        ("向工程所在地人民法院起诉其他事项按战略合同执行", True),  # 识别丢了标点
        ("争议向工程所在地人民法院起诉，本合同与战略合同不一致的，以本合同为准。", True),
        ("争议按战略合同约定提交虚构仲裁委员会仲裁。", True),
        # 模型把主合同的转引句和战略合同的争议条款拼成一段
        ("本合同争议的解决，按《电梯战略合作协议》约定执行。10.1 因本协议引起的争议，提交虚构仲裁委员会仲裁。", False),
        ("争议按战略合同执行\n因本合同引起的争议，向甲方所在地人民法院起诉", False),
        ("争议向工程所在地人民法院起诉，本项目按战略合同执行。", True),
        ("争议通过诉讼解决，本项目按战略合同执行。", True),
        ("争议可依法起诉，价格执行战略合同。", False),
        ("本合同依据战略合同签订；争议可依法向人民法院起诉。", False),
        ("因履行战略合同发生的争议，可依法向人民法院起诉。", False),
        # 争议条款取自战略合同时，原文提到战略合同自己，不是转引
        ("关于本战略合同争议的解决：因本合同及各项目具体合同引起的争议，提交虚构仲裁委员会仲裁。", False),
        ("依据战略合同签订的各项目合同发生争议的，提交虚构仲裁委员会仲裁。", False),
        ("因本合同与战略合同引起的争议，向甲方所在地人民法院起诉。", False),
        # 转引的是争议：后面再写起诉、法院也留给律师
        ("争议按战略合同执行，协商不成的，可依法起诉。", True),
        ("争议按战略合同执行，协商不成的，可依法向人民法院起诉。", True),
        ("因本合同引起的争议，按战略合同执行，协商不成的，向甲方所在地人民法院起诉。", True),
        ("争议解决方式：按战略合同执行；协商不成的，可依法起诉。", True),
        ("争议等其他事项按战略合同执行；协商不成的，可依法起诉。", True),
        ("其他事项，包括争议解决，按战略合同执行；协商不成的，可依法起诉。", True),
        ("其他事项按战略合同关于争议解决的条款执行；可依法起诉。", True),
        # 另起一句，但没有自己写明争议在哪里解决
        ("争议按战略合同执行。协商不成的，向甲方所在地人民法院起诉。", True),
        ("争议按战略合同执行，协商不成的，向甲方所在地人民法院起诉。", True),
        ("争议的解决按战略合同执行。本合同履行地为工程所在地。", True),
        ("争议的解决按战略合同执行。甲方住所地：南京市。", True),
        # 不管用什么字引出战略合同
        *[(f"{said}；协商不成的，可依法向人民法院起诉。", True) for said in (
            "争议解决遵循战略合同约定", "争议解决执行战略合同约定", "争议解决方式同战略合同", "争议解决由战略合同约定",
            "与甲方有关的争议遵循战略合同约定", "发生争议时，双方应当严格按战略合同执行",
        )],
        # 主合同没约定，或看不出转引什么、又只写了起诉
        ("其他事项按战略合同执行。", True),
        ("逾期利息自起诉之日起算；其他事项按战略合同执行。", True),
        ("可依法起诉，具体按战略合同执行。", True),
    ],
)
def test_refers_to_strategic(text, expected):
    assert refers_to_strategic(text) is expected


@pytest.mark.parametrize(("text", "expected"), [
    ("协商不成的，向甲方所在地起诉；其他事项按战略合同执行。", "main"),
    ("协商不成的，可依法起诉；其他事项按战略合同执行。", "main"),
    ("可依法向人民法院起诉，其他事项按战略合同执行。", "main"),
    ("协商不成的，可依法向人民法院起诉；其他未尽事宜，双方协商解决或按战略合同执行。", "main"),
    ("本合同未尽事宜，按战略合同执行；协商不成的，可依法起诉。", "main"),
    # 说的不是战略合同，或只是战略合同自己
    ("履行本合同发生争议的，双方应本着战略合作的原则友好协商解决，协商不成的，向甲方所在地人民法院起诉。", "main"),
    ("双方为战略合作伙伴，发生争议应友好协商，协商不成的，向甲方所在地人民法院起诉。", "main"),
    ("因战略合同及本合同产生的争议，双方协商解决；因本合同引起的争议，向甲方所在地人民法院起诉。", "main"),
    ("因战略合同执行产生的争议，可依法向人民法院起诉。", "main"),
    ("争议解决方式详见战略合同。", "strategic"),
    # 自己写了起诉、法院或仲裁，又提到战略合同：不猜哪份优先
    ("争议按战略合同执行，协商不成的，可依法起诉。", "unclear"),
    ("管辖法院按战略合同约定。", "unclear"),
    ("双方发生争议时，应按照本合同及战略合同的约定友好协商解决；协商不成的，向甲方所在地人民法院提起诉讼。", "unclear"),
    ("质量争议按战略合同约定的检测机构鉴定；其他争议向甲方所在地人民法院起诉。", "unclear"),
    ("争议解决不适用战略合同的约定，双方协商不成的，向甲方所在地人民法院起诉。", "unclear"),
    ("发生争议的，由双方按战略合同约定的联络人先行沟通，沟通不成的，向甲方所在地人民法院起诉。", "unclear"),
    ("争议按双方依据战略合同签订的补充协议执行；协商不成的，可依法起诉。", "unclear"),
    ("诉讼管辖及其他事项按战略合同执行，协商不成的，可依法起诉。", "unclear"),
    ("除付款外的其他事项按战略合同执行；可依法起诉。", "unclear"),
    ("争议按战略合同执行。质量争议提交虚构仲裁委员会仲裁。", "unclear"),
    # 写明不按战略合同的，自己没写怎么解决也不换成它的
    ("争议解决不适用战略合同的约定，双方协商解决。", "unclear"),
    ("可依法向人民法院起诉，争议按战略合同执行。", "unclear"),
    ("仲裁按战略合同执行；协商不成的，向甲方所在地人民法院起诉。", "unclear"),
    ("协商不成的，可依法向人民法院起诉。争议解决期间，双方应继续按战略合同执行。", "unclear"),
    ("协商不成的，可依法向人民法院起诉。战略合同优先。", "unclear"),
])
def test_dispute_source(text, expected):
    assert dispute_source(text) == expected


@pytest.mark.parametrize(("text", "kind", "court", "addressee"), [
    ("协商不成的，向甲方所在地起诉；其他事项按战略合同执行。", "民事起诉状", "南京市鼓楼区", "南京市鼓楼区人民法院"),
    ("协商不成的，可依法起诉；其他事项按战略合同执行。", "民事起诉状", "南京市鼓楼区", "南京市鼓楼区人民法院"),
    ("可依法向人民法院起诉，其他事项按战略合同执行。", "民事起诉状", "南京市鼓楼区", "南京市鼓楼区人民法院"),
    ("争议按战略合同执行，协商不成的，可依法起诉。", None, None, None),
    ("争议按战略合同执行。协商不成的，向甲方所在地人民法院起诉。", None, None, None),
    ("争议解决遵循战略合同约定；协商不成的，可依法向人民法院起诉。", None, None, None),
    ("发生争议时，双方应当严格按战略合同执行；协商不成的，可依法向人民法院起诉。", None, None, None),
])
@pytest.mark.parametrize("uploaded", [True, False], ids=["已上传战略合同", "没上传"])
def test_document_follows_the_main_contract_unless_disputes_are_referred(text, kind, court, addressee, uploaded):
    fields = {
        "dispute_clause_location": {"value": "第十条", "src": "《主合同.pdf》"},
        "dispute_clause_text": {"value": text, "src": "《主合同.pdf》第十条"},
        "defendant_address": {"value": "南京市鼓楼区虚构路1号", "src": "《虚构企查查.pdf》"},
    }
    if uploaded and kind:
        # 模型把战略合同的仲裁机构也抽了出来：不能据此写成仲裁申请书
        fields["arbitration_institution"] = {"value": "南京仲裁委员会", "src": "《集团战略合同.pdf》第三条"}
    apply_strategic_guards(fields, _FILES if uploaded else _FILES[:1])
    assert fields["dispute_clause_text"]["value"] == text  # 主合同自己写了起诉，上没上传战略合同都留着原文
    apply_derived_fields(fields)
    assert fields["document_kind"]["value"] == kind
    assert fields["court_district"]["value"] == court
    assert fields["addressee"]["value"] == addressee


def test_institution_of_a_strategic_clause_is_kept():
    # 争议条款原文就取自战略合同、机构写在它的附录里：不当成主合同自己约定了起诉
    fields = {
        "dispute_clause_text": {"value": "争议提交附录一所列机构解决", "src": "《集团战略合同.pdf》"},
        "arbitration_institution": {"value": "虚构仲裁委员会", "src": "《集团战略合同.pdf》附录一"},
    }
    apply_strategic_guards(fields, _FILES)
    assert fields["arbitration_institution"]["value"] == "虚构仲裁委员会"


def test_strategic_contract_read_after_main_contract():
    files = [
        {"filename": "战略.pdf", "identified_type": "战略合同", "is_scanned": True, "file_id": "a"},
        {"filename": "主合同.pdf", "identified_type": "合同", "is_scanned": True, "file_id": "b"},
        {"filename": "审批表.pdf", "identified_type": "审批表", "is_scanned": True, "file_id": "c"},
        {"filename": "文字合同.pdf", "identified_type": "合同", "is_scanned": False, "file_id": None},
        # 补充协议不当合同去按需读取（确认单（五）第 8 题）
        {"filename": "设备补协.pdf", "identified_type": "补充协议", "is_scanned": True, "file_id": "d"},
    ]
    assert [f["filename"] for f in _clause_ocr_targets(files)] == ["主合同.pdf", "战略.pdf"]


def test_strategic_contract_not_read_for_signature_page_only(monkeypatch):
    # 条款都齐、只差签章页（签约日期还是审批表的）：战略合同的签章页不是本案的，不去读它
    ocr = AsyncMock(return_value="甲方（盖章）：虚构集团有限公司\n签订日期：2020年1月1日")
    chat = AsyncMock(return_value={"contract_sign_date": {"value": "2020年1月1日", "src": "《虚构战略合同.pdf》"}})
    monkeypatch.setattr(nodes_mod, "ocr_page", ocr)
    monkeypatch.setattr(nodes_mod, "chat", chat)
    strategic = {"filename": "虚构战略合同.pdf", "identified_type": "战略合同", "is_scanned": True, "text": "",
                 "pages": [], "page_count": 2, "file_id": file_store.put(b"%PDF-strategic")}
    fields = {
        "contract_sign_date": {"value": "2024年3月1日", "src": "《审批表.pdf》签约时间"},
        "payment_clause_text": {"value": "验收后支付95%", "src": "《虚构主合同.pdf》"},
        "breach_interest_rate_text": {"value": "每日万分之五", "src": "《虚构主合同.pdf》"},
        "dispute_clause_text": {"value": "向工程所在地人民法院起诉", "src": "《虚构主合同.pdf》"},
    }
    out = asyncio.run(nodes_mod.ocr_augment_node({"extracted_fields": fields, "files": [strategic]}))
    assert out == {}
    ocr.assert_not_awaited()
    chat.assert_not_awaited()


_FILES = [
    {"filename": "主合同.pdf", "identified_type": "合同"},
    {"filename": "集团战略合同.pdf", "identified_type": "战略合同"},
]


def test_guard_clears_case_fields_taken_from_strategic_contract():
    fields = {
        "contract_party_a": {"value": "虚构集团有限公司", "src": "《集团战略合同.pdf》盖章页"},
        "contract_sign_date": {"value": "2020年1月1日", "src": "《集团战略合同.pdf》"},
        "contract_title": {"value": "某项目电梯买卖合同", "src": "《主合同.pdf》"},
        "dispute_clause_location": {"value": "第三条", "src": "《集团战略合同.pdf》"},
        "dispute_clause_text": {"value": "提交南京仲裁委员会仲裁", "src": "《集团战略合同.pdf》第三条"},
    }
    apply_strategic_guards(fields, _FILES)
    assert fields["contract_party_a"]["value"] is None
    # 签约日期按锚定结果把关（#60）：还没锚定时不按模型写的 src 清空，锚定后再判断
    assert fields["contract_sign_date"]["value"] == "2020年1月1日"
    fields["contract_sign_date"]["source_file"] = "集团战略合同.pdf"
    apply_strategic_guards(fields, _FILES)
    assert fields["contract_sign_date"]["value"] is None
    assert fields["contract_title"]["value"] == "某项目电梯买卖合同"
    # 争议条款可以取自战略合同，但位置要写明是战略合同的条款
    assert fields["dispute_clause_location"]["value"] == "战略合同第三条"
    assert fields["dispute_clause_text"]["value"] == "提交南京仲裁委员会仲裁"


@pytest.mark.parametrize("text", [_REFERRAL, _REFERRAL + "诉讼期间双方应继续履行合同。"])
def test_guard_turns_referral_into_missing_and_keeps_main_location(text):
    fields = {
        "dispute_clause_location": {"value": "第十条", "src": "《主合同.pdf》"},
        "dispute_clause_text": {"value": text, "src": "《主合同.pdf》第十条"},
    }
    apply_strategic_guards(fields, _FILES)
    assert fields["dispute_clause_text"]["value"] is None
    assert "按战略 / 框架合同执行" in fields["dispute_clause_text"]["src"]
    assert fields["dispute_clause_location"]["value"] == "第十条"


def test_guard_noop_without_strategic_file():
    fields = {"dispute_clause_text": {"value": _REFERRAL, "src": "《主合同.pdf》"}}
    apply_strategic_guards(fields, [{"filename": "主合同.pdf", "identified_type": "合同"}])
    assert fields["dispute_clause_text"]["value"] == _REFERRAL  # 没传战略合同：保留原文给律师看


def _case_fields():
    return {
        "contract_sign_date": {"value": "2024年2月26日", "src": "《主合同.pdf》盖章页"},
        "contract_party_a": {"value": "虚构置业有限公司", "src": "《主合同.pdf》盖章页"},
        "contract_party_b": {"value": "某电梯公司江苏分公司", "src": "《主合同.pdf》盖章页"},
        "payment_clause_text": {"value": "验收后付清", "src": "《主合同.pdf》第七条"},
        "breach_interest_rate_text": {"value": "每日万分之五", "src": "《主合同.pdf》第九条"},
        "dispute_clause_location": {"value": "第十条", "src": "《主合同.pdf》"},
        "dispute_clause_text": {"value": None, "src": "主合同约定争议解决按战略 / 框架合同执行"},
    }


_STRATEGIC_RESULT = {
    "contract_party_a": {"value": "虚构集团有限公司", "src": "《集团战略合同.pdf》"},
    "dispute_clause_location": {"value": "第三条", "src": "《集团战略合同.pdf》"},
    "dispute_clause_text": {"value": "提交南京仲裁委员会仲裁", "src": "《集团战略合同.pdf》第三条"},
    "arbitration_institution": {"value": "南京仲裁委员会", "src": "《集团战略合同.pdf》第三条"},
}


def test_text_strategic_contract_supplies_dispute_clause(monkeypatch):
    chat = AsyncMock(return_value=_STRATEGIC_RESULT)
    monkeypatch.setattr(nodes_mod, "chat", chat)
    strategic = {
        "filename": "集团战略合同.pdf",
        "identified_type": "战略合同",
        "is_scanned": False,
        "text": _STRATEGIC_TEXT,
        "pages": [{"page": 1, "text": _STRATEGIC_TEXT}],
        "file_id": None,
    }
    state = {"extracted_fields": _case_fields(), "files": [strategic]}
    f = asyncio.run(nodes_mod.ocr_augment_node(state))["extracted_fields"]

    assert chat.await_count == 1  # 文字版：不 OCR，只定向抽取一次
    assert f["dispute_clause_text"]["value"] == "提交南京仲裁委员会仲裁"
    assert f["dispute_clause_location"]["value"] == "第十条及战略合同第三条"
    assert "OCR" not in f["dispute_clause_text"]["src"]
    assert f["arbitration_institution"]["value"] == "南京仲裁委员会"
    assert f["contract_party_a"]["value"] == "虚构置业有限公司"  # 本案当事人不变


def test_scanned_main_referral_then_scanned_strategic(monkeypatch):
    main_result = {
        "dispute_clause_location": {"value": "第十条", "src": "《主合同.pdf》"},
        "dispute_clause_text": {"value": _REFERRAL, "src": "《主合同.pdf》第十条"},
    }
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(side_effect=[main_result, _STRATEGIC_RESULT]))

    async def fake_ocr(_pdf, n):
        return "第十条 争议的解决 " + _REFERRAL if n == 1 else "第八条 其他约定"

    monkeypatch.setattr(nodes_mod, "ocr_page", AsyncMock(side_effect=fake_ocr))

    def scanned(name, dtype):
        return {
            "filename": name,
            "identified_type": dtype,
            "is_scanned": True,
            "text": "",
            "pages": [],
            "page_count": 2,
            "file_id": file_store.put(b"%PDF-fake"),
        }

    fields = _case_fields()
    fields.pop("dispute_clause_location")
    fields["dispute_clause_text"] = {"value": None, "src": ""}
    state = {"extracted_fields": fields, "files": [scanned("集团战略合同.pdf", "战略合同"), scanned("主合同.pdf", "合同")]}
    f = asyncio.run(nodes_mod.ocr_augment_node(state))["extracted_fields"]

    assert f["dispute_clause_text"]["value"] == "提交南京仲裁委员会仲裁"
    assert f["dispute_clause_location"]["value"] == "第十条及战略合同第三条"
    assert "OCR" in f["dispute_clause_text"]["src"] and "OCR" in f["dispute_clause_location"]["src"]


def test_guard_rechecks_after_provenance_finds_strategic_source(monkeypatch):
    # 模型把战略合同里的日期标成主合同来源；锚定改成实际命中的战略合同后，仍须清空（#56 评审）
    main_text = "电梯买卖合同\n甲方：虚构置业有限公司\n第十条 争议解决按战略合同执行。"
    strategic_text = "电梯采购战略合同\n签订日期：2020年1月1日\n第三条 争议提交南京仲裁委员会仲裁。"
    files = [
        {"filename": "主合同.pdf", "identified_type": "合同", "is_scanned": False, "text": main_text,
         "pages": [{"page": 1, "text": main_text}], "file_id": None},
        {"filename": "战略合同.pdf", "identified_type": "战略合同", "is_scanned": False, "text": strategic_text,
         "pages": [{"page": 1, "text": strategic_text}], "file_id": None},
    ]
    llm_fields = {"contract_sign_date": {"value": "2020年1月1日", "src": "《主合同.pdf》"}}
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value=llm_fields))
    out = asyncio.run(nodes_mod.extract_node({"files": files, "checklist": {}}))
    assert out["extracted_fields"]["contract_sign_date"]["value"] is None


def test_unknown_main_location_cites_strategic_only(monkeypatch):
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value=_STRATEGIC_RESULT))
    strategic = {
        "filename": "集团战略合同.pdf",
        "identified_type": "战略合同",
        "is_scanned": False,
        "text": _STRATEGIC_TEXT,
        "pages": [{"page": 1, "text": _STRATEGIC_TEXT}],
        "file_id": None,
    }
    fields = _case_fields()
    fields.pop("dispute_clause_location")  # 主合同的转引条款号没读到
    f = asyncio.run(nodes_mod.ocr_augment_node({"extracted_fields": fields, "files": [strategic]}))["extracted_fields"]
    assert f["dispute_clause_location"]["value"] == "战略合同第三条"


def test_guard_catches_strategic_source_when_llm_omits_filename(monkeypatch):
    # 模型的 src 没写文件名（「合同签订页」）：锚定补上实际命中的战略合同，把关据此清空（#56 复审）
    main_text = "电梯买卖合同\n甲方：虚构置业有限公司"
    strategic_text = "电梯采购战略合同\n签订日期：2020年1月1日"
    files = [
        {"filename": "主合同.pdf", "identified_type": "合同", "is_scanned": False, "text": main_text,
         "pages": [{"page": 1, "text": main_text}], "file_id": None},
        {"filename": "战略合同.pdf", "identified_type": "战略合同", "is_scanned": False, "text": strategic_text,
         "pages": [{"page": 1, "text": strategic_text}], "file_id": None},
    ]
    llm_fields = {
        "contract_sign_date": {"value": "2020年1月1日", "src": "合同签订页"},
        "contract_party_a": {"value": "虚构置业有限公司", "src": "合同首页"},
    }
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value=llm_fields))
    f = asyncio.run(nodes_mod.extract_node({"files": files, "checklist": {}}))["extracted_fields"]
    assert f["contract_sign_date"]["value"] is None
    assert f["contract_party_a"]["value"] == "虚构置业有限公司"
    assert f["contract_party_a"]["src"] == "《主合同.pdf》合同首页"


# 主合同转引条款号、战略合同条款号都没读到：位置只剩「战略合同」。这几个字在战略合同标题或主合同转引句里能命中，
# 回原文锚定不会标「原文未找到」，须另写明待核实；起诉状照写「依据案涉合同战略合同约定」，只加待核实标记（#189）
_NO_NUMBER_RESULT = {
    "dispute_clause_text": {"value": "向甲方所在地人民法院提起诉讼", "src": "《集团战略合同.pdf》"},
}


def _text_file(name: str, dtype: str, text: str) -> dict:
    return {"filename": name, "identified_type": dtype, "is_scanned": False, "text": text,
            "pages": [{"page": 1, "text": text}], "file_id": None}


_BOTH_UNREAD = "主合同转引条款号与战略合同条款号都未读到"
_STRATEGIC_UNREAD = "（战略合同条款号未读到"


def _assert_label_only_pending(f: dict, phrase: str = _BOTH_UNREAD, value: str = "战略合同") -> None:
    loc = f["dispute_clause_location"]
    assert loc["value"] == value
    assert phrase in loc["src"] and "待核实" in loc["src"]
    assert loc["src"].count("待核实") == 1  # 不重复写两段待核实（#201 评审第 4 项）
    assert f"依据案涉合同⚠️ 待核实：{value}约定" in rendered_paragraph(f, "dispute_clause_location")


@pytest.mark.parametrize(
    "strategic_text",
    [
        # 战略合同标题含「战略合同」：锚定命中战略合同本身
        "电梯采购战略合同\n争议解决：因本合同引起的争议，向甲方所在地人民法院提起诉讼。",
        # 战略合同正文没有这几个字、主合同转引句里有：锚定把出处改写成主合同
        "电梯采购框架协议\n争议解决：因本合同引起的争议，向甲方所在地人民法院提起诉讼。",
    ],
    ids=["label_in_strategic_title", "label_only_in_main_referral"],
)
def test_on_demand_location_without_any_clause_number_is_pending(monkeypatch, strategic_text):
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value=_NO_NUMBER_RESULT))
    main = _text_file("主合同.pdf", "合同", "电梯安装合同\n" + _REFERRAL)
    strategic = _text_file("集团战略合同.pdf", "战略合同", strategic_text)
    fields = _case_fields()
    fields.pop("dispute_clause_location")  # 主合同的转引条款号没读到
    state = {"extracted_fields": fields, "files": [main, strategic]}
    _assert_label_only_pending(asyncio.run(nodes_mod.ocr_augment_node(state))["extracted_fields"])


def test_initial_extraction_location_only_label_is_pending(monkeypatch):
    # 初次抽取：模型给的位置就只有「战略合同」，把关不会再加前缀，也须标待核实
    strategic_text = "电梯采购战略合同\n争议解决：因本合同引起的争议，向甲方所在地人民法院提起诉讼。"
    files = [
        _text_file("主合同.pdf", "合同", "电梯安装合同\n甲方：虚构置业有限公司"),
        _text_file("集团战略合同.pdf", "战略合同", strategic_text),
    ]
    llm_fields = {
        "dispute_clause_location": {"value": "战略合同", "src": "《集团战略合同.pdf》"},
        "dispute_clause_text": {"value": "向甲方所在地人民法院提起诉讼", "src": "《集团战略合同.pdf》"},
    }
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value=llm_fields))
    f = asyncio.run(nodes_mod.extract_node({"files": files, "checklist": {}}))["extracted_fields"]
    # 主合同没有转引句：只说战略合同条款号没读到，不让律师去找不存在的转引条款（#201 评审第 3 项）
    _assert_label_only_pending(f, _STRATEGIC_UNREAD)
    assert "转引" not in f["dispute_clause_location"]["src"]


# 位置里有「战略合同」、整个取值没有任何条款号的写法都算「只剩战略合同」（#201 评审第 1 项）
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("战略合同", True),
        ("战略合同约定", True),
        ("《战略合同》", True),
        ("战略合同相关条款", True),
        (" 战略合同的约定 ", True),
        ("战略合同第三条", False),
        ("战略合同第10条", False),
        ("战略合同１２.１", False),
        ("战略合同十二、争议解决", False),
        ("战略合同（三）", False),
        ("战略合同第二章", False),
        ("第2条及战略合同", False),  # 主合同有条款号：按 complaint-rules 不专门标
        ("第二条及战略合同", False),
        ("第十条", False),
        ("框架协议约定", False),
        (None, False),
    ],
)
def test_is_label_only_location(value, expected):
    assert is_label_only_location(value) is expected


@pytest.mark.parametrize("value", ["战略合同约定", "《战略合同》", "战略合同相关条款"])
def test_label_only_variants_are_pending(value):
    fields = {
        "dispute_clause_location": {"value": value, "src": "《集团战略合同.pdf》"},
        "dispute_clause_text": {"value": "向甲方所在地人民法院提起诉讼", "src": "《集团战略合同.pdf》"},
    }
    apply_strategic_guards(fields, _FILES)
    _assert_label_only_pending(fields, _STRATEGIC_UNREAD, value)


def test_guard_generated_related_clauses_is_pending():
    # 模型写「相关条款」：把关自己加前缀成「战略合同相关条款」，同样没有条款号
    fields = {
        "dispute_clause_location": {"value": "相关条款", "src": "《集团战略合同.pdf》"},
        "dispute_clause_text": {"value": "向甲方所在地人民法院提起诉讼", "src": "《集团战略合同.pdf》"},
    }
    apply_strategic_guards(fields, _FILES)
    _assert_label_only_pending(fields, _STRATEGIC_UNREAD, "战略合同相关条款")


def test_main_number_and_label_not_specially_marked():
    fields = {"dispute_clause_location": {"value": "第2条及战略合同", "src": "《主合同.pdf》第1页"}}
    mark_label_only_dispute_location(fields, _FILES)
    assert fields["dispute_clause_location"]["src"] == "《主合同.pdf》第1页"


def test_initial_extraction_label_with_suffix_is_pending(monkeypatch):
    # 评审场景：模型从战略合同取出「战略合同约定」，主合同转引句「争议的解决按战略合同约定执行」。
    # 回原文能命中、不加「原文未找到」，值又不恰好是「战略合同」，以前不标
    files = [
        _text_file("主合同.pdf", "合同", "电梯安装合同\n争议的解决按战略合同约定执行。"),
        _text_file("集团战略合同.pdf", "战略合同", "电梯采购战略合同\n争议解决：向甲方所在地人民法院提起诉讼。"),
    ]
    llm_fields = {
        "dispute_clause_location": {"value": "战略合同约定", "src": "《集团战略合同.pdf》"},
        "dispute_clause_text": {"value": "向甲方所在地人民法院提起诉讼", "src": "《集团战略合同.pdf》"},
    }
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value=llm_fields))
    f = asyncio.run(nodes_mod.extract_node({"files": files, "checklist": {}}))["extracted_fields"]
    # 主合同有转引句、条款号没读到：保留「两个条款号都没读到」的说法（#201 评审第 3 项）
    _assert_label_only_pending(f, _BOTH_UNREAD, "战略合同约定")


def test_on_demand_keeps_main_location_notes(monkeypatch):
    # 主合同扫描件列表编号丢失，转引条款号推算为「第2条」、出处带「推算，待核实」；补读战略合同读到第三条后
    # 位置变成「第2条及战略合同第三条」，原出处里的推算说明不能丢（#201 评审第 2 项）
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value=_STRATEGIC_RESULT))
    strategic = _text_file("集团战略合同.pdf", "战略合同", _STRATEGIC_TEXT)
    fields = _case_fields()
    main_src = "《主合同.pdf》第1页（OCR识别，请核实）（条款号按扫描页列表顺序推算，待核实）"
    fields["dispute_clause_location"] = {"value": "第2条", "src": main_src}
    f = asyncio.run(nodes_mod.ocr_augment_node({"extracted_fields": fields, "files": [strategic]}))["extracted_fields"]
    loc = f["dispute_clause_location"]
    assert loc["value"] == "第2条及战略合同第三条"
    assert "条款号按扫描页列表顺序推算，待核实" in loc["src"]
    assert "《集团战略合同.pdf》" in loc["src"]


def test_unanchored_label_only_has_single_pending_note(monkeypatch):
    # 扫描的战略合同标题是「框架协议」、文字里没有「战略合同」四个字：位置回原文未命中。
    # 「原文未找到」与「条款号未读到」合成一句，不连写两段待核实（#201 评审第 4 项）
    files = [
        _text_file("主合同.pdf", "合同", "电梯安装合同\n争议解决按框架协议执行。"),
        _text_file("集团战略合同.pdf", "战略合同", "电梯采购框架协议\n争议解决：向甲方所在地人民法院提起诉讼。"),
    ]
    llm_fields = {
        "dispute_clause_location": {"value": "战略合同", "src": "《集团战略合同.pdf》"},
        "dispute_clause_text": {"value": "向甲方所在地人民法院提起诉讼", "src": "《集团战略合同.pdf》"},
    }
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value=llm_fields))
    f = asyncio.run(nodes_mod.extract_node({"files": files, "checklist": {}}))["extracted_fields"]
    _assert_label_only_pending(f, _BOTH_UNREAD)
    assert "原文未找到" in f["dispute_clause_location"]["src"]
    # 再锚定一次（按需读取后会重锚）：锚定步骤自己也不再连写一段待核实
    enrich_provenance(f, files)
    assert f["dispute_clause_location"]["src"].count("待核实") == 1
    assert "原文未找到" in f["dispute_clause_location"]["src"]
    apply_strategic_guards(f, files)
    _assert_label_only_pending(f, _BOTH_UNREAD)
    assert "原文未找到" in f["dispute_clause_location"]["src"]


def test_label_note_drops_unanchored_once_found():
    # 先前未命中、合成了一句；之后原文里找到了这几个字：去掉「原文未找到」，条款号说明仍在
    files = [_text_file("集团战略合同.pdf", "战略合同", "电梯采购战略合同\n争议解决：向甲方所在地人民法院提起诉讼。")]
    fields = {"dispute_clause_location": {"value": "战略合同", "src": "《集团战略合同.pdf》（原文未找到，待核实）"}}
    mark_label_only_dispute_location(fields, files)
    assert fields["dispute_clause_location"]["src"].count("待核实") == 1
    assert "原文未找到" in fields["dispute_clause_location"]["src"]
    enrich_provenance(fields, files)
    mark_label_only_dispute_location(fields, files)
    src = fields["dispute_clause_location"]["src"]
    assert "原文未找到" not in src and "战略合同条款号未读到" in src and src.count("待核实") == 1


def test_on_demand_location_already_labelled_not_prefixed_twice(monkeypatch):
    # 战略合同小标题「关于本战略合同争议的解决」不编号：读到的位置本身含「战略合同」，不再加前缀；
    # 回原文能命中，靠「只剩战略合同字样」把关标待核实（#201 评审第 5 项虚构案卷的情形）
    heading = "关于本战略合同争议的解决"
    strategic_text = f"电梯采购战略合同\n{heading}：因本合同引起的争议，提交常州虚构仲裁委员会仲裁。"
    result = {
        "dispute_clause_location": {"value": heading, "src": "《集团战略合同.pdf》"},
        "dispute_clause_text": {"value": "提交常州虚构仲裁委员会仲裁", "src": "《集团战略合同.pdf》"},
    }
    monkeypatch.setattr(nodes_mod, "chat", AsyncMock(return_value=result))
    main = _text_file("主合同.pdf", "合同", "电梯安装合同\n" + _REFERRAL)
    strategic = _text_file("集团战略合同.pdf", "战略合同", strategic_text)
    fields = _case_fields()
    fields.pop("dispute_clause_location")
    state = {"extracted_fields": fields, "files": [main, strategic]}
    f = asyncio.run(nodes_mod.ocr_augment_node(state))["extracted_fields"]
    _assert_label_only_pending(f, _BOTH_UNREAD, heading)
    assert "原文未找到" not in f["dispute_clause_location"]["src"]
