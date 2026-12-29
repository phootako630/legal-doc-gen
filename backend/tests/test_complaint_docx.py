# 起诉状排版单测：全文 → 带类型的段落 → 原生 docx（版式见 #379，依据律师写好的诉状）
import io
import re
import zipfile
from datetime import UTC, datetime

import docx
import pytest
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml.ns import qn

from app.services import complaint_renderer
from app.services.complaint_docx import build_complaint_docx
from app.services.complaint_layout import split_paragraphs
from app.services.complaint_renderer import fill_status, render_complaint
from app.services.derived_fields import CONTRACT_UNCLEAR_HINT, OCR_BUDGET_HINT

_NOW = datetime(2026, 12, 23, 8, 0, tzinfo=UTC)


def _fields(**overrides) -> dict:
    def f(value, src="律师填写"):
        return {"value": value, "src": src}

    base = {
        "plaintiff_name_final": f("虚构电梯（中国）有限公司江苏分公司"),
        "plaintiff_credit_code": f("91320100000000000X"),
        "plaintiff_person_in_charge": f("张三，总经理"),
        "plaintiff_address": f("江苏省南京市鼓楼区虚构路1号101室"),
        "plaintiff_phone": f("025-00000000"),
        "defendant_name": f("南京虚构置业有限公司"),
        "defendant_credit_code": f("91320114MA0000000H"),
        "defendant_legal_rep": f("王五"),
        "defendant_address": f("南京市雨花台区虚构大街1号"),
        "contacts": [{"name": f("李四"), "phone": f("13800000000")}],
        "contract_sign_date": f("2024-02-26"),
        "contract_title": f("虚构花园二期电梯安装工程合同"),
        "contract_no": f("XG0000001"),
        "elevator_qty": f(14),
        "elevator_qty_by_contract": f(14, "《合同》协议书"),
        "elevator_qty_by_acceptance": f(14, "《验收报告》按设备代码计数"),
        "total_amount": f(894934),
        "paid_amount": f(638667.2),
        "unpaid_amount": f(256266.8),
        "retention_unpaid_amount": f("0.00元"),
        "acceptance_latest_date": f("2024年10月25日"),
        "payment_clause_location": f("第二十八章"),
        "payment_clause_text": f("电梯验收合格、移交并办理结算手续后支付至合同总价的100%"),
        "dispute_clause_location": f("第二十章第1.1条"),
        "dispute_clause_text": f("协商不成的，双方向工程所在地的当地法院提起诉讼。"),
        "project_site": f("江苏省南京市雨花台区虚构花园二期项目"),
    }
    return base | overrides


def _arbitration_fields() -> dict:
    return _fields(dispute_clause_text={"value": "提交南京仲裁委员会仲裁", "src": "《合同》"})


def _build(fields: dict):
    data = build_complaint_docx(split_paragraphs(render_complaint(fields, mark_fills=True)), _NOW)
    return docx.Document(io.BytesIO(data)), data


def _para(document, start: str):
    return next(p for p in document.paragraphs if p.text.startswith(start))


def _ind(p) -> dict:
    node = p._p.pPr.find(qn("w:ind"))
    return {} if node is None else {k.split("}")[1]: v for k, v in node.attrib.items()}


def _bold(p) -> bool:
    return bool(p.runs) and all(r.bold for r in p.runs)


def _highlighted(p) -> str:
    return "".join(r.text for r in p.runs if r.font.highlight_color == WD_COLOR_INDEX.YELLOW)


def _underlined(p) -> str:
    return "".join(r.text for r in p.runs if r.underline)


# ── 分段 ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("fields", "names"),
    [(_fields(), ("原告", "被告", "诉讼请求")), (_arbitration_fields(), ("申请人", "被申请人", "仲裁请求"))],
)
def test_split_paragraphs_kinds_and_blank_lines(fields, names):
    paras = split_paragraphs(render_complaint(fields, mark_fills=True))
    assert [p.kind for p in paras] == [
        "title", "blank",
        "party", *["party_detail"] * 4, "blank",
        "party", *["party_detail"] * 4, "blank",
        "heading", *["claim"] * 3, "blank",
        "heading", *["body"] * 6,
        "salutation", "addressee", "blank", "signature", "date",
    ]  # fmt: skip
    plain = [re.sub("[⟦⟧]", "", p.text) for p in paras]
    assert plain[2].startswith(f"{names[0]}：") and plain[8].startswith(f"{names[1]}：")
    assert plain[14] == f"{names[2]}："


def test_split_paragraphs_keeps_every_line_of_text():
    text = render_complaint(_fields(), mark_fills=True)
    expected = [ln.strip() for ln in text.split("\n") if ln.strip()]
    assert [p.text for p in split_paragraphs(text) if p.kind != "blank"] == expected


def test_split_paragraphs_line_break_in_fill_keeps_one_paragraph():
    # 填写值里带换行（律师在审核页粘贴、识别结果断行）：仍是一段，整个值都在标记里
    text = render_complaint(_fields(defendant_address={"value": "虚构大街\n1号", "src": "律师填写"}), mark_fills=True)
    details = [p.text for p in split_paragraphs(text) if p.kind == "party_detail"]
    assert "住址：⟦虚构大街1号⟧" in details and len(details) == 8


def test_split_paragraphs_value_that_looks_like_heading_is_not_heading():
    # 填写值里带着「诉讼请求：」「此致」这些行（粘贴时多选了几行）也只是当事人明细，不会打乱分段
    text = render_complaint(_fields(defendant_address={"value": "甲\n诉讼请求：\n此致", "src": "律师填写"}), mark_fills=True)
    expected = split_paragraphs(render_complaint(_fields(), mark_fills=True))
    assert [p.kind for p in split_paragraphs(text)] == [p.kind for p in expected]


# ── 版式 ──────────────────────────────────────────────────────────────────


def test_docx_page_and_footer():
    document, _ = _build(_fields())
    s = document.sections[0]
    assert [round(x.cm, 2) for x in (s.page_width, s.page_height)] == [21.0, 29.7]
    assert [round(x.cm, 2) for x in (s.top_margin, s.bottom_margin, s.left_margin, s.right_margin)] == [
        2.5, 2.2, 2.54, 1.95,
    ]  # fmt: skip
    assert s.header.is_linked_to_previous  # 没有页眉
    footer = s.footer.paragraphs[0]
    assert re.fullmatch(r"第 \d+ 页 共 \d+ 页", footer.text)
    assert [n.text.strip() for n in footer._p.iter(qn("w:instrText"))] == ["PAGE", "NUMPAGES"]
    assert footer.alignment == 1


def test_docx_paragraph_layout():
    document, _ = _build(_fields())
    title = document.paragraphs[0]
    assert title.text == "民 事 起 诉 状" and title.alignment == 1
    assert title.runs[0].font.size.pt == 24 and not title.runs[0].bold

    for start in ("原告：", "被告："):
        assert _bold(_para(document, start)) and _ind(_para(document, start)) == {}
    detail = _para(document, "法定代表人：")
    assert not _bold(detail)
    assert _ind(detail) == {"firstLineChars": "300", "firstLine": "840"}
    for start in ("诉讼请求：", "事实和理由："):
        assert _bold(_para(document, start)) and _ind(_para(document, start)) == {}
    for start in ("1、判令", "上述合同签订后", "此致"):
        assert _ind(_para(document, start)) == {"firstLineChars": "200", "firstLine": "560"}
    assert _para(document, "上述合同签订后").alignment == 3
    signature, date = document.paragraphs[-2:]
    assert signature.text == "虚构电梯（中国）有限公司江苏分公司" and signature.alignment == 2
    assert date.text == "年    月    日" and date.alignment == 2
    for p in document.paragraphs:
        assert p.paragraph_format.line_spacing.pt == 26


def test_docx_fonts_on_every_run():
    document, _ = _build(_fields())
    for p in document.paragraphs:
        for r in p.runs:
            fonts = r._r.rPr.find(qn("w:rFonts"))
            assert fonts.get(qn("w:eastAsia")) == "仿宋"
            assert fonts.get(qn("w:ascii")) == fonts.get(qn("w:hAnsi")) == "Times New Roman"
            # 中文引号等按中文字体显示，不落到 Times New Roman 的半角引号
            assert fonts.get(qn("w:hint")) == "eastAsia"


def test_docx_highlights_fills_without_review_markers():
    fields = _fields(
        defendant_legal_rep={"value": None, "src": ""},
        defendant_name={"value": "南京虚构置业有限公司", "src": "《合同》（扫描件）OCR"},
        paid_amount={"value": 600000, "src": "《审批表》"},  # 已付 + 欠款 ≠ 总价 → 金额冲突
    )
    raw = render_complaint(fields, mark_fills=True)
    assert "⚠️ 待核实" in raw and "【高亮冲突" in raw
    document, _ = _build(fields)
    text = "\n".join(p.text for p in document.paragraphs)
    for marker in ("⟦", "⟧", "待核实", "高亮", "⚠"):
        assert marker not in text
    assert _highlighted(_para(document, "法定代表人：")) == "【待补充】"
    assert _highlighted(_para(document, "被告：")) == "南京虚构置业有限公司"
    assert _highlighted(_para(document, "原告认为")) == ""
    assert _highlighted(_para(document, "1、判令")) == "256266.8"


def test_docx_qty_drops_trailing_tai():
    document, _ = _build(_fields(elevator_qty={"value": "13台", "src": "律师确认"}))
    paragraph = _para(document, "案涉合同项下")
    assert paragraph.text.startswith("案涉合同项下13台电梯均于") and _highlighted(paragraph).startswith("13")


@pytest.mark.parametrize(
    ("key", "value", "text"),
    [
        # 值带换行、又判冲突（代码位数不对）
        ("defendant_credit_code", "9132\n", "9132"),
        ("defendant_credit_code", "91320114MA\n0000000H", "91320114MA 0000000H"),
        # 值里自带「】」：不能当成标记的结尾
        ("defendant_credit_code", "91320114】MA", "91320114】MA"),
        ("contract_sign_date", "【2024】年【2】月【26】日", "【2024】年【2】月【26】日"),
    ],
)
def test_docx_conflict_marker_removed_and_value_kept(key, value, text):
    fields = _fields(**{key: {"value": value, "src": "律师填写"}})
    assert "【高亮冲突" in render_complaint(fields, mark_fills=True)
    document, _ = _build(fields)
    # 整个值都标黄（签约日期所在的段落后面还有别的填空值）
    assert any(_highlighted(p).startswith(text) for p in document.paragraphs)
    assert "高亮" not in "\n".join(x.text for x in document.paragraphs)
    # 没有多出只剩半个标记的段落
    assert len(document.paragraphs) == len(_build(_fields())[0].paragraphs)


def test_docx_uncertain_markers_inside_sentence_removed():
    # 质保期句：待核实标记在「，」之后、一句里有多处，又带【待补充】；只去标记，文字不变
    fields = _fields(retention_unpaid_amount={"value": None, "src": ""})
    assert "⟦，⚠️ 待核实：根据合同【待补充】⚠️ 待核实：约定" in render_complaint(fields, mark_fills=True)
    p = _para(_build(fields)[0], "案涉合同项下")
    sentence = "，根据合同【待补充】约定，案涉电梯质保期【待补充】"
    assert sentence + "，被告应按合同约定" in p.text and sentence in _highlighted(p)
    assert "待核实" not in p.text and "⚠" not in p.text


def test_docx_party_name_with_line_break_is_one_bold_paragraph():
    document, _ = _build(_fields(defendant_name={"value": "南京虚构\n置业有限公司", "src": "律师填写"}))
    p = _para(document, "被告：")
    assert p.text == "被告：南京虚构置业有限公司" and _bold(p)


@pytest.mark.parametrize(
    "value",
    [
        "南京市雨花台区\n人民法院",
        "南京市雨花台区人民法院 ",
        "南京市雨花台区人民法院\n",
        "⟦南京市雨花台区人民法院 ⟧",
        "\u202a南京市雨花台区人民法院\u202c",
    ],
)
def test_docx_addressee_with_stray_whitespace(value):
    document, _ = _build(_fields(addressee={"value": value, "src": "律师填写"}))
    paras = document.paragraphs
    i = next(i for i, x in enumerate(paras) if x.text == "此致")
    assert paras[i + 1].text == "南京市雨花台区人民法院" and _underlined(paras[i + 1]) == "南京市雨花台区"
    # 后面只有空行、落款、日期
    assert [x.text for x in paras[i + 2 :]] == ["", "虚构电梯（中国）有限公司江苏分公司", "年    月    日"]


@pytest.mark.parametrize(
    ("fields", "text", "underlined"),
    [
        (_fields(), "南京市雨花台区人民法院", "南京市雨花台区"),
        (_arbitration_fields(), "南京仲裁委员会", "南京仲裁委员会"),
        *(
            (_fields(court_district={"value": name, "src": "律师人工确认修改"}), name, name)
            for name in ("上海铁路运输法院", "南京市雨花台区人民法院（虚构法庭）")
        ),
    ],
)
def test_docx_addressee_underlined(fields, text, underlined):
    # 律师写法：法院只在地名下划线，仲裁机构整个名称下划线；不以「人民法院」结尾的法院划整个名称是系统现状
    document, _ = _build(fields)
    paras = document.paragraphs
    p = paras[next(i for i, x in enumerate(paras) if x.text == "此致") + 1]
    assert p.text == text and _underlined(p) == underlined
    assert _highlighted(p) == text and _ind(p) == {}


def test_docx_addressee_missing():
    fields = _fields(
        project_site={"value": None, "src": ""},
        dispute_clause_text={"value": None, "src": ""},
        dispute_clause_location={"value": None, "src": ""},
    )
    document, _ = _build(fields)
    paras = document.paragraphs
    p = paras[next(i for i, x in enumerate(paras) if x.text == "此致") + 1]
    assert "【待补充】" in p.text and "【待补充】" in _underlined(p)


# ── 不可信的填写值、文件属性 ────────────────────────────────────────────────


def test_docx_addressee_empty_after_cleanup_keeps_signature():
    # 受理机构那一行不能消失，否则落款会被当成受理机构
    document, _ = _build(_fields(addressee={"value": "⟧", "src": "律师填写"}))
    texts = [p.text for p in document.paragraphs]
    i = texts.index("此致")
    assert texts[i + 1 :] == ["【待补充】", "", "虚构电梯（中国）有限公司江苏分公司", "年    月    日"]
    assert _highlighted(document.paragraphs[i + 1]) == "【待补充】"


_FAILED_PAGE = "《虚构合同.pdf》第3页因识别失败没有读到"


@pytest.mark.parametrize(
    ("overrides", "blank"),
    [
        (
            {"breach_interest_rate_text": {"value": None, "src": CONTRACT_UNCLEAR_HINT}},
            f"【待补充】（{CONTRACT_UNCLEAR_HINT}，请核对）",
        ),
        (
            {"breach_interest_rate_text": {"value": None, "src": OCR_BUDGET_HINT}},
            f"【待补充】（{OCR_BUDGET_HINT}，可能未读到，请查看上传材料）",
        ),
        (
            {"breach_interest_rate_text": {"value": None, "src": _FAILED_PAGE}},
            f"【待补充】（{_FAILED_PAGE}，请查看上传材料）",
        ),
        ({"interest_term": {"value": "", "src": "律师人工确认修改"}}, "【待补充】"),
    ],
    ids=["分不清本案合同", "识别页数用完", "有页识别失败", "律师清空"],
)
@pytest.mark.parametrize("make_fields", [_fields, _arbitration_fields], ids=["起诉状", "仲裁申请书"])
def test_docx_highlights_interest_term_left_blank(make_fields, overrides, blank):
    # 「违约金 / 逾期付款利息」认不出、留空的两处（请求第 2 项、违约段）与其他【待补充】一样标黄，连同后面的原因（#409）
    fields = make_fields() | overrides
    assert render_complaint(fields, mark_fills=True).count(f"支付⟦{blank}⟧（以¥") == 2
    document, _ = _build(fields)
    paras = [p for p in document.paragraphs if f"支付{blank}（以¥" in p.text]
    assert len(paras) == 2 and paras[0].text.startswith("2、") and "逾期支付合同款已构成违约" in paras[1].text
    for p in paras:
        assert blank in [r.text for r in p.runs if r.font.highlight_color == WD_COLOR_INDEX.YELLOW]
    # 全文每一处【待补充】都有黄底
    for p in document.paragraphs:
        assert _highlighted(p).count("【待补充】") == p.text.count("【待补充】")


@pytest.mark.parametrize("term", ["违约金", "逾期付款利息"])
def test_docx_does_not_highlight_interest_term_written_out(term):
    fields = _fields(interest_term={"value": term, "src": "律师人工确认修改"})
    assert render_complaint(fields, mark_fills=True).count(f"支付{term}（以¥⟦") == 2
    document, _ = _build(fields)
    paras = [p for p in document.paragraphs if f"支付{term}（以¥" in p.text]
    assert len(paras) == 2 and not any(term in _highlighted(p) for p in paras)


@pytest.mark.parametrize("make_fields", [_fields, _arbitration_fields], ids=["起诉状", "仲裁申请书"])
def test_docx_highlights_wording_to_be_checked(make_fields):
    # 措辞写了出来、但出处待核实：预览有「⚠️ 待核实」，Word 去掉这几个字后要标黄，律师才看得出要核对（#571）
    fields = make_fields() | {
        "paid_amount": {"value": 700000, "src": "律师填写"},  # 已付 + 欠款大于总价：到期合同款，待核实
        # 条款只写了乙方的违约责任：按没约定写逾期付款利息，待核实
        "breach_clause_text": {"value": "乙方逾期竣工的，每日按合同总价的万分之三向甲方支付违约金", "src": "《虚构合同.pdf》第5页"},
    }
    raw = render_complaint(fields, mark_fills=True)
    assert raw.count("支付⟦⚠️ 待核实：逾期付款利息⟧（以¥") == 2 and "支付⟦⚠️ 待核实：到期合同款⟧¥⟦" in raw
    assert "⟦⟦" not in raw and "⟧⟧" not in raw
    document, _ = _build(fields)
    highlighted = [r.text for p in document.paragraphs for r in p.runs if r.font.highlight_color == WD_COLOR_INDEX.YELLOW]
    assert highlighted.count("逾期付款利息") == 2 and "到期合同款" in highlighted
    text = "\n".join(p.text for p in document.paragraphs)
    assert text.count("支付逾期付款利息（以¥") == 2 and "待核实" not in text and "⚠" not in text
    # 只是标黄变了：除去填空标记，全文与不带标记的一样；标注过的措辞不算填空，就绪度的填空与缺项里都没有
    assert re.sub("[⟦⟧]", "", raw) == render_complaint(fields)
    keys, missing = fill_status(fields)
    assert not {"interest_term", "debt_term"} & ({*keys} | missing)


def test_docx_highlights_conflicting_wording(monkeypatch):
    monkeypatch.setattr(complaint_renderer, "_conflict_field_keys", lambda _fields: {"interest_term"})
    fields = _fields(interest_term={"value": "违约金", "src": "律师人工确认修改"})
    assert render_complaint(fields, mark_fills=True).count("支付⟦【高亮冲突：违约金】⟧（以¥") == 2
    document, _ = _build(fields)
    paras = [p for p in document.paragraphs if "支付违约金（以¥" in p.text]
    assert len(paras) == 2 and all("违约金" in _highlighted(p) for p in paras)
    assert not any("高亮冲突" in p.text for p in document.paragraphs)


def test_docx_drops_stray_fill_marks_in_values():
    document, _ = _build(_fields(defendant_name={"value": "南京⟧虚构⟦置业", "src": "律师填写"}))
    p = _para(document, "被告：")
    assert p.text == "被告：南京虚构置业" and _highlighted(p) == "南京虚构置业"


def test_docx_survives_control_and_xml_special_characters():
    # 识别结果可能带 Word 不允许的控制字符，直接写会生成失败
    fields = _fields(defendant_name={"value": "南京\x00虚\x0b构\x1f<A&B>\ufffe“置业”有限公司", "src": "律师填写"})
    document, _ = _build(fields)
    assert _para(document, "被告：").text == "被告：南京虚构<A&B>“置业”有限公司"


@pytest.mark.parametrize(("fields", "title"), [(_fields(), "民事起诉状"), (_arbitration_fields(), "仲裁申请书")])
def test_docx_properties_do_not_leak_tool_name(fields, title):
    document, data = _build(fields)
    core = document.core_properties
    assert core.title == title and core.author == "" and core.comments == ""
    assert core.created.replace(tzinfo=UTC) == _NOW
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        assert not any("thumbnail" in n for n in z.namelist())
        assert "docProps/app.xml" not in z.namelist()  # 库自带的软件名、模板名、字数
        assert b"python-docx" not in b"".join(z.read(n) for n in z.namelist())
