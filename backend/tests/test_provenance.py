# provenance 单测：逐页锚定定页 + 通道判定 + src 优先，以及 enrich_provenance 富化。
from app.services.extraction import enrich_provenance
from app.services.provenance import resolve_provenance


def _pages(*texts):
    return [{"page": i + 1, "text": t} for i, t in enumerate(texts)]


def test_exact_hit_resolves_page_in_src_file():
    files = [
        {
            "filename": "审批表.pdf",
            "is_scanned": False,
            "pages": _pages("封面", "被告：某某电梯公司"),
        },
    ]
    prov = resolve_provenance("某某电梯公司", "《审批表.pdf》被告栏", files)
    assert prov.page == 2
    assert prov.filename == "审批表.pdf"
    assert prov.channel == "text"
    assert prov.anchor_quality == "exact"


def test_prefers_src_named_file_over_other():
    # 同一个值同时出现在两个文件；src 指向合同 → 应返回合同里的页
    files = [
        {
            "filename": "审批表.pdf",
            "is_scanned": False,
            "pages": _pages("张三 138xxxx"),
        },
        {
            "filename": "合同.pdf",
            "is_scanned": False,
            "pages": _pages("甲方", "联系人 张三"),
        },
    ]
    prov = resolve_provenance("张三", "《合同.pdf》第2页", files)
    assert prov.filename == "合同.pdf"
    assert prov.page == 2


def test_scanned_file_marks_ocr_channel():
    files = [
        {
            "filename": "安装合同.pdf",
            "is_scanned": True,
            "pages": _pages("付款条款：验收后30日内支付"),
        },
    ]
    prov = resolve_provenance("验收后30日内支付", "《安装合同.pdf》付款条款", files)
    assert prov.channel == "ocr"
    assert prov.page == 1


def test_amount_equivalence_resolves_page():
    files = [
        {
            "filename": "审批表.pdf",
            "is_scanned": False,
            "pages": _pages("金额一览", "合同总价 894,934.00 元"),
        },
    ]
    prov = resolve_provenance(894934, "《审批表.pdf》金额", files)
    assert prov.page == 2
    assert prov.anchor_quality == "exact"


def test_no_hit_returns_empty_provenance():
    files = [
        {
            "filename": "审批表.pdf",
            "is_scanned": False,
            "pages": _pages("完全无关的内容"),
        },
    ]
    prov = resolve_provenance("查无此值", "《审批表.pdf》", files)
    assert prov.page is None
    assert prov.filename is None
    assert prov.anchor_quality == "none"


def test_no_pages_falls_back_to_text_page_none():
    files = [
        {
            "filename": "老客户端.pdf",
            "is_scanned": False,
            "text": "被告：某某公司",
            "pages": [],
        },
    ]
    prov = resolve_provenance("某某公司", "《老客户端.pdf》", files)
    assert prov.filename == "老客户端.pdf"
    assert prov.page is None  # 无分页信息 → 命中但页码未知
    assert prov.anchor_quality == "exact"


def test_enrich_provenance_writes_fields():
    fields = {
        "defendant_name": {"value": "某某电梯公司", "src": "《审批表.pdf》被告栏"},
        "total_amount": {"value": 894934, "src": "《审批表.pdf》金额"},
        "missing_field": {"value": None, "src": ""},
        "contacts": [
            {
                "name": {"value": "张三", "src": "《审批表.pdf》"},
                "phone": {"value": None, "src": ""},
            }
        ],
    }
    files = [
        {
            "filename": "审批表.pdf",
            "is_scanned": False,
            "pages": _pages(
                "封面", "被告：某某电梯公司  联系人 张三", "合同总价 894,934 元"
            ),
        }
    ]
    enrich_provenance(fields, files)

    assert fields["defendant_name"]["page"] == 2
    assert fields["defendant_name"]["channel"] == "text"
    assert fields["defendant_name"]["confidence"] >= 60  # text + exact → 70
    assert fields["total_amount"]["page"] == 3
    # 未命中/空值：页码 None，confidence 偏低（走「待核实」）
    assert fields["missing_field"]["page"] is None
    assert fields["missing_field"]["confidence"] < 60
    # 嵌套 contacts 也被富化
    assert fields["contacts"][0]["name"]["page"] == 2


# ── 出处文字里的页码与锚定页码一致（#120）──────────────────────────────────
_SEAL_CONTRACT = {
    "filename": "虚构安装合同.pdf",
    "identified_type": "合同",
    "is_scanned": True,
    # 乙方名称在封面（第 1 页）和盖章页（第 3 页）都出现
    "pages": _pages("乙方：虚构电梯工程有限公司", "付款方式", "乙方（盖章）：虚构电梯工程有限公司"),
}


def test_prefers_cited_page_when_value_appears_on_several_pages():
    prov = resolve_provenance(
        "虚构电梯工程有限公司", "《虚构安装合同.pdf》第3页盖章页", [_SEAL_CONTRACT]
    )
    assert prov.page == 3


def test_cited_page_without_value_falls_back_to_first_hit():
    prov = resolve_provenance(
        "虚构电梯工程有限公司", "《虚构安装合同.pdf》第2页", [_SEAL_CONTRACT]
    )
    assert prov.page == 1


def test_enrich_keeps_cited_page_in_src_and_page_consistent():
    fields = {
        "contract_party_b": {
            "value": "虚构电梯工程有限公司",
            "src": "《虚构安装合同.pdf》第3页盖章页（OCR识别，请核实）",
        }
    }
    enrich_provenance(fields, [_SEAL_CONTRACT])
    node = fields["contract_party_b"]
    assert node["page"] == 3
    assert "第3页" in node["src"]


def test_enrich_rewrites_page_in_src_when_cited_page_misses():
    # 模型写第 2 页，第 2 页没有这个值，实际命中第 1 页：出处文字改成第 1 页，与按钮一致
    fields = {
        "contract_party_b": {
            "value": "虚构电梯工程有限公司",
            "src": "《虚构安装合同.pdf》第2页（OCR识别，请核实）",
        }
    }
    enrich_provenance(fields, [_SEAL_CONTRACT])
    node = fields["contract_party_b"]
    assert node["page"] == 1
    assert "第1页" in node["src"] and "第2页" not in node["src"]
    assert node["src"].endswith("（OCR识别，请核实）")
    # 再锚定一次（OCR 补读后会重算）结果不变
    enrich_provenance(fields, [_SEAL_CONTRACT])
    assert fields["contract_party_b"]["src"] == node["src"]


def test_page_inside_filename_is_ignored_and_never_rewritten():
    # 文件名里有「第2页」：既不当出处页，也不能被改写，否则原件按钮找不到文件（#122 评审）
    contract = _SEAL_CONTRACT | {"filename": "扫描合同第2页.pdf"}
    fields = {
        "contract_party_b": {
            "value": "虚构电梯工程有限公司",
            "src": "《扫描合同第2页.pdf》第3页盖章页",
        }
    }
    enrich_provenance(fields, [contract])
    node = fields["contract_party_b"]
    assert node["page"] == 3
    assert node["src"] == "《扫描合同第2页.pdf》第3页盖章页"

    fields = {"contract_party_b": {"value": "虚构电梯工程有限公司", "src": "《扫描合同第2页.pdf》"}}
    enrich_provenance(fields, [contract])
    assert fields["contract_party_b"]["src"] == "《扫描合同第2页.pdf》"


def test_cited_page_without_filename_used_when_file_is_unique():
    # 模型只写「合同第3页盖章页」、值只出现在一份文件里：仍按第 3 页（#122 评审）
    approval = {"filename": "虚构审批表.pdf", "is_scanned": False, "pages": _pages("合同类型：安装")}
    prov = resolve_provenance(
        "虚构电梯工程有限公司", "合同第3页盖章页", [approval, _SEAL_CONTRACT]
    )
    assert (prov.filename, prov.page) == ("虚构安装合同.pdf", 3)


def test_cited_page_without_filename_ignored_when_file_is_ambiguous():
    # 值出现在两份文件里、src 没写文件名：「第3页」说不清是哪份的，仍取第一处命中
    other = {"filename": "虚构补充协议.pdf", "is_scanned": False,
             "pages": _pages("乙方：虚构电梯工程有限公司", "", "乙方：虚构电梯工程有限公司")}
    prov = resolve_provenance("虚构电梯工程有限公司", "第3页", [other, _SEAL_CONTRACT])
    assert (prov.filename, prov.page) == ("虚构补充协议.pdf", 1)


# ── 出处写签章类位置、没写页码：取盖章所在的页（#353）──────────────────────────────
_PARTY_A = "虚构梧桐电梯工程有限公司"
# issue 复现：名称在封面（第 1 页）和盖章页（第 3 页）都出现
_COVER_SEAL = {
    "filename": "虚构安装合同.pdf",
    "identified_type": "合同",
    "is_scanned": True,
    "pages": _pages(f"甲方：{_PARTY_A} 乙方：虚构乙方", "第一条 ……", f"甲方（盖章）：{_PARTY_A}"),
}


def test_seal_spot_without_page_prefers_page_with_seal_words():
    for src in ("《虚构安装合同.pdf》签章页", "《虚构安装合同.pdf》盖章页甲方", "《虚构安装合同.pdf》签署页",
                "《虚构安装合同.pdf》甲方盖章处（OCR识别，请核实）", "合同签字页"):
        assert resolve_provenance(_PARTY_A, src, [_COVER_SEAL]).page == 3, src


def test_seal_spot_rule_keeps_page_written_in_src():
    # 写了页码的照旧按出处页：模型说第 1 页签章页，第 1 页能命中就取第 1 页
    assert resolve_provenance(_PARTY_A, "《虚构安装合同.pdf》第1页签章页", [_COVER_SEAL]).page == 1


def test_other_positions_still_take_first_hit():
    # 出处不是签章类位置（封面、首部、没写位置）的照旧取第一处命中
    for src in ("《虚构安装合同.pdf》封面", "《虚构安装合同.pdf》首部甲方", "《虚构安装合同.pdf》", None):
        assert resolve_provenance(_PARTY_A, src, [_COVER_SEAL]).page == 1, src


def test_seal_words_beat_last_page():
    # 盖章字样所在页优先于命中的最后一页（附件清单页也写了甲方名称）
    contract = _COVER_SEAL | {"pages": _pages(
        f"甲方：{_PARTY_A}", f"甲方（盖章）：{_PARTY_A}", f"附件：{_PARTY_A}项目设备清单",
    )}
    assert resolve_provenance(_PARTY_A, "《虚构安装合同.pdf》签章页", [contract]).page == 2


def test_without_seal_words_falls_back_to_last_hit():
    # 命中页里都没有盖章字样：取命中的最后一页（第 3 页没有这个值，不算）
    contract = _COVER_SEAL | {"pages": _pages(
        f"甲方：{_PARTY_A}", f"甲方代表签字：虚构甲 单位：{_PARTY_A}", "第九条 ……",
    )}
    assert resolve_provenance(_PARTY_A, "《虚构安装合同.pdf》签章页", [contract]).page == 2


def test_seal_words_with_ocr_spaces_and_halfwidth_brackets():
    # OCR 在字间插空格、括号识别成半角、盖章两字被换行拆开：照样认作盖章字样
    for seal in ("甲方（ 盖 章 ）：", "甲方(章)：", "甲方签章：", "甲方（盖\n章）："):
        contract = _COVER_SEAL | {"pages": _pages(
            f"甲方：{_PARTY_A}", f"{seal}{_PARTY_A}", f"甲方联系人：虚构乙\n{_PARTY_A}",
        )}
        assert resolve_provenance(_PARTY_A, "《虚构安装合同.pdf》盖章页", [contract]).page == 2, seal


def test_seal_page_needs_the_same_anchor_quality():
    # 只在同等质量的命中里挑页：盖章页上的名称 OCR 认错了一个字（模糊命中），仍取封面的精确命中
    contract = _COVER_SEAL | {"pages": _pages(
        f"甲方：{_PARTY_A}", "第一条 ……", "甲方（盖章）：虚构梧桐电悌工程有限公司",
    )}
    prov = resolve_provenance(_PARTY_A, "《虚构安装合同.pdf》签章页", [contract])
    assert (prov.page, prov.anchor_quality) == (1, "exact")


def test_seal_spot_keeps_file_choice():
    # 只换页不换文件：审批表里也有这个名称，出处写的是合同签章页 → 仍是合同，取合同的盖章页
    approval = {"filename": "虚构审批表.pdf", "is_scanned": False, "pages": _pages(f"合同买方名称：{_PARTY_A}")}
    prov = resolve_provenance(_PARTY_A, "《虚构安装合同.pdf》签章页", [approval, _COVER_SEAL])
    assert (prov.filename, prov.page) == ("虚构安装合同.pdf", 3)
    assert set(prov.candidates) == {"虚构安装合同.pdf", "虚构审批表.pdf"}


def test_seal_spot_of_a_later_file_does_not_apply_to_the_cited_one():
    # 「《甲》封面；《乙》签章页」：签章页说的是乙，选中的甲照旧取第一处命中
    prov = resolve_provenance(_PARTY_A, "《虚构安装合同.pdf》封面；《虚构补充协议.pdf》签章页", [_COVER_SEAL])
    assert prov.page == 1


def test_page_of_a_later_file_does_not_block_the_seal_page():
    # 「《合同》签章页；《审批表》第1页」：第 1 页说的是审批表，合同没写页码，照样取合同的盖章页（Codex 评审）
    approval = {"filename": "虚构审批表.pdf", "is_scanned": False, "pages": _pages(f"合同买方名称：{_PARTY_A}")}
    prov = resolve_provenance(
        _PARTY_A, "《虚构安装合同.pdf》签章页；《虚构审批表.pdf》第1页", [approval, _COVER_SEAL]
    )
    assert (prov.filename, prov.page) == ("虚构安装合同.pdf", 3)


def test_seal_page_flows_to_upstream_and_derived_fields():
    # issue 复现整条链：抽取锚定后合同甲方、乙方取第 3 页，沿用它们的被告名称、原告名称也是第 3 页
    from app.services.derived_fields import apply_derived_fields

    party_b = "日立电梯（中国）有限公司梧桐分公司"
    contract = _COVER_SEAL | {"pages": _pages(
        f"甲方：{_PARTY_A} 乙方：{party_b}", "第一条 ……", f"甲方（盖章）：{_PARTY_A}\n乙方（盖章）：{party_b}",
    )}
    fields = {
        "contract_type": {"value": "安装合同", "src": "《虚构审批表.pdf》合同类型"},
        "contract_party_a": {"value": _PARTY_A, "src": "《虚构安装合同.pdf》签章页"},
        "contract_party_b": {"value": party_b, "src": "《虚构安装合同.pdf》盖章页乙方"},
    }
    approval = {"filename": "虚构审批表.pdf", "identified_type": "审批表", "is_scanned": False,
                "pages": _pages(f"合同类型：安装合同\n合同买方名称：{_PARTY_A}")}
    files = [approval, contract]
    for key, node in fields.items():
        enrich_provenance(node, files, key)
    apply_derived_fields(fields)
    assert fields["contract_party_a"]["page"] == 3 and fields["contract_party_b"]["page"] == 3
    assert fields["defendant_name"]["page"] == 3
    assert fields["plaintiff_name_final"]["page"] == 3


# ── 台数、地址回原文（#231）──────────────────────────────────────────────────────
_REPORT = {
    "filename": "电梯监督检验报告1.pdf", "is_scanned": False,
    "pages": _pages("电梯监督检验报告\n设备代码 31103101202400000071", "批准：虚构检验员 日期：2024年3月7日"),
}
_APPROVAL = {
    "filename": "审批表.pdf", "is_scanned": False,
    "pages": _pages("签约台数\n3\n合同总额\n300,000.00\n买方单位地址\n虚构市甲区虚构路12号"),
}


def test_qty_matching_only_a_date_digit_is_unanchored():
    # 模型说验收台数 3 出自报告，报告里只有日期「2024年3月7日」里的 3：未命中，标「原文未找到，待核实」，
    # 不再显示成出自报告的正常值
    fields = {"elevator_qty_by_acceptance": {"value": 3, "src": "《电梯监督检验报告1.pdf》"}}
    enrich_provenance(fields, [_REPORT])
    node = fields["elevator_qty_by_acceptance"]
    assert node["verified"] is False and node["source_file"] is None
    assert "原文未找到，待核实" in node["src"]


def test_qty_resolves_to_file_with_unit_context():
    # 同一个 3，审批表「签约台数 3」挨着「台」：来源是审批表，报告里日期的 3 不算候选
    fields = {"elevator_qty_by_approval": {"value": "3台", "src": "《审批表.pdf》签约台数"}}
    enrich_provenance(fields, [_REPORT, _APPROVAL])
    node = fields["elevator_qty_by_approval"]
    assert node["source_candidates"] == ["审批表.pdf"] and node["verified"] is True


def test_code_counted_qty_keeps_count_note():
    # 代码按设备代码数出来的台数：原文里没有「共 1 台」，不标原文未找到，计数说明也不被改写成别的文件
    src = "《电梯监督检验报告1.pdf》按设备代码计数：共 1 个不同设备代码（代码计数）"
    fields = {"elevator_qty_by_acceptance": {"value": 1, "src": src}}
    enrich_provenance(fields, [_REPORT, _APPROVAL])
    node = fields["elevator_qty_by_acceptance"]
    assert node["src"] == src
    assert "verified" not in node and "source_file" not in node


def test_address_candidates_only_where_written():
    # 地址只写在审批表：合同里有「12」（日期、条款号）不再算候选（#231 原例：参考地址候选混进 4 份文件）
    contract = {"filename": "合同.pdf", "is_scanned": False, "pages": _pages("第12条 其他\n签订日期：2024年12月12日")}
    fields = {"defendant_address_ref": {"value": "虚构市甲区虚构路12号", "src": "《合同.pdf》甲方地址"}}
    enrich_provenance(fields, [contract, _APPROVAL, _REPORT])
    node = fields["defendant_address_ref"]
    assert node["source_candidates"] == ["审批表.pdf"] and node["source_file"] == "审批表.pdf"
    assert node["src"].startswith("《审批表.pdf》")


# ── 条款位置按条号核对、按条款处定页 ────────────────────────────────────────────────
def test_clause_location_page_is_where_the_clause_number_is():
    # 第 1 页的日期、金额里也有 4.1：不算，页码按条款 4.1 所在的第 2 页
    contract = {"filename": "合同.pdf", "is_scanned": False, "pages": _pages(
        "第一条 工程概况\n签订日期：2024.4.1\n合同总价4.1万元\n第四条 违约责任",
        "4.1 甲方逾期付款的，按日万分之五支付利息。\n第五条 争议解决\n5.1 向工程所在地法院起诉。",
    )}
    fields = {
        "breach_interest_clause_location": {"value": "第四条第4.1条", "src": "《合同.pdf》违约责任"},
        "dispute_clause_location": {"value": "第五条5.1及第一条", "src": "《合同.pdf》争议解决"},
    }
    enrich_provenance(fields, [contract])
    for key, node in fields.items():
        assert node["verified"] is True and node["page"] == 2, key
        assert "原文未找到" not in node["src"]


def test_clause_location_not_in_contract_is_unanchored():
    contract = {"filename": "合同.pdf", "is_scanned": False, "pages": _pages(
        "第四条 违约责任\n4.1 甲方逾期付款的……\n签订日期：2024.4.3", "第五条 争议解决\n5.1 向法院起诉。",
    )}
    fields = {
        "breach_interest_clause_location": {"value": "第四条第4.3条", "src": "《合同.pdf》违约责任"},
        "dispute_clause_location": {"value": "第五条5.1", "src": "《合同.pdf》争议解决"},
    }
    enrich_provenance(fields, [contract])
    assert fields["breach_interest_clause_location"]["verified"] is False
    assert "原文未找到，待核实" in fields["breach_interest_clause_location"]["src"]
    assert fields["dispute_clause_location"]["verified"] is True


def test_spaced_decimal_in_contract_keeps_contract_as_source():
    # 合同写「90000. 50」（小数点后多了空格，#302）、审批表写「90,000.50」：两处是同一个金额，同等命中，出处仍按模型写的合同
    files = [
        {"filename": "审批表.pdf", "pages": [{"page": 1, "text": "安装合同总额\n90,000.50"}]},
        {"filename": "合同.pdf", "pages": [{"page": 2, "text": "本合同安装总价为人民币90000. 50元"}]},
    ]
    prov = resolve_provenance("90000.50", "《合同.pdf》第二条", files)
    assert (prov.filename, prov.page, prov.anchor_quality) == ("合同.pdf", 2, "exact")
