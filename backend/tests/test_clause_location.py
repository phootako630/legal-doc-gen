# 条款号写法兜底（#142）：不依赖模型这次写「第十二条」还是「第12.1条」。虚构条款。
import pytest

from app.services.clause_location import refine_clause_locations

_PAGE = """第十二条 争议解决
12.1 所有因本合同引起的争议，双方协商不成的，提交虚构仲裁委员会仲裁。
12.2 仲裁期间合同其他部分继续履行。
第六条 付款方式
6.1 甲方按照本合同第6条之规定，于验收合格后30日内支付至合同总价的95%。"""


def _files(text=_PAGE):
    return [{"filename": "虚构合同.pdf", "identified_type": "合同", "is_scanned": True,
             "pages": [{"page": 3, "text": text}], "text": text}]


def _fields(loc, key="dispute", clause="所有因本合同引起的争议，双方协商不成的，提交虚构仲裁委员会仲裁。"):
    return {
        f"{key}_clause_location": {"value": loc, "src": "《虚构合同.pdf》第3页（OCR识别，请核实）"},
        f"{key}_clause_text": {"value": clause, "src": "《虚构合同.pdf》第3页（OCR识别，请核实）"},
    }


def test_chinese_article_refined_to_sub_item():
    fields = _fields("第十二条")
    refine_clause_locations(fields, _files())
    loc = fields["dispute_clause_location"]
    assert loc["value"] == "第12.1条"
    assert "原写作「第十二条」" in loc["src"] and "OCR" in loc["src"]


def test_arabic_article_refined_to_sub_item():
    fields = _fields("第12条")
    refine_clause_locations(fields, _files())
    assert fields["dispute_clause_location"]["value"] == "第12.1条"


def test_mismatched_number_unchanged():
    fields = _fields("第十一条")
    refine_clause_locations(fields, _files())
    assert fields["dispute_clause_location"]["value"] == "第十一条"


def test_chinese_article_to_arabic_when_contract_uses_arabic():
    # 付款条款原文没有紧跟子项编号（模型摘了中间一段），但合同用阿拉伯数字编子项 →「第6条」
    clause = "于验收合格后30日内支付至合同总价的95%"
    fields = _fields("第六条", key="payment", clause=clause)
    refine_clause_locations(fields, _files())
    assert fields["payment_clause_location"]["value"] == "第6条"
    assert "合同用阿拉伯数字编条款" in fields["payment_clause_location"]["src"]


@pytest.mark.parametrize("loc", ["第六条及第十二条", "第六条（付款方式）", "第六条第（一）款"])
def test_only_single_article_location_refined(loc):
    # 整个位置不是单独一个「第X条」：不细化、不改阿拉伯数字，出处也不加说明
    fields = _fields(loc, key="payment", clause="于验收合格后30日内支付至合同总价的95%")
    refine_clause_locations(fields, _files())
    assert fields["payment_clause_location"]["value"] == loc
    assert "原写作" not in fields["payment_clause_location"]["src"]


def test_arabic_numbering_of_other_articles_does_not_count():
    # 合同只有第七条用阿拉伯数字编子项，第六条自己写的是中文数字：照写「第六条」
    text = "第六条 付款方式\n甲方于验收合格后30日内支付至合同总价的95%。\n第七条 质量保证\n7.1 质保期二十四个月。"
    fields = _fields("第六条", key="payment", clause="甲方于验收合格后30日内支付至合同总价的95%。")
    refine_clause_locations(fields, _files(text))
    assert fields["payment_clause_location"]["value"] == "第六条"


def test_payment_sub_item_refined():
    clause = "甲方按照本合同第6条之规定，于验收合格后30日内支付至合同总价的95%。"
    fields = _fields("第六条", key="payment", clause=clause)
    refine_clause_locations(fields, _files())
    assert fields["payment_clause_location"]["value"] == "第6.1条"


def test_chinese_numbering_only_unchanged():
    page = "第六条 付款方式\n甲方于验收合格后30日内支付至合同总价的95%。"
    fields = _fields("第六条", key="payment", clause="甲方于验收合格后30日内支付至合同总价的95%。")
    refine_clause_locations(fields, _files(page))
    assert fields["payment_clause_location"]["value"] == "第六条"


def test_lawyer_edit_and_combined_locations_untouched():
    fields = _fields("第十二条")
    fields["dispute_clause_location"]["src"] = "律师确认修改"
    refine_clause_locations(fields, _files())
    assert fields["dispute_clause_location"]["value"] == "第十二条"
    fields = _fields("第2条及战略合同第十二条")
    refine_clause_locations(fields, _files())
    assert fields["dispute_clause_location"]["value"] == "第2条及战略合同第十二条"


def test_duplicate_openings_left_alone():
    # 12.1 与 12.2 开头相同：命中不止一处，分不清摘自哪一项，不改（#147 评审）
    page = ("第十二条 付款\n12.1 甲方应于合同签订后七日内向乙方支付合同总价款的百分之十作为预付款。\n"
            "12.2 甲方应于合同签订后七日内向乙方支付合同总价款的百分之十作为预付款，另付质保金。")
    fields = _fields("第十二条", clause="甲方应于合同签订后七日内向乙方支付合同总价款的百分之十作为预付款，另付质保金。")
    refine_clause_locations(fields, _files(page))
    # 不细化到子项；合同用阿拉伯数字编子项，只把条号写成阿拉伯数字
    assert fields["dispute_clause_location"]["value"] == "第12条"


def test_sub_number_must_start_the_line():
    page = "第十二条 争议解决\n详见附件12.1所有因本合同引起的争议，双方协商不成的，提交虚构仲裁委员会仲裁。"
    fields = _fields("第十二条")
    refine_clause_locations(fields, _files(page))
    assert fields["dispute_clause_location"]["value"] == "第十二条"


def test_unmatched_source_file_left_alone():
    # 出处里的文件名对不上任何上传文件：不拿别的合同当依据（#147 评审）
    fields = _fields("第十二条")
    fields["dispute_clause_text"]["src"] = "《另一份合同.pdf》第3页"
    refine_clause_locations(fields, _files())
    assert fields["dispute_clause_location"]["value"] == "第十二条"


def test_arabic_evidence_only_from_source_contract():
    # 本合同全用中文编号，另一份合同里有「6.1」：不改（#147 评审）
    own = "第六条 付款方式\n甲方于验收合格后30日内支付至合同总价的95%。"
    other = {"filename": "虚构补充合同.pdf", "identified_type": "合同", "text": "6.1 另一份合同的付款", "pages": []}
    fields = _fields("第六条", key="payment", clause="甲方于验收合格后30日内支付至合同总价的95%。")
    refine_clause_locations(fields, _files(own) + [other])
    assert fields["payment_clause_location"]["value"] == "第六条"


def test_only_cited_page_searched():
    # 出处写了第3页：只在第3页找；同样的原文在第5页前有「12.1」不算
    files = [{"filename": "虚构合同.pdf", "identified_type": "合同", "is_scanned": True, "pages": [
        {"page": 3, "text": "第十二条\n所有因本合同引起的争议，双方协商不成的，提交虚构仲裁委员会仲裁。"},
        {"page": 5, "text": "12.1 所有因本合同引起的争议，双方协商不成的，提交虚构仲裁委员会仲裁。"},
    ]}]
    fields = _fields("第十二条")
    refine_clause_locations(fields, files)
    assert fields["dispute_clause_location"]["value"] == "第12条"  # 不细化成第5页的「12.1」


# ── 争议条款转引战略合同的组合位置：主合同条号写成阿拉伯数字（律师仲裁申请书写「案涉合同第2条及战略合作合同第10条」）──
_MAIN_REF = (
    "1 以下文件为本合同的组成部分：\n(1) 本合同书；\n(2) 虚构集团战略合作合同（以下简称“战略合同”）；\n"
    "2 本合同的供货范围、结算、违约责任、争议的解决与其他约定按“战略合同”内相关条款执行。\n"
    "3 本合同一式四份，双方各执两份。"
)


def _combo(loc, main_text=_MAIN_REF):
    files = [
        {"filename": "虚构供货合同.pdf", "identified_type": "合同", "pages": [{"page": 2, "text": main_text}]},
        {"filename": "虚构战略合作合同.pdf", "identified_type": "战略合同",
         "pages": [{"page": 4, "text": "第十条 争议解决\n协商不成的，提交虚构仲裁委员会仲裁。"}]},
    ]
    fields = {
        "dispute_clause_location": {"value": loc, "src": "《虚构战略合作合同.pdf》（OCR识别，请核实）"},
        "dispute_clause_text": {"value": "协商不成的，提交虚构仲裁委员会仲裁。", "src": "《虚构战略合作合同.pdf》第4页"},
    }
    refine_clause_locations(fields, files)
    return fields["dispute_clause_location"]


def test_strategic_combo_main_article_to_arabic():
    loc = _combo("第二条及战略合同第10条")
    assert loc["value"] == "第2条及战略合同第10条"
    assert "原写作「第二条及战略合同第10条」" in loc["src"]


@pytest.mark.parametrize(
    "raw", ["第二条及战略合同第10.2款", "第二条及战略合同第10条（争议解决）", "第二条第1款及战略合同第10条", "第二条及战略合同"]
)
def test_strategic_combo_only_when_both_sides_stop_at_article(raw):
    # 两边都只写到「条」才改前半；带款 / 项、括注，或战略合同条款号没读到的照旧
    loc = _combo(raw)
    assert loc["value"] == raw
    assert "原写作" not in loc["src"]


def test_strategic_combo_left_alone_when_main_contract_uses_chinese_numbering():
    main = "第一条 合同组成\n第二条 争议的解决按“战略合同”内相关条款执行。"
    assert _combo("第二条及战略合同第10条", main)["value"] == "第二条及战略合同第10条"
    # 主合同没有转引句：找不到依据，不改
    assert _combo("第二条及战略合同第10条", "2 本合同的供货范围按附件执行。")["value"] == "第二条及战略合同第10条"


def test_strategic_combo_left_alone_when_main_number_was_guessed():
    # 主合同转引条款号是按扫描页列表顺序推算的（OCR 丢了编号）：不据此改写，保留原值
    main = (
        '<ol><li data-bbox="137 100 300 110">以下文件为本合同的组成部分。</li></ol>\n'
        '<ol><li data-bbox="137 120 770 130">争议的解决按“战略合同”内相关条款执行。</li></ol>'
    )
    assert _combo("第二条及战略合同第10条", main)["value"] == "第二条及战略合同第10条"


def test_quantity_line_is_not_arabic_article_heading():
    # 「2 台电梯」是数量，不算阿拉伯数字条款标题
    main = "第二条 争议的解决按“战略合同”内相关条款执行。\n2 台电梯于验收后移交。"
    assert _combo("第二条及战略合同第10条", main)["value"] == "第二条及战略合同第10条"


def test_strategic_combo_locked_to_single_reference_contract():
    # 两份主合同都写有转引句（A 用「2 本合同……」，B 用「第二条」）：不按上传顺序挑，一律不改并提示核对（#178 评审）
    other = {"filename": "虚构补充供货合同.pdf", "identified_type": "合同",
             "pages": [{"page": 1, "text": "第一条 标的\n第二条 争议的解决按“战略合同”内相关条款执行。"}]}
    for order in ("a_first", "b_first"):
        files = [
            {"filename": "虚构供货合同.pdf", "identified_type": "合同", "pages": [{"page": 2, "text": _MAIN_REF}]},
            {"filename": "虚构战略合作合同.pdf", "identified_type": "战略合同", "pages": []},
        ]
        files = files + [other] if order == "a_first" else [other] + files
        fields = {
            "dispute_clause_location": {"value": "第二条及战略合同第10条", "src": "《虚构战略合作合同.pdf》"},
            "dispute_clause_text": {"value": "提交虚构仲裁委员会仲裁。", "src": "《虚构战略合作合同.pdf》第4页"},
        }
        refine_clause_locations(fields, files)
        loc = fields["dispute_clause_location"]
        assert loc["value"] == "第二条及战略合同第10条", order
        assert "请律师核对" in loc["src"]


def test_chinese_article_to_arabic_when_body_cites_arabic_article():
    # 合同没有「6.1」这类行首子项，只在正文写「第6条」：也算用阿拉伯数字编条款 →「第6条」
    page = "第六条 付款方式\n甲方按本合同第6条约定，于验收合格后30日内支付至合同总价的95%。"
    fields = _fields("第六条", key="payment", clause="于验收合格后30日内支付至合同总价的95%。")
    refine_clause_locations(fields, _files(page))
    assert fields["payment_clause_location"]["value"] == "第6条"


def test_line_start_sub_item_alone_counts_as_arabic():
    # 正文没写「第6条」，只有行首「6.1」子项：也算合同用阿拉伯数字编条款 →「第6条」
    page = "第六条 付款方式\n6.1 甲方于验收合格后30日内支付至合同总价的95%。"
    fields = _fields("第六条", key="payment", clause="于验收合格后30日内支付至合同总价的95%。")
    refine_clause_locations(fields, _files(page))
    assert fields["payment_clause_location"]["value"] == "第6条"


def test_sub_item_on_other_page_not_used():
    # 出处写第3页，原文只在第5页「12.1」后出现：不按别页的子项细化
    files = [{"filename": "虚构合同.pdf", "identified_type": "合同", "is_scanned": True, "pages": [
        {"page": 3, "text": "第十二条 争议解决"},
        {"page": 5, "text": "12.1 所有因本合同引起的争议，双方协商不成的，提交虚构仲裁委员会仲裁。"},
    ]}]
    fields = _fields("第十二条")
    refine_clause_locations(fields, files)
    assert fields["dispute_clause_location"]["value"] == "第12条"


# ── 只写最细一级（#284）：「第十四条第14.1条」→「第14.1条」；要求上下级同号，组合位置逐段处理，款 / 项不改 ──
@pytest.mark.parametrize(
    ("key", "raw", "finest"),
    [
        ("dispute", "第十四条第14.1条", "第14.1条"),
        ("payment", "第五条 第 5.2 条", "第5.2条"),
        ("payment", "第十一条第11.4.2条", "第11.4.2条"),
        ("dispute", "第14条第14.1条", "第14.1条"),
        # 组合位置逐段处理；战略合同转引两段都改
        ("dispute", "第十四条第14.1条及第六条第6.3条", "第14.1条及第6.3条"),
        ("dispute", "第二条第2.1条及战略合同第十条第10.1条", "第2.1条及战略合同第10.1条"),
        ("dispute", "第十四条第14.1条及第一条", "第14.1条及第一条"),
    ],
)
def test_parent_article_dropped_when_same_as_sub_item(key, raw, finest):
    fields = _fields(raw, key=key)
    refine_clause_locations(fields, _files())
    loc = fields[f"{key}_clause_location"]
    assert loc["value"] == finest
    assert f"原写作「{raw}」" in loc["src"] and "OCR" in loc["src"]


@pytest.mark.parametrize(
    "raw",
    [
        "第十四条第13.1条",  # 上级条号与子项不是同一条：不改
        "第二条第2.2款",  # 款、项不在此列
        "第五条5.1及第一条",
        "第11.3条及第2条",
    ],
)
def test_parent_article_kept_when_not_same_article(raw):
    fields = _fields(raw)
    refine_clause_locations(fields, _files())
    assert fields["dispute_clause_location"]["value"] == raw


def test_parent_article_kept_when_lawyer_edited():
    fields = _fields("第十四条第14.1条")
    fields["dispute_clause_location"]["src"] = "律师人工确认修改"
    refine_clause_locations(fields, _files())
    assert fields["dispute_clause_location"] == {"value": "第十四条第14.1条", "src": "律师人工确认修改"}
