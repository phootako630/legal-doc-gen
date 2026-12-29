# derived_fields 单测：逾期利息常规话术 + 按工程所在地推定管辖法院 + 律师修改不被覆盖
import re

import pytest

from app.services.clause_no import finest_clause_no
from app.services.clause_no import strip_repeated_clause_no as _strip_repeated_clause_no
from app.services.derived_fields import (
    LPR_INTEREST_BASIS,
    apply_derived_fields,
    derive_court_district,
    elevator_qty_contract_field,
    is_lump_sum_penalty,
)


@pytest.mark.parametrize(
    ("site", "expected"),
    [
        ("江苏省南京市雨花台区某某二期项目", "南京市雨花台区"),
        ("南京市鼓楼区某路1号", "南京市鼓楼区"),
        ("上海市浦东新区张江路1号", "上海市浦东新区"),
        ("广西壮族自治区南宁市青秀区民族大道", "南宁市青秀区"),
        ("江苏省苏州市昆山市花桥镇", "昆山市"),
        ("江苏省徐州市沛县某镇某路", "沛县"),  # 县只写县名（补充答复 Q5）  # 县级市只写县级市（确认单四第 3 题）
        ("山东省济南市市中区经十路", "济南市市中区"),
        ("位于南京市雨花台区", "南京市雨花台区"),
        # 合同省了「市」字：两字城市名 + 市辖区
        ("苏州吴江区某某路以北、某某路以东地块", "苏州市吴江区"),
        # 只写县级市名：县级市法院不分区，直接推定（确认单（六）B）
        ("昆山某某花园项目C地块工地", "昆山市"),
        ("常熟", "常熟市"),
        ("苏州昆山开发区某某中路", "昆山市"),
        ("江苏省苏州市昆山开发区某某中路", "昆山市"),
        ("江苏省张家港某某镇", "张家港市"),
        ("昆山市花桥镇某某路", "昆山市"),
        ("湖南省浏阳某某工业园", "浏阳市"),
        # 写明的同名市辖区照常采纳，不改成县级市（#65 评审）
        ("湖南省怀化市洪江区某项目", "怀化市洪江区"),
        # 名单外省份的县级市：连地级市写全的照常推定
        ("浙江省金华市义乌市某某街道", "义乌市"),
    ],
)
def test_derive_court_district(site, expected):
    assert derive_court_district(site) == expected


@pytest.mark.parametrize(
    "site",
    [
        None,
        "",
        "某某二期项目",
        "雨花台区某某二期",
        "某某大厦附近南京市",
        "鼓楼区某路1号",
        # 开发区 / 园区等功能区未必设法院，不推
        "苏州工业园区某某路",
        "苏州高新区某某路",
        "南京江北新区某某路",
        # 三四字城市 / 三字区名省了「市」字：分不清城市边界，不推（#43 复审）
        "乌鲁木齐天山区某路",
        "呼和浩特赛罕区某路",
        "石家庄长安区某路",
        "哈尔滨南岗区某某路",
        "南京雨花台区某某二期",
        # 名单外省份的县级市，没写地级市的不推
        "浙江省义乌市某某街道",
        # 县级市名后面紧跟路 / 街：是别的城市的路名（上海常熟路），不推
        "常熟路某某号",
        "昆山路某某小区",
        # 县级市名开头的复合路名（#65 评审）
        "湖南省长沙市浏阳河大道88号",
        "浏阳河大道88号",
        "洪江区某项目",
    ],
)
def test_derive_court_district_unknown_returns_none(site):
    # 推不出宁可不推（宁缺勿造），交律师填
    assert derive_court_district(site) is None


def test_interest_basis_defaults_to_lpr():
    fields = apply_derived_fields({})
    node = fields["interest_rate_basis"]
    assert node["value"] == LPR_INTEREST_BASIS
    assert "待核实" not in node["src"]


def test_interest_basis_uses_contract_rate():
    # 律师规则：合同约定了甲方逾期付款利率就用约定（标待核实）
    fields = apply_derived_fields(
        {
            "breach_interest_rate_text": {
                "value": "每日万分之五的标准",
                "src": "《合同》",
            }
        }
    )
    node = fields["interest_rate_basis"]
    assert node["value"] == "每日万分之五的标准"
    assert "待核实" in node["src"]


def test_court_district_marked_uncertain():
    fields = apply_derived_fields(
        {
            "project_site": {"value": "江苏省南京市雨花台区某某二期项目", "src": "x"},
            "dispute_clause_text": {"value": "向工程所在地人民法院提起诉讼", "src": "x"},
        }
    )
    node = fields["court_district"]
    assert node["value"] == "南京市雨花台区"
    assert "待核实" in node["src"]


def test_court_district_skipped_when_arbitration():
    fields = apply_derived_fields(
        {
            "project_site": {"value": "江苏省南京市雨花台区", "src": "x"},
            "dispute_clause_text": {"value": "提交南京仲裁委员会仲裁", "src": "x"},
        }
    )
    assert fields["court_district"]["value"] is None
    assert "仲裁" in fields["court_district"]["src"]


def test_rederives_when_dependency_changes():
    fields = apply_derived_fields(
        {
            "project_site": {"value": "江苏省南京市雨花台区", "src": "x"},
            "dispute_clause_text": {"value": "向工程所在地人民法院提起诉讼", "src": "x"},
        }
    )
    fields["project_site"] = {"value": "江苏省南京市鼓楼区", "src": "律师确认修改"}
    apply_derived_fields(fields)
    assert fields["court_district"]["value"] == "南京市鼓楼区"


def test_lawyer_edit_not_overwritten():
    fields = apply_derived_fields(
        {"project_site": {"value": "江苏省南京市雨花台区", "src": "x"}}
    )
    # 审核页编辑：值改写、src 改为「律师人工确认修改」（derived 标记仍在）
    fields["court_district"]["value"] = "南京市中级"
    fields["court_district"]["src"] = "律师人工确认修改"
    fields["interest_rate_basis"] = {
        "value": "每日万分之五的标准",
        "src": "律师确认修改",
    }
    apply_derived_fields(fields)
    assert fields["court_district"]["value"] == "南京市中级"
    assert fields["interest_rate_basis"]["value"] == "每日万分之五的标准"


# ── 律师确认单规则 ────────────────────────────────────────────────────────────
from app.services.derived_fields import derive_plaintiff_name

HQ = "日立电梯（中国）有限公司"


def _f(**kw):
    return {k: {"value": v, "src": "《审批表》"} for k, v in kw.items()}


@pytest.mark.parametrize(
    ("kind", "raw", "expected"),
    [
        ("安装", "集团/营销网络/江苏分公司", (HQ + "江苏分公司", False)),
        ("安装", "集团/营销网\n络/江苏分公司", (HQ + "江苏分公司", False)),  # 表格折行
        ("安装", "集团/营销网络/江苏分公司/南京分公司", (HQ + "江苏分公司", True)),
        ("买卖", "集团/营销网络/江苏分公司", (HQ, False)),
        ("安装", "集团/营销网络", None),
        ("安装", None, None),
    ],
)
def test_derive_plaintiff_name(kind, raw, expected):
    assert derive_plaintiff_name(kind, raw) == expected


def test_plaintiff_name_overrides_llm_but_not_lawyer():
    fields = _f(
        contract_type="安装合同", plaintiff_branch_raw="集团/营销网络/江苏分公司"
    )
    fields["plaintiff_name_final"] = {"value": "江苏分公司", "src": "《审批表》"}
    apply_derived_fields(fields)
    assert fields["plaintiff_name_final"]["value"] == HQ + "江苏分公司"
    fields["plaintiff_name_final"] = {
        "value": "律师改的名称",
        "src": "律师人工确认修改",
    }
    apply_derived_fields(fields)
    assert fields["plaintiff_name_final"]["value"] == "律师改的名称"


def test_plaintiff_phone_fixed():
    fields = apply_derived_fields({})
    assert fields["plaintiff_phone"]["value"] == "0755-83679974"


def test_sale_contract_wording():
    fields = apply_derived_fields(_f(contract_type="买卖合同"))
    assert fields["contract_action"]["value"] == "供货"
    assert fields["price_term"]["value"] == "产品价格"
    assert fields["plaintiff_name_final"]["value"] == HQ
    fields = apply_derived_fields(_f(contract_type="安装合同"))
    assert fields["contract_action"]["value"] == "安装"
    assert fields["price_term"]["value"] == "安装价格"


def test_branch_registry_fills_plaintiff(tmp_path, monkeypatch):
    import json

    from app.services import branch_registry

    path = tmp_path / "branch_info.json"
    path.write_text(
        json.dumps(
            {
                "headquarters": {
                    "name": HQ,
                    "credit_code": "HQCODE",
                    "address": "总部地址",
                },
                "branches": [
                    {
                        "name": "江苏分公司",
                        "credit_code": "JSCODE",
                        "person_in_charge": "王某，总经理",
                        "address": "南京某地址",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(branch_registry, "BRANCH_INFO_PATH", str(path))
    fields = apply_derived_fields(
        _f(contract_type="安装合同", plaintiff_branch_raw="集团/营销网络/江苏分公司")
    )
    assert fields["plaintiff_credit_code"]["value"] == "JSCODE"
    assert fields["plaintiff_person_in_charge"]["value"] == "王某，总经理"
    assert fields["plaintiff_address"]["value"] == "南京某地址"
    assert fields["plaintiff_credit_code"]["src"] == "《原告信息表》"  # 早期格式没有更新日期


def test_branch_registry_missing_file_leaves_blank():
    fields = apply_derived_fields(
        _f(contract_type="安装合同", plaintiff_branch_raw="集团/营销网络/江苏分公司")
    )
    for key in ("plaintiff_credit_code", "plaintiff_person_in_charge", "plaintiff_address"):
        assert fields[key]["value"] is None and "《原告信息表》里没有查到「" in fields[key]["src"]


@pytest.mark.parametrize(
    ("approval", "contract", "acceptance", "expected", "uncertain"),
    [
        (15, 14, 14, 14, False),  # 本案：审批表填错，以验收报告为准
        (14, 14, 13, 13, True),  # 审批表与合同一致、报告不同 → 待核实
        (14, 14, 14, 14, False),
    ],
)
def test_elevator_qty_follows_acceptance(
    approval, contract, acceptance, expected, uncertain
):
    fields = apply_derived_fields(
        _f(
            elevator_qty=approval,
            elevator_qty_by_approval=approval,
            elevator_qty_by_contract=contract,
            elevator_qty_by_acceptance=acceptance,
        )
    )
    node = fields["elevator_qty"]
    assert node["value"] == expected
    assert ("待核实" in node["src"]) is uncertain


def test_elevator_qty_cleared_without_acceptance():
    # 没有验收台数：抽取模型预填的台数（多是签约台数）不能证明已验收，清空待律师确认（#168 复审）
    fields = apply_derived_fields(_f(elevator_qty=15, elevator_qty_by_approval=15))
    assert fields["elevator_qty"]["value"] is None
    assert "待律师确认" in fields["elevator_qty"]["src"]
    # 律师确认过的台数不被清掉
    kept = apply_derived_fields({**_f(elevator_qty_by_approval=15), "elevator_qty": {"value": 15, "src": "律师确认"}})
    assert kept["elevator_qty"]["value"] == 15


def test_elevator_qty_without_any_source_qty_does_not_promise_lawyer_question():
    # 审批表、合同、验收报告都没有台数：qty_check 不暂停（nodes._qty_without_acceptance_pending），
    # 出处不能写「待律师确认」让律师等一个不会出现的问题
    fields = apply_derived_fields(_f(elevator_qty=15))
    node = fields["elevator_qty"]
    assert node["value"] is None
    assert "待律师确认" not in node["src"]
    assert "未数出验收报告台数" in node["src"] and "待补充" in node["src"]


@pytest.mark.parametrize(
    ("dispute", "extra", "text_part", "court"),
    [
        (
            "双方向工程所在地的当地法院提起诉讼",
            {"project_site": "江苏省南京市雨花台区某某二期"},
            "因工程所在地为江苏省南京市雨花台区某某二期，属南京市雨花台区法院辖区",
            "南京市雨花台区",
        ),
        (
            "向原告所在地人民法院起诉",
            {"plaintiff_address": "南京市鼓楼区某路1号"},
            "故原告向南京市鼓楼区人民法院提起诉讼。",
            "南京市鼓楼区",
        ),
        (
            "由甲方所在地人民法院管辖",
            {"defendant_address": "南京市秦淮区某路2号"},
            "故原告向南京市秦淮区人民法院提起诉讼。",
            "南京市秦淮区",
        ),
        (
            "双方可向人民法院提起诉讼",
            {"defendant_address": "南京市秦淮区某路2号"},
            "依据《中华人民共和国民事诉讼法》第二十四条，故原告向南京市秦淮区人民法院提起诉讼。",
            "南京市秦淮区",
        ),
        ("提交南京仲裁委员会仲裁", {}, "故申请人向南京仲裁委员会提请仲裁。", None),
        ("由南京市中级人民法院管辖", {}, "故原告向【待补充】人民法院提起诉讼。", None),
        # 点名的基层法院直接采用（律师新案例：一件山东买卖案）
        (
            "如果无法协商解决，该争议应提交某某市人民法院诉讼。律师费由败诉方承担。",
            {},
            "故原告向某某市人民法院提起诉讼。",
            "某某市",
        ),
        # 动词后带介词 / 修饰语：只取法院名（#80 评审）
        ("争议应提交至某某市人民法院诉讼", {}, "故原告向某某市人民法院提起诉讼。", "某某市"),
        ("向有管辖权的南京市鼓楼区人民法院起诉", {}, "故原告向南京市鼓楼区人民法院提起诉讼。", "南京市鼓楼区"),
        # 边界不可靠（「项目所在地」并非法院名）：仍交律师，不把整段填进法院
        ("提交项目所在地某某市人民法院", {}, "人民法院提起诉讼。", None),
        # 「合同施工安装地人民法院」= 工程所在地（律师新案例：一件山东安装案）
        (
            "若不能协商一致的，应提交合同施工安装地人民法院诉讼。",
            {"project_site": "江苏省苏州市昆山市某某花园项目"},
            "因工程所在地为江苏省苏州市昆山市某某花园项目，属昆山市法院辖区",
            "昆山市",
        ),
        (
            "向安装地人民法院起诉",
            {"project_site": "江苏省苏州市昆山市某某花园项目"},
            "因工程所在地为江苏省苏州市昆山市某某花园项目，属昆山市法院辖区",
            "昆山市",
        ),
        (
            "向施工地人民法院起诉",
            {"project_site": "江苏省苏州市昆山市某某花园项目"},
            "因工程所在地为江苏省苏州市昆山市某某花园项目，属昆山市法院辖区",
            "昆山市",
        ),
        # 仲裁机构只写在合同附录里，争议条款正文没出现「仲裁」（律师新案例：一件安装案）
        (
            "如果在雇主和承包商之间产生任何争端，应按附录所列机构解决。",
            {"arbitration_institution": "某某国际经济贸易仲裁委员会"},
            "故申请人向某某国际经济贸易仲裁委员会提请仲裁。",
            None,
        ),
        # 争议条款写了法院：附录里的仲裁机构不覆盖法院约定
        (
            "向工程所在地人民法院起诉",
            {"arbitration_institution": "某某仲裁委员会", "project_site": "江苏省南京市雨花台区某某二期"},
            "故原告向南京市雨花台区人民法院提起诉讼。",
            "南京市雨花台区",
        ),
    ],
)
def test_jurisdiction_modes(dispute, extra, text_part, court):
    fields = apply_derived_fields(_f(dispute_clause_text=dispute, **extra))
    assert fields["court_district"]["value"] == court
    text = fields["jurisdiction_text"]["value"]
    if text_part is None:
        assert text is None
    else:
        assert text_part in text
        assert "待核实" in fields["jurisdiction_text"]["src"]


@pytest.mark.parametrize(
    ("ratio", "expected", "uncertain"),
    [
        ("无", "100%", False),
        ("5%", "100%", True),  # 有质保金：等律师在断点选定
        (None, "100%", True),
    ],
)
def test_payable_ratio_default(ratio, expected, uncertain):
    fields = _f(retention_ratio=ratio)
    apply_derived_fields(fields)
    node = fields["payable_ratio"]
    assert node["value"] == expected
    assert ("待核实" in node["src"]) is uncertain


@pytest.mark.parametrize(
    ("ratio", "clause", "options"),
    [
        ("5%", "质保金为合同总价的5%", {"100%": "含全部质保金", "95%": "不含质保金"}),
        ("5%", "质保期满一年支付2%，满二年支付3%",
         {"100%": "含全部质保金", "97%": "只含第 1 期质保金", "95%": "不含质保金"}),
        ("5%", None, {"100%": "含全部质保金", "95%": "不含质保金"}),
        ("5%", "质保期满一年支付2%", {"100%": "含全部质保金", "95%": "不含质保金"}),  # 分期对不上总比例 → 按一期
    ],
)
def test_payable_ratio_options(ratio, clause, options):
    from app.services.derived_fields import payable_ratio_options

    got = payable_ratio_options(_f(retention_ratio=ratio, retention_clause_text=clause))
    assert list(got.items()) == list(options.items())  # 比例大的在前


def test_lpr_wording_one_year():
    fields = apply_derived_fields({})
    assert (
        fields["interest_rate_basis"]["value"]
        == "全国银行间同业拆借中心公布的一年期贷款市场报价利率"
    )


@pytest.mark.parametrize(
    ("clause", "handover", "expected"),
    [
        # 确认单（五）第 6 题：合同约定移交物业才写物业，否则移交被告
        ("验收合格、完整移交并办理完工程结算手续后支付", None, "已全部移交被告并办理结算"),
        ("验收合格后30日内支付至100%", None, "已全部移交被告"),
        (None, None, "已全部移交被告"),
        ("验收合格后30日内支付至100%", "验收合格后乙方将电梯移交甲方指定的物业单位", "已全部移交物业"),
        ("验收合格并移交物业公司后支付95%，结算后付清", None, "已全部移交物业并办理结算"),
    ],
)
def test_handover_text(clause, handover, expected):
    fields = apply_derived_fields(_f(payment_clause_text=clause, handover_clause_text=handover))
    assert fields["handover_text"]["value"] == expected


def test_plaintiff_follows_contract_party_b_when_different():
    fields = _f(
        contract_type="安装合同",
        plaintiff_branch_raw="集团/营销网络/湖南分公司/郴州分公司",
        contract_party_b="日立电梯（中国）有限公司湖南分公司",
    )
    apply_derived_fields(fields)
    node = fields["plaintiff_name_final"]
    assert node["value"] == HQ + "湖南分公司"
    assert "以合同盖章页乙方为准" in node["src"]

    fields = _f(
        contract_type="安装合同",
        plaintiff_branch_raw="集团/营销网络/湖南分公司",
        contract_party_b="日立电梯（中国）有限公司郴州分公司",
    )
    apply_derived_fields(fields)
    node = fields["plaintiff_name_final"]
    # 确认单（五）第 1 题：安装合同一律以合同乙方为准，审批表只作参考，不再标待核实
    assert node["value"] == HQ + "郴州分公司"
    assert "以合同盖章页乙方为准" in node["src"] and "仅作参考" in node["src"]
    assert "待核实" not in node["src"]


def test_plaintiff_rep_label():
    assert (
        apply_derived_fields(_f(contract_type="买卖合同"))["plaintiff_rep_label"][
            "value"
        ]
        == "法定代表人"
    )
    assert (
        apply_derived_fields(_f(contract_type="安装合同"))["plaintiff_rep_label"][
            "value"
        ]
        == "负责人"
    )


def test_qty_slots_contract_and_acceptance():
    fields = apply_derived_fields(
        _f(
            elevator_qty_by_approval=15,
            elevator_qty_by_contract=15,
            elevator_qty_by_acceptance=14,
            elevator_qty_vge=1,
        )
    )
    assert fields["elevator_qty_contract"]["value"] == 15
    assert fields["elevator_qty"]["value"] == 14
    assert "家用电梯" in fields["elevator_qty"]["src"]
    assert "待核实" in fields["elevator_qty"]["src"]  # 差额是家用电梯也提醒律师核实
    # 合同没识别到：约定台数暂取审批表并标待核实
    fields = apply_derived_fields(
        _f(elevator_qty_by_approval=15, elevator_qty_by_acceptance=15)
    )
    assert fields["elevator_qty_contract"]["value"] == 15
    assert "待核实" in fields["elevator_qty_contract"]["src"]


def test_document_kind_and_addressee():
    fields = apply_derived_fields(_f(dispute_clause_text="提交南京仲裁委员会仲裁"))
    assert fields["document_kind"]["value"] == "仲裁申请书"
    assert fields["addressee"]["value"] == "南京仲裁委员会"
    fields = apply_derived_fields(
        _f(
            dispute_clause_text="向工程所在地法院起诉",
            project_site="江苏省南京市雨花台区某项目",
        )
    )
    assert fields["document_kind"]["value"] == "民事起诉状"
    assert fields["addressee"]["value"] == "南京市雨花台区人民法院"


# 合同里的「5%」是乙方另开的银行质保保函，不是从合同款扣留的质保金（新案卷核对）
_GUARANTEE_CLAUSE = (
    "办理结算完成后25个工作日内，甲方向乙方支付至安装结算金额的100%，同时乙方向甲方开具"
    "安装结算金额5%，有效期至质保期（两年）满的银行质保保函作为对乙方保修期内安装服务的担保"
)


@pytest.mark.parametrize(
    ("clause", "guarantee"),
    [
        (_GUARANTEE_CLAUSE, True),
        ("预留合同金额5%的质保金，质保期满后无息返还", False),
        # 否定保函 / 保函只是付款前提：合同款里仍有质保金，要问律师（#43 复审）
        ("本合同不采用银行保函，质保金为合同价款5%，质保期满后支付", False),
        ("剩余5%质保金待乙方提交银行保函后支付", False),
        # 只出现「保函」二字、没写乙方开具：拿不准，按质保金处理
        ("质保期内以银行保函担保", False),
        # 既扣留质保金、又可用保函替换：仍按质保金问律师
        ("预留5%质保金，乙方可提供银行保函替换，质保期满后返还", False),
        # 以下三例各只命中一项排除条件：否定保函 / 保函只是付款前提 / 现金质保写法（扣留）
        ("乙方无需另行开具银行质保保函", False),
        ("乙方提交合同总价5%的银行保函后，甲方付清余款", False),
        ("乙方向甲方开具银行保函，甲方同时扣留5%作为保证", False),
        (None, False),
    ],
)
def test_retention_is_guarantee(clause, guarantee):
    from app.services.derived_fields import retention_is_guarantee

    fields = _f(retention_ratio="5%", retention_clause_text=clause)
    assert retention_is_guarantee(fields) is guarantee


def test_guarantee_only_pays_to_full_contract():
    fields = apply_derived_fields(
        _f(retention_ratio="5%", retention_clause_text=_GUARANTEE_CLAUSE)
    )
    node = fields["payable_ratio"]
    assert node["value"] == "100%"
    assert "保函" in node["src"] and "待核实" in node["src"]


def test_retention_node_skips_guarantee_only():
    import asyncio

    from app.agent.nodes import retention_node

    state = {"extracted_fields": _f(retention_ratio="5%", retention_clause_text=_GUARANTEE_CLAUSE)}
    # 不进 interrupt（在图外调用 interrupt 会抛错）：直接返回、不改字段
    assert asyncio.run(retention_node(state)) == {}


# ── 质保金断点律师留空（用户决定 2026-12-09）：宁缺勿造，断点输入框写明「留空表示该字段缺失」 ──
def _retention_case(**extra):
    """虚构：合同质保金 5%，审批表未付款 10 万（含未付质保金 5 万），付款条款未读到（断点照常暂停）。"""
    fields = {
        "total_amount": {"value": "1,000,000.00", "src": "《虚构审批表》"},
        "paid_amount": {"value": "900,000.00", "src": "《虚构审批表》"},
        "unpaid_amount": {"value": "100,000.00", "src": "《虚构审批表》未付款金额"},
        "retention_unpaid_amount": {"value": "50,000.00", "src": "《虚构审批表》"},
        "retention_ratio": {"value": "5%", "src": "《虚构合同》第8条"},
        "retention_clause_text": {"value": "质保金为合同总价的5%，质保期满后无息返还", "src": "《虚构合同》第8条"},
        "acceptance_latest_date": {"value": "2020年1月10日", "src": "《虚构验收报告》"},
        "warranty_period": {"value": "24个月", "src": "《虚构合同》第9条 质保期自验收合格之日起24个月"},
    }
    fields.update(extra)
    return fields


def _answer_retention(monkeypatch, fields, answer):
    """跑质保金断点，律师按 answer 作答；返回 (断点后的字段, 断点问过的问题)。"""
    import asyncio

    from app.agent import nodes

    asked = []

    def fake_interrupt(payload):
        asked.append(payload)
        return answer

    monkeypatch.setattr(nodes, "interrupt", fake_interrupt)
    out = asyncio.run(nodes.retention_node({"extracted_fields": fields}))
    return out.get("extracted_fields", fields), asked


@pytest.mark.parametrize("blank", ["", None, "  "])
def test_blank_retention_answer_leaves_ratio_pending(monkeypatch, blank):
    fields, asked = _answer_retention(monkeypatch, _retention_case(), {"payable_ratio": blank})
    assert len(asked) == 1  # 断点确实问过
    node = fields["payable_ratio"]
    assert node["value"] is None
    assert node["src"].startswith("律师") and "暂不确定" in node["src"] and "待补充" in node["src"]
    # 派生规则不再兜底填 100%，出处保留「律师留空」
    derived = apply_derived_fields(fields)["payable_ratio"]
    assert derived["value"] is None and derived["src"] == node["src"]
    # 律师已作答（留空）：断点重跑时不再追问
    _, asked_again = _answer_retention(monkeypatch, fields, {"payable_ratio": "95%"})
    assert asked_again == []


@pytest.mark.parametrize("decisions", [{}, None, {"other_field": "x"}])
def test_retention_resume_without_ratio_key_leaves_field_untouched(monkeypatch, decisions):
    # 恢复请求里根本没有 payable_ratio 键（重复提交、两个标签页各提交一次）≠ 律师留空：不记，断点照常再问
    fields, asked = _answer_retention(monkeypatch, _retention_case(), decisions)
    assert len(asked) == 1
    assert "payable_ratio" not in fields
    _, asked_again = _answer_retention(monkeypatch, fields, {"payable_ratio": "95%"})
    assert len(asked_again) == 1


def test_blank_retention_answer_complaint_writes_pending(monkeypatch):
    # 质保期已届满（2020-01-10 验收 + 24 个月）：诉请金额照审批表未付款，应付金额 = 已付 + 欠款，不出现编造的比例
    from datetime import date

    from app.services import derived_fields
    from app.services.complaint_renderer import render_complaint

    monkeypatch.setattr(derived_fields, "_today", lambda: date(2026, 12, 9))
    fields, _ = _answer_retention(monkeypatch, _retention_case(), {"payable_ratio": ""})
    text = render_complaint(fields)
    assert "支付至【待补充】合同款¥1000000元" in text  # 应付金额 = 已付 90 万 + 欠款 10 万
    assert "支付至100%" not in text  # 不按「有质保金」兜底填支付至 100%
    assert "已经届满" not in text
    fields = apply_derived_fields(fields)
    assert fields["claim_amount"]["value"] == "100000"  # 审批表未付款全额
    assert "全额起诉" in fields["claim_amount"]["src"]
    assert fields["payable_amount"]["value"] == "1000000"
    assert fields["payable_ratio"]["value"] is None
    # 质保期句按「支付至比例未定」交律师补写，不断言已届满（不绑定这句的具体写法：整句留空或届满处留【待补充】都可）
    sentence = fields["warranty_expiry_sentence"]
    assert "支付至比例未定" in sentence["src"]
    assert "已经届满" not in (sentence["value"] or "")


def test_blank_retention_answer_before_warranty_expiry_uses_unpaid_minus_retention(monkeypatch):
    # 质保期未届满：比例缺失时诉请金额走「未付款 − 未付质保金」，标待核实；应付金额随之按已付 + 欠款
    from datetime import date

    from app.services import derived_fields

    monkeypatch.setattr(derived_fields, "_today", lambda: date(2021, 6, 1))
    fields, _ = _answer_retention(monkeypatch, _retention_case(), {"payable_ratio": ""})
    fields = apply_derived_fields(fields)
    assert fields["payable_ratio"]["value"] is None
    claim = fields["claim_amount"]
    assert claim["value"] == "50000"
    assert "未付质保金 50000" in claim["src"] and "待核实" in claim["src"]
    assert fields["payable_amount"]["value"] == "950000"
    assert "100%" not in fields["payable_amount"]["src"]


def test_lawyer_chosen_retention_ratio_unchanged(monkeypatch):
    fields, asked = _answer_retention(monkeypatch, _retention_case(), {"payable_ratio": "95%"})
    assert len(asked) == 1
    assert fields["payable_ratio"] == {"value": "95%", "src": "律师确认"}
    assert apply_derived_fields(fields)["payable_ratio"]["value"] == "95%"


def test_no_retention_does_not_ask_and_pays_full(monkeypatch):
    raw = _retention_case(
        retention_ratio={"value": "0%", "src": "《虚构合同》第8条"},
        retention_unpaid_amount={"value": "0", "src": "《虚构审批表》"},
    )
    fields, asked = _answer_retention(monkeypatch, raw, {"payable_ratio": ""})
    assert asked == [] and "payable_ratio" not in fields
    node = apply_derived_fields(fields)["payable_ratio"]
    assert node["value"] == "100%" and node["src"] == "合同无质保金"


# 被告住所地管辖、工商登记住址还没填：法院留空，不拿审批表买方地址 / 合同甲方地址推断（确认单（九）第 2 题选 C）
@pytest.mark.parametrize(
    "dispute",
    [
        {"value": "协商不成，任何一方可依法向甲方所在地的人民法院起诉", "src": "《合同.pdf》第10条"},  # 约定被告所在地
        {"value": "协商不成，依法向人民法院起诉", "src": "《合同.pdf》第10条"},  # 未约定地点
    ],
)
def test_defendant_seat_court_left_blank_without_registered_address(dispute):
    from app.services.complaint_renderer import render_complaint

    fields = _f(defendant_address_ref="湖南省邵阳市邵东市某某街道某路1号")
    fields["dispute_clause_text"] = dispute
    out = apply_derived_fields(fields)
    court = out["court_district"]
    assert court["value"] is None
    assert "工商登记" in court["src"] and "确认单（九）第 2 题" in court["src"]
    jurisdiction = out["jurisdiction_text"]["value"]
    assert "邵东市" not in jurisdiction and "推断" not in jurisdiction
    assert jurisdiction.endswith("故原告向【待补充】人民法院提起诉讼。")
    assert out["addressee"]["value"] == "【待补充】人民法院"
    assert "邵东市" not in render_complaint(fields)


def test_no_dispute_clause_court_left_blank_without_registered_address():
    from app.services.derived_fields import DISPUTE_ABSENT_NOTE

    fields = _f(defendant_address_ref="广州市海珠区某某路1号", project_site="上海市杨浦区某某路1号")
    fields["dispute_clause_text"] = {"value": None, "src": f"《合同.pdf》{DISPUTE_ABSENT_NOTE}"}
    out = apply_derived_fields(fields)
    assert out["court_district"]["value"] is None
    jurisdiction = out["jurisdiction_text"]["value"]
    assert "第二十四条" in jurisdiction and "广州市海珠区" not in jurisdiction


def test_defendant_seat_court_inferred_once_registered_address_filled():
    # 律师填了工商登记住址后再推断法院（确认单（九）第 2 题）
    fields = _f(
        dispute_clause_text="协商不成，任何一方可依法向甲方所在地的人民法院起诉",
        defendant_address_ref="湖南省长沙市长沙县某某路1号",
    )
    fields["defendant_address"] = {"value": "湖南省浏阳市某某镇某某路1号", "src": "律师人工确认修改"}
    out = apply_derived_fields(fields)
    assert out["court_district"]["value"] == "浏阳市"
    assert out["jurisdiction_text"]["value"].endswith("故原告向浏阳市人民法院提起诉讼。")


def test_defendant_seat_court_prefers_registered_address():
    fields = apply_derived_fields(
        _f(
            dispute_clause_text="向甲方所在地的人民法院起诉",
            defendant_address="江苏省南京市鼓楼区某路1号",
            defendant_address_ref="湖南省邵阳市邵东市某某街道某路1号",
        )
    )
    assert fields["court_district"]["value"] == "南京市鼓楼区"
    assert "推断" not in fields["jurisdiction_text"]["value"]


@pytest.mark.parametrize(
    ("clause", "rate", "cap"),
    [
        (
            ("甲方未按规定的时间和金额支付安装费的，按未付款金额每天万分之二的比例向乙方支付"
            "逾期付款违约金。甲方逾期付款违约金最高不超过安装费总额的 10%。"),
            "每日万分之二的标准",
            "，最高不超过安装费总额的10%",
        ),
        ("甲方逾期付款的，按每日万分之五支付违约金", "每日万分之五的标准", ""),
    ],
)
def test_penalty_cap(clause, rate, cap):
    fields = apply_derived_fields(
        _f(breach_clause_text=clause, breach_interest_rate_text=rate)
    )
    assert fields["penalty_cap"]["value"] == cap


def test_penalty_cap_rendered_in_claim():
    from app.services.complaint_renderer import render_complaint

    clause = "甲方逾期付款违约金按每天万分之二计，最高不超过安装费总额的10%"
    text = render_complaint(
        _f(breach_clause_text=clause, breach_interest_rate_text="每日万分之二的标准", unpaid_amount="1000")
    )
    # 上限照合同写在括号末尾（来源待核实，前面带核实标记）
    assert "计至实际付清之日止⚠️ 待核实：，最高不超过安装费总额的10%）" in text
    # 无上限时括号照旧闭合，不留占位符或【待补充】
    plain = render_complaint(_f(unpaid_amount="1000"))
    assert "计至实际付清之日止）" in plain and "penalty_cap" not in plain


@pytest.mark.parametrize(
    ("clause", "cap"),
    [
        # 金额千分位逗号不截断（半角 / 全角）
        ("甲方逾期付款的，按每日万分之五支付违约金，最高不超过人民币10,000元。", "，最高不超过人民币10,000元"),
        ("甲方逾期付款的，按每日万分之五支付违约金，最高不超过人民币10，000元，另行", "，最高不超过人民币10，000元"),
        # 普通逗号仍断句
        ("按每日万分之五支付违约金，最高不超过合同总价的5%，并赔偿损失", "，最高不超过合同总价的5%"),
        # 分不清上限写到哪：不输出截断金额，留【待补充】
        ("按每日万分之五支付违约金，最高不超过1,5", None),
    ],
)
def test_penalty_cap_thousands_separator(clause, cap):
    fields = apply_derived_fields(
        _f(breach_clause_text=clause, breach_interest_rate_text="每日万分之五的标准")
    )
    assert fields["penalty_cap"]["value"] == cap


# #405：条款原文里的上限只取甲方逾期付款部分的，「每日」「累计」等限定照写。虚构条款，甲方费率都是「每日按欠款的万分之五」
_CAP_RATE = "每日按欠款的万分之五"
_BUYER = f"甲方逾期付款的，{_CAP_RATE}支付违约金"
_SELLER = "乙方逾期交货的，每日按合同总价的千分之一支付违约金，最高不超过合同总价的5%"


def _cap(clause, rate=_CAP_RATE, **kw):
    return apply_derived_fields(_f(breach_clause_text=clause, breach_interest_rate_text=rate, **kw))["penalty_cap"]


@pytest.mark.parametrize(
    ("limit", "cap"),
    [
        ("，每日最高不超过1000元", "每日最高不超过1000元"),
        ("，累计不超过合同总价的5%", "累计不超过合同总价的5%"),
        ("，违约金总额不超过合同总价的5%", "总额不超过合同总价的5%"),
        ("，但累计不超过100,000元", "累计不超过100,000元"),
        ("，违约金总额以合同总价的5%为限", "总额以合同总价的5%为限"),
        ("（累计不超过合同总价（含税）的5%）", "累计不超过合同总价（含税）的5%"),
        ("。上述违约金的总额不超过合同总价的5%", "总额不超过合同总价的5%"),
        ("，每日不超过1000元，累计不超过合同总价的5%", "每日不超过1000元，累计不超过合同总价的5%"),
        # 金额 / 比例后面的括注一并照写
        ("，累计不超过50,000元（大写：伍万元整）", "累计不超过50,000元（大写：伍万元整）"),
        ("（累计不超过合同总价的5%（即50,000元））", "累计不超过合同总价的5%（即50,000元）"),
        ("，最高不超过合同总价的百分之五（5%）", "最高不超过合同总价的百分之五（5%）"),
        ("，最高不超过合同总价的5%（百分之五）", "最高不超过合同总价的5%（百分之五）"),
        ("，最高不超过人民币伍万元整（¥50,000元）", "最高不超过人民币伍万元整（¥50,000元）"),
        ("，每日不超过壹仟元", "每日不超过壹仟元"),
        ("，违约金累计总额不超过合同总价的5%", "累计总额不超过合同总价的5%"),
        ("，每日最高不超过1000元，累计最高不超过合同总价的5%", "每日最高不超过1000元，累计最高不超过合同总价的5%"),
        ("，违约金金额最高不超过50,000元整", "最高不超过50,000元整"),
        # 限额后面写的不影响它归谁
        ("，最高不超过合同总价5%，如造成乙方损失的，还应赔偿损失", "最高不超过合同总价5%"),
    ],
)
def test_issue_405_limit_wording_kept(limit, cap):
    node = _cap(f"{_BUYER}{limit}。")
    assert node["value"] == f"，{cap}" and "待核实" in node["src"]


@pytest.mark.parametrize("limit", [
    "每日违约金不超过1000元", "以合同总价的5%封顶", "累计不超过1,5万元", "任何一方的赔偿总额不超过合同总价的20%",
    # 括注里另有比例或条件，不是同一个数的另一种写法
    "最高不超过合同总价的5%（分期付款的为3%）", "最高不超过50,000元（分期付款的为30,000元）", "最高不超过伍万元（分期付款的为30,000元）",
    # 没写数字、说法不认得：也不能说成没识别到上限
    "不得超过欠款", "不超过应付总额", "以欠款的十分之一为限", "违约金最高限额为合同总价的5%", "累计不得高于合同总价的5%", "当期违约金不超过1000元",
    "违约金总额控制在合同总价的5%以内", "合同总价的5%封顶", "最高不超过伍万元或合同总价的5%", "最高不超过按合同总价5%计算的金额",
])
def test_issue_405_unclear_limit_left_to_lawyer(limit):
    # 有上限、但取不干净：留【待补充】，不丢「每日」、不悄悄不写
    assert _cap(f"{_BUYER}，{limit}。")["value"] is None
    # 费率与限额连写、中间没有逗号
    assert _cap(f"{_BUYER}{limit}。")["value"] is None


@pytest.mark.parametrize(
    ("clause", "cap"),
    [
        # 只写甲方逾期的整句：取；只写乙方违约的：不取
        (f"{_SELLER}；{_BUYER}，最高不超过欠款的3%。", "，最高不超过欠款的3%"),
        (f"{_BUYER}，累计不超过欠款的3%；{_SELLER}。", "，累计不超过欠款的3%"),
        (f"{_SELLER}；{_BUYER}。", ""),
        (f"{_BUYER}；{_SELLER}。", ""),
        (f"乙方逾期交货的，{_CAP_RATE}支付违约金，最高不超过合同总价的5%；{_BUYER}，最高不超过欠款的3%。", "，最高不超过欠款的3%"),
        (f"乙方每逾期一日按货款的万分之五向甲方支付违约金，最高不超过合同总价的5%；{_BUYER}，最高不超过欠款的3%。", "，最高不超过欠款的3%"),
        (f"{_SELLER}；任何一方逾期付款的，{_CAP_RATE}支付违约金，最高不超过欠款的3%。", "，最高不超过欠款的3%"),
        (f"甲方逾期付款的，乙方有权{_CAP_RATE}收取违约金，最高不超过欠款的3%。", "，最高不超过欠款的3%"),
        (f"甲方逾期付款的，乙方可{_CAP_RATE}收取违约金，最高不超过欠款的3%。", "，最高不超过欠款的3%"),
        # 没写哪一方、前面没有乙方约定：取
        (f"{_BUYER}。上述违约金累计不超过欠款的3%。", "，累计不超过欠款的3%"),
        (f"9.2 {_BUYER}。9.3 上述违约金累计不超过欠款的3%。", "，累计不超过欠款的3%"),
        # 以下分不清是谁的，留【待补充】。同一句里两方都有
        (f"{_BUYER}，{_SELLER}。", None),
        (f"{_SELLER}，{_BUYER}，累计不超过欠款的3%。", None),
        (f"{_BUYER}，乙方逾期交货的，每日按千分之一支付违约金，违约金最高均不超过合同总价的5%。", None),
        (f"{_BUYER}，乙方质量不合格的，每次扣款1000元，累计不超过合同总价的3%。", None),
        # 没写哪一方，前面有乙方约定，或说的是交货
        (f"{_BUYER}；乙方逾期交货的，每日按千分之一支付违约金。上述违约金累计不超过合同总价的5%。", None),
        (f"{_BUYER}；逾期交货的，每日按千分之一支付违约金，累计不超过合同总价的3%。", None),
        # 甲方有不止一句写限额
        (f"甲方延期提货的，每日支付仓储费100元，最高不超过5000元；{_BUYER}，最高不超过欠款的3%。", None),
        # 写了乙方，但违约的是甲方，或说的是乙方收款
        ("甲方未与乙方办理结算的，每日按万分之五支付违约金，累计不超过合同总价的5%。", None),
        (f"甲方未与乙方结清的，{_CAP_RATE}支付违约金，最高不超过欠款的3%。", None),
        ("乙方未收到货款的，每日按万分之五计收违约金，最高不超过合同总价的3%。", None),
        ("乙方未收到款项的，每日按万分之五计收违约金，最高不超过合同总价的3%。", None),
    ],
)
def test_issue_405_only_buyer_sentence(clause, cap):
    assert _cap(clause)["value"] == cap


@pytest.mark.parametrize(
    "other",
    [
        # 没写哪一方的交付、安装、质量、工期
        "逾期交付的，每日按合同总价的千分之一支付违约金，累计不超过合同总价的5%",
        "逾期完成安装调试的，违约金累计不超过合同总价的5%",
        "质量不符合约定的，违约金总额不超过合同总价的5%",
        "工期延误违约金最高不超过合同总价的5%",
        "工期每延误一日，扣合同总价的千分之一，最高不超过合同总价的5%",
        "逾期交付，每日按合同总价的千分之一支付违约金，累计不超过合同总价的5%",
        "安装方逾期完工，违约金累计不超过合同总价的5%",
        "逾期交货的，每日按逾期金额的千分之一支付违约金，累计不超过合同总价的5%",
        "逾期交货的，从未付货款中扣除合同总价的千分之一，累计不超过合同总价的5%",
        "逾期交货的，按应付未付货款的千分之一每日扣款，累计不超过合同总价的5%",
        "逾期交货的违约金从货款中扣除，累计不超过合同总价的5%",
        "拖欠农民工工资的，每次扣款10000元，累计不超过合同总价的5%",
        "未按约定支付农民工工资的，每次扣款10000元，累计不超过合同总价的5%",
        "逾期退还预付款的，每日支付违约金500元，最高不超过预付款的5%",
        "安装中发生安全事故，每次扣罚10000元，累计不超过合同总价的5%",
        # 甲方的其他违约
        "甲方未按约定提供安装条件的，每日支付违约金500元，累计不超过合同总价的3%",
        "甲方未按第2款约定提供场地的，每日支付违约金500元，累计不超过合同总价的3%",
        "甲方逾期提货的，每逾期一日按合同价款的千分之一支付违约金，累计不超过合同总价的3%",
        "甲方未按时提货应支付违约金，最高不超过合同总价的3%",
        "甲方逾期提货的，每日按未付货款的万分之五支付违约金，累计不超过合同总价的3%",
        "逾期交货按未付货款的千分之一支付违约金，累计不超过合同总价的3%",
        "甲方延期开工的，每延期一日支付误工费800元，累计不超过合同总价的3%",
        "甲方逾期验收应支付乙方5000元，最高不超过合同总价的3%",
        "甲方逾期验收每日支付乙方500元，最高不超过合同总价的3%",
        "甲方逾期提货应支付仓储费，最高不超过合同总价的3%",
        "甲方逾期提货每日支付仓储费200元，最高不超过合同总价的3%",
        "甲方未按约定提货并支付保管费的，每日支付违约金500元，累计不超过合同总价的3%",
        "甲方未履行本合同条款要求的义务的，违约金累计不超过合同总价的3%",
        "任何一方未履行保密义务的，违约金最高不超过100000元",
    ],
)
def test_issue_405_other_breach_limit_never_written(other):
    # 分不清或不是逾期付款的限额：写在前、写在后、同一句里都留【待补充】
    for clause in (f"{other}；{_BUYER}。", f"{_BUYER}。{other}。", f"{_BUYER}，{other}。"):
        assert _cap(clause)["value"] is None


@pytest.mark.parametrize(
    "breach",
    [
        # 没有按时付钱：按什么计都认得
        "甲方未按本合同约定的时间和金额支付合同款的，每日按合同总价", "甲方未在收到发票后30日内付款的，每日按合同总价",
        "甲方拖欠乙方安装费的，每日按合同总价", "甲方未按期付清余款的，每日按合同总价", "甲方未按约定付款的，每逾期一日，按合同总价",
        "甲方在付款期限届满后仍未付款的，每日按合同总价", "逾期付款的，每日按合同总价", "甲方不能按期付款的，每日按合同总价", "甲方逾期支付安装费的，每日按合同总价", "甲方未支付乙方货款的，每日按合同总价",
        # 按欠付的钱计
        "甲方应按时付款，每逾期一日按欠款", "甲方每逾期一日，应按应付未付金额", "甲方每逾期一日，按逾期金额",
    ],
)
def test_issue_405_late_payment_wording(breach):
    # 逾期付款的常见写法都认得；乙方那句写「甲方有权扣除」，仍是乙方的，不取
    seller = "乙方逾期交货的，甲方有权每日扣除合同总价的千分之一，最高不超过合同总价的5%"
    assert _cap(f"{seller}；{breach}的万分之五支付违约金，累计不超过欠款的3%。")["value"] == "，累计不超过欠款的3%"


def test_issue_405_limit_only_in_rate_when_lpr_used():
    # 没有条款原文，或原文没带限额：先按 LPR 写的，照抄抽出的费率自带的限额
    rate = "每迟付一日按欠款的1%，累计最高不超过合同总价的5%"
    for clause in (None, "甲方逾期付款的，每迟付一日按欠款的1%支付违约金。"):
        assert _cap(clause, rate)["value"] == "，累计最高不超过合同总价的5%"


def test_issue_405_general_clause_keeps_cap():
    clause = "任何一方逾期履行的，每日按逾期金额的万分之五向对方支付违约金，累计不超过合同总价的5%。"
    assert _cap(clause, "每日按逾期金额的万分之五")["value"] == "，累计不超过合同总价的5%"


@pytest.mark.parametrize(
    "other",
    [
        "逾期不超过30日的，不计违约金", "付款期限不超过一年", "日均不超过3台", "付款最晚不超过安装完成之日起6个月",
        "逾期不超过约定宽限期的除外", "催告不超过三次", "电梯载重不超过1000公斤",
    ],
)
def test_issue_405_deadline_or_quantity_is_not_cap(other):
    # 守护用例：期限、数量不是上限，也不能让确实写了的上限变成【待补充】
    assert _cap(f"{_BUYER}；{other}。")["value"] == ""
    assert _cap(f"{other}。{_BUYER}，最高不超过合同总价的5%。")["value"] == "，最高不超过合同总价的5%"


@pytest.mark.parametrize(
    ("clause_limit", "rate_limit", "cap"),
    [
        ("，累计不超过合同总价的5%", "，累计不超过合同总价的5%", ""),
        ("（以合同总价的5%为限）", "（以合同总价的5%为限）", ""),
        # 费率里只带了一个：另一个补上，不重复
        ("，每日不超过1000元，累计不超过合同总价的5%", "，每日不超过1000元", "，累计不超过合同总价的5%"),
        ("，每日最高不超过1000元，累计不超过合同总价的5%", "，每日最高不超过1000元", "，累计不超过合同总价的5%"),
        # 费率与原文写法不同，分不清是不是同一个：留【待补充】，不写重也不悄悄漏
        ("，累计不超过合同总价的5%", "，累计不超过总价5%", None),
    ],
)
def test_issue_405_limit_in_rate_not_repeated(clause_limit, rate_limit, cap):
    clause = f"甲方逾期付款的，{_CAP_RATE}{clause_limit}支付违约金。"
    assert _cap(clause, f"{_CAP_RATE}{rate_limit}")["value"] == cap


def test_issue_405_second_limit_kept_when_rate_and_clause_differ():
    # 条款里费率与限额之间隔着「支付违约金」，抽出的费率只带了第一个：第二个不能悄悄漏
    clause = f"{_BUYER}，每日不超过1000元，累计最高不超过合同总价的5%。"
    assert _cap(clause, f"{_CAP_RATE}，每日不超过1000元")["value"] == "，累计最高不超过合同总价的5%"
    # 律师改过的计算标准带着自己的限额：以律师为准
    fields = apply_derived_fields(_f(breach_clause_text=clause, breach_interest_rate_text=_CAP_RATE))
    fields["interest_rate_basis"].update(value=f"{_CAP_RATE}，累计不超过合同总价的3%", src="律师人工确认修改")
    assert apply_derived_fields(fields)["penalty_cap"]["value"] == ""
    fields["breach_clause_text"]["value"] = f"逾期交付的，违约金累计不超过合同总价的5%；{clause}"  # 原文分不清也一样
    assert apply_derived_fields(fields)["penalty_cap"]["value"] == ""


@pytest.mark.parametrize(
    ("limit", "cap"),
    [
        ("，累计不超过欠款的3%", "，累计不超过欠款的3%"),
        ("，累计最高不超过合同总价的百分之五（5%）", "，累计最高不超过合同总价的百分之五（5%）"),
        ("", ""),
    ],
)
@pytest.mark.parametrize("rate", ["每迟付一日按欠款的1%", None])
def test_issue_405_lpr_fallback_takes_buyer_cap(limit, cap, rate):
    # 先按 LPR 写的，同样只取甲方部分的
    fields = _f(
        breach_clause_text=f"{_SELLER}；甲方逾期付款的，每迟付一日按欠款的1%支付违约金{limit}。", breach_interest_rate_text=rate
    )
    derived = apply_derived_fields(fields)
    assert derived["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert derived["penalty_cap"]["value"] == cap


@pytest.mark.parametrize(
    ("limit", "shown"),
    [("，每日最高不超过1000元", "⚠️ 待核实：，每日最高不超过1000元"), ("", ""), ("，累计不超过1,5万元", "，上限为【待补充】")],
)
def test_issue_405_cap_rendered(limit, shown):
    from app.services.complaint_renderer import render_complaint

    text = render_complaint(
        _f(breach_clause_text=f"{_SELLER}；{_BUYER}{limit}。", breach_interest_rate_text=_CAP_RATE, unpaid_amount="45000")
    )
    assert text.count(f"{_CAP_RATE}计至实际付清之日止{shown}）") == 2


# 按「每日万分之 X」计、有上限：合同写「违约金」就写违约金，写「逾期付款利息 / 利息」就写逾期付款利息
# （确认单（八）第 4 题）；上限照合同写比例（第 3 题），合同里包住上限的括号不带进起诉状
@pytest.mark.parametrize(
    ("clause", "rate", "term", "cap"),
    [
        (
            ("买方逾期付款，应向对方支付违约金，迟延履行违约金以逾期部分价款总额每日万分之一计算。"
            "违约金最高不超过合同总价的 10%。"),
            "以逾期部分价款总额每日万分之一的标准",
            "违约金",
            "，最高不超过合同总价的10%",
        ),
        (
            ("甲方逾期支付货款的，甲方按每天万分之三的利率向乙方支付逾期付款利息(但逾期付款利息累积最高不超过合同总价的3%)；"
            "如甲方逾期达三个月或以上的，乙方有权解除合同。"),
            "日万分之三的利率",
            "逾期付款利息",
            "，累积最高不超过合同总价的3%",
        ),
        (
            "甲方逾期付款的，按每日万分之二支付利息（最高不超过合同总价的5%）。",
            "每日万分之二",
            "逾期付款利息",
            "，最高不超过合同总价的5%",
        ),
        (
            "甲方逾期付款的，按每日万分之二支付违约金，最高不超过合同总价（含税）的10%。",
            "每日万分之二",
            "违约金",
            "，最高不超过合同总价（含税）的10%",  # 上限自身成对的括号保留
        ),
    ],
)
def test_daily_rate_term_follows_contract_wording(clause, rate, term, cap):
    fields = apply_derived_fields(_f(breach_clause_text=clause, breach_interest_rate_text=rate))
    assert fields["interest_term"]["value"] == term
    assert fields["penalty_cap"]["value"] == cap


def test_elevator_qty_keeps_ocr_warning_from_scanned_reports():
    from app.services.complaint_renderer import render_complaint

    fields = _f(elevator_qty_by_approval="2", elevator_qty_by_contract="2")
    fields["elevator_qty_by_acceptance"] = {
        "value": 2,
        "src": "《验收报告.pdf》等：扫描报告按首页计数 2 份，共 2 台（OCR识别，请核实）",
        "channel": "ocr",
    }
    out = apply_derived_fields(fields)
    assert out["elevator_qty"]["channel"] == "ocr"
    assert "OCR" in out["elevator_qty"]["src"]
    # 起诉状里验收台数带待核实标记，不是直接写「2台电梯」
    assert "⚠️ 待核实：2台电梯均于" in render_complaint(fields)


@pytest.mark.parametrize(
    "clause",
    ["本合同不采用银行保函，质保金为合同价款5%，质保期满后支付", "剩余5%质保金待乙方提交银行保函后支付"],
)
def test_cash_retention_with_guarantee_wording_still_asks_lawyer(clause):
    import asyncio

    from app.agent import nodes

    fields = apply_derived_fields(_f(retention_ratio="5%", retention_clause_text=clause))
    assert "保函" not in fields["payable_ratio"]["src"]
    asked = []

    def fake_interrupt(payload):
        asked.append(payload)
        return {}

    orig = nodes.interrupt
    nodes.interrupt = fake_interrupt
    try:
        asyncio.run(nodes.retention_node({"extracted_fields": fields}))
    finally:
        nodes.interrupt = orig
    assert asked and asked[0]["pending"]["field_keys"] == ["payable_ratio"]


# 约定合同签订地法院：按合同盖章页「合同签订地」推断法院（新案卷核对，买卖合同）
_SIGN_DISPUTE = "因本合同或本合同相关事项发生的纠纷，应向本合同签订地有管辖权人民法院依法裁决。"


@pytest.mark.parametrize(
    ("place", "court", "text"),
    [
        (
            "河北省保定市莲池区朝阳南大街1号",
            "保定市莲池区",
            "合同签订地为河北省保定市莲池区朝阳南大街1号，故原告向保定市莲池区人民法院提起诉讼。",
        ),
        # 签订地没写区县：法院留待补充
        ("某某项目部", None, "合同签订地为某某项目部，故原告向【待补充】人民法院提起诉讼。"),
        # 没抽到签订地
        (None, None, "合同签订地为【待补充】，故原告向【待补充】人民法院提起诉讼。"),
    ],
)
def test_sign_place_jurisdiction(place, court, text):
    fields = apply_derived_fields(_f(dispute_clause_text=_SIGN_DISPUTE, contract_sign_place=place))
    assert fields["court_district"]["value"] == court
    assert fields["jurisdiction_text"]["value"] == text
    assert "待核实" in fields["jurisdiction_text"]["src"] or court is None


# 合同按同期贷款利率计付（确认单（七）第 1 题选 A）：不论叫违约金还是利息，写逾期付款利息、
# 利率统一写一年期 LPR、不引用违约条款；有上浮 / 倍数的交律师。虚构条款
_PENALTY_LOAN = "甲方延期支付任何一笔合同价款，均应按照金融机构公布的同期同档次贷款利率计算向乙方支付违约金。"


@pytest.mark.parametrize(
    ("rate", "clause"),
    [
        ("金融机构公布的同期同档次贷款利率的标准", _PENALTY_LOAN),  # 叫违约金，按贷款利率计
        ("中国人民银行同期贷款利率", "甲方逾期付款的，按中国人民银行同期贷款利率支付利息。"),
        (None, _PENALTY_LOAN),  # 利率没单独抽出来，看条款原文
        # LPR 改革前的叫法：基准利率、基础利率（#404）
        ("中国人民银行同期同类贷款基准利率", "甲方逾期付款的，按中国人民银行同期同类贷款基准利率支付违约金。"),
        ("同期贷款基准利率", "甲方逾期付款的，按同期贷款基准利率支付利息。"),
        (None, "甲方逾期付款的，按全国银行间同业拆借中心公布的贷款基础利率支付违约金。"),
        # 「节点」「时点」「地点」不是加几个点
        (None, "甲方未按任何一个付款节点付款的，按同期贷款基准利率支付违约金，两个节点均逾期的分别计算，以付款时点的利率为准，交货地点为甲方工地。"),
        # 说的是付多少货款、装几台，不是利率加减多少
        (None, "甲方逾期支付一半货款的，按同期贷款利率支付加装两台电梯款的利息，外币统一折算为人民币。"),
    ],
)
def test_loan_rate_clause_becomes_lpr_interest(rate, clause):
    fields = apply_derived_fields(_f(breach_interest_rate_text=rate, breach_clause_text=clause))
    assert fields["interest_term"]["value"] == "逾期付款利息"
    assert fields["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert fields["breach_clause_sentence"]["value"] == ""  # 不引用违约条款
    assert fields["penalty_cap"]["value"] == ""
    assert "确认单（七）第 1 题" in fields["interest_rate_basis"]["src"]
    assert not is_lump_sum_penalty(fields)  # 原来被当成一次性违约金


@pytest.mark.parametrize("word", ["违约金", "利息"])
@pytest.mark.parametrize("rate", ["中国人民银行同期同类贷款基准利率", "贷款基础利率", None])
def test_benchmark_loan_rate_needs_check_and_keeps_cap(rate, word):
    # 基准 / 基础利率比照贷款利率写 LPR，律师没明确（#404）：标待核实，没认出的加成不悄悄写错；约定的上限照写
    clause = f"甲方逾期付款的，按{rate or '同期同类贷款基准利率'}支付{word}，另加三成，最高不超过合同总价10%。"
    fields = apply_derived_fields(_f(breach_interest_rate_text=rate, breach_clause_text=clause))
    assert fields["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert "待核实：请按条款原文核对计付标准" in fields["interest_rate_basis"]["src"]
    assert fields["penalty_cap"]["value"] == "，最高不超过合同总价10%"


@pytest.mark.parametrize("word", ["违约金", "利息"])
@pytest.mark.parametrize("rate", ["同期同类贷款基准利率", "同期贷款利率"])
@pytest.mark.parametrize("amount", ["50000元", "伍万元"])
def test_loan_rate_notes_extra_penalty(rate, word, amount):
    # 按贷款利率写利息，甲方另付的固定金额违约金不写进诉请，出处要提示律师
    clause = f"甲方逾期付款的，按{rate}支付{word}，违约金总额最高不超过80000元；逾期超过90日的，甲方另支付违约金{amount}。"
    fields = apply_derived_fields(_f(breach_interest_rate_text=rate, breach_clause_text=clause))
    for key in ("interest_term", "breach_clause_sentence"):
        assert f"合同另约定了违约金（「甲方另支付违约金{amount}」），系统未写入诉请" in fields[key]["src"]
    # 只有按贷款利率计的违约金与上限、或乙方付的违约金：不提示
    clause = clause.replace("甲方另支付", "乙方应支付")
    assert "违约金（「" not in apply_derived_fields(_f(breach_clause_text=clause))["interest_term"]["src"]


@pytest.mark.parametrize("rate", ["同期同类贷款基准利率", "同期贷款利率"])
@pytest.mark.parametrize(
    ("edited", "term", "basis", "amount"),
    [("每日万分之五", "违约金", "每日万分之五", None), ("5000元", "违约金", None, 5000), ("LPR", "逾期付款利息", LPR_INTEREST_BASIS, None)],
)
def test_lawyer_edited_rate_wins_over_loan_rate_in_clause(rate, edited, term, basis, amount):
    # 律师在审核页改了违约利率：按律师填的写，不被条款里的贷款利率盖掉
    fields = _f(breach_clause_text=f"甲方逾期付款的，按{rate}支付违约金。")
    fields["breach_interest_rate_text"] = {"value": edited, "src": "律师人工确认修改"}
    apply_derived_fields(fields)
    assert fields["interest_term"]["value"] == term
    if basis:
        assert fields["interest_rate_basis"]["value"] == basis
    if amount:
        assert fields["penalty_amount"]["value"] == amount


@pytest.mark.parametrize("edited", ["每日万分之五", "5000元"])
@pytest.mark.parametrize(
    "other",
    ["乙方逾期交货的，支付违约金5000元", "逾期超过90日的，甲方另支付违约金50000元", "逾期超过90日的，甲方另按每日万分之二支付违约金"],
)
def test_lawyer_edited_rate_marks_unsure_term(edited, other):
    # 律师改过的费率在条款里找不到，条款里利息、违约金两种叫法都有：判断不了叫哪个，叫法标待核实
    def term(clause):
        fields = _f(breach_clause_text=clause)
        fields["breach_interest_rate_text"] = {"value": edited, "src": "律师人工确认修改"}
        return apply_derived_fields(fields)["interest_term"]

    node = term(f"甲方逾期付款的，按同期贷款利率支付利息；{other}。")
    assert node["value"] == "违约金" and "请按条款原文核对叫法，待核实" in node["src"]
    assert "待核实" not in term(f"甲方逾期付款的，按同期贷款利率支付违约金；{other}。")["src"]


@pytest.mark.parametrize("edited", ["同期贷款利率", "同期同类贷款基准利率", "LPR", "1.5倍", "上浮30%"])
def test_lawyer_edited_loan_rate_still_checks_clause_adjustment(edited):
    # 律师填的仍是贷款利率或只写加成、条款另写着倍数：照旧交律师，不悄悄写成一年期 LPR，也不当成一次性违约金
    fields = _f(breach_clause_text="甲方逾期付款的，按同期贷款利率的1.5倍支付违约金。")
    fields["breach_interest_rate_text"] = {"value": edited, "src": "律师人工确认修改"}
    assert apply_derived_fields(fields)["interest_rate_basis"]["value"] is None


def test_loan_rate_keeps_clause_source_and_ignores_separate_cap():
    # 出处带上实际采用的条款位置（#169 评审）；「最高不超过合同总价的10%」是另一句的上限，不是利率加成
    clause_src = "《安装合同》第8页第11.4条"
    fields = apply_derived_fields(
        {"breach_clause_text": {"value": "甲方逾期付款的，按同期贷款利率支付违约金，最高不超过合同总价的10%。", "src": clause_src}}
    )
    assert fields["interest_term"]["value"] == "逾期付款利息"
    assert fields["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    for key in ("interest_term", "interest_rate_basis", "breach_clause_sentence"):
        assert clause_src in fields[key]["src"]
    # 律师明确过的贷款利率不标待核实（贷款基准 / 基础利率才标，见上）
    assert "待核实" not in fields["interest_rate_basis"]["src"]


@pytest.mark.parametrize(
    ("rate", "clause"),
    [
        (None, "甲方逾期付款的，按同期贷款利率的1.5倍向乙方支付违约金。"),
        (None, "甲方逾期付款的，按银行同期贷款利率上浮30%向乙方支付违约金。"),
        # 利率摘录省掉了倍数、条款原文保留：仍按加成处理，不套 LPR（#169 评审）
        ("同期贷款利率", "甲方逾期付款的，按同期贷款利率的1.5倍向乙方支付违约金。"),
        # 逗号隔开的仍是同一个计算标准（#169 复审）
        (None, "甲方逾期付款的，按同期贷款利率，上浮30%计算违约金。"),
        # 基准利率的加成、不带百分号的加成（#404）
        (None, "甲方逾期付款的，按中国人民银行同期同类贷款基准利率上浮30%支付违约金。"),
        ("同期贷款基准利率", "甲方逾期付款的，按同期贷款基准利率加3个百分点支付违约金。"),
        (None, "甲方逾期付款的，按同期贷款利率加两个点支付违约金。"),
        (None, "甲方逾期付款的，按贷款基础利率加50个基点支付违约金。"),
        (None, "甲方逾期付款的，按同期同类贷款基准利率加50基点支付违约金。"),
        (None, "甲方逾期付款的，按同期贷款利率的基础上再加三成支付违约金。"),
        (None, "甲方逾期付款的，按同期贷款利率，加三成计算违约金。"),
        (None, "甲方逾期付款的，按同期贷款利率下浮一成支付违约金。"),
        # 比率是乙方违约那句的：系统分不清，照旧交律师（#457）
        ("同期贷款利率", "甲方逾期付款的，按同期贷款利率支付违约金，乙方逾期交货的，每日按合同总价的万分之三支付违约金。"),
        # 比率是甲方自己的费率：提示不能让律师以为该改写利息（PR #470 评审）
        ("每日万分之五", "甲方逾期付款的，每日按欠款的万分之五支付违约金，且不低于同期贷款利率。"),
    ],
)
def test_adjusted_loan_rate_left_to_lawyer(rate, clause):
    fields = apply_derived_fields(_f(breach_interest_rate_text=rate, breach_clause_text=clause))
    assert fields["interest_term"]["value"] == "违约金"  # 加成的仍按条款原称谓
    assert fields["interest_rate_basis"]["value"] is None  # 不直接套用 LPR
    # 分不清是不是加成：不断言合同约定了加成，叫法标待核实（#457）
    basis_src, term_src = fields["interest_rate_basis"]["src"], fields["interest_term"]["src"]
    assert "是贷款利率的加成、甲方自己的费率，还是乙方违约的标准" in basis_src and "不直接套用 LPR" in basis_src
    assert "；若甲方是直接按贷款利率计付、" in term_src and "应写逾期付款利息，请律师核对，待核实" in term_src
    assert not is_lump_sum_penalty(fields)


@pytest.mark.parametrize(("word", "term"), [("违约金", "违约金"), ("利息", "逾期付款利息")])
@pytest.mark.parametrize(
    "rate",
    [
        "同期贷款利率的1.5倍",
        "中国人民银行同期同类贷款基准利率上浮30%",
        "同期银行贷款基准利率上浮50%的标准",
        "同期同类贷款基准利率加30%",
        "同期同类贷款利率加3个百分点",
        "同期同类贷款基准利率加50基点",
        "同期贷款利率减2百分点",
        "同期同类贷款基准利率加三成",
        "同期贷款利率增加一半",
        "贷款市场报价利率（LPR）减半",
        "同期同类贷款基准利率的一半",
        "同期贷款利率的七成",
        "同期贷款利率打八折",
        "同期贷款利率翻一番",
        "一年期LPR+50",
        "一年期LPR+50BP",
        "一年期LPR加50bp",
        "同期贷款利率加50个基本点",
        "贷款市场报价利率加５０ＢＰ",
    ],
)
def test_adjusted_loan_rate_in_extracted_rate_is_certain(rate, word, term):
    # 抽出的利率原文自己写着加成：照说合同约定了加成，叫法不标待核实（#457）；约定利息的同样留给律师，不照抄费率
    fields = apply_derived_fields(_f(breach_interest_rate_text=rate, breach_clause_text=f"甲方逾期付款的，按{rate}支付{word}。"))
    assert fields["interest_term"]["value"] == term and "待核实" not in fields["interest_term"]["src"]
    assert fields["interest_rate_basis"]["value"] is None
    assert "合同约定在贷款利率上另有调整" in fields["interest_rate_basis"]["src"]


def test_non_loan_penalty_rate_unchanged():
    fields = apply_derived_fields(
        _f(breach_interest_rate_text="每日万分之五", breach_clause_text="甲方逾期付款的，每日按欠款的万分之五支付违约金。")
    )
    assert fields["interest_term"]["value"] == "违约金"
    assert fields["interest_rate_basis"]["value"] == "每日万分之五"


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，按同期贷款利率支付违约金（最高不超过合同总价10%）。",  # 括号里的上限（#169 复审）
        "甲方逾期付款的，按同期贷款基准利率支付违约金，最高不超过合同总价10%。",
        "甲方逾期付款的，按同期贷款利率支付违约金，违约金总额以拖延付款金额的2%为限。",
        "甲方逾期付款的，按同期贷款利率支付违约金，最高为合同总价的百分之五。",
    ],
)
def test_loan_rate_cap_is_not_adjustment(clause):
    fields = apply_derived_fields(_f(breach_interest_rate_text=None, breach_clause_text=clause))
    assert fields["interest_term"]["value"] == "逾期付款利息"
    assert fields["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS


def test_contract_qty_derived_node_keeps_anchor_literal():
    # 「约定原告负责安装 N 台」沿用合同台数的出处：命中片段与是否字面命中成对带上（#252），
    # 以后给派生字段定位时不会被当成升级前没有记的字段
    base = {"value": 3, "src": "《虚构合同.pdf》第2页", "page": 2, "anchor": "3台", "channel": "text"}
    for literal in (True, False):
        node = elevator_qty_contract_field({"elevator_qty_by_contract": {**base, "anchor_literal": literal}})
        assert node["anchor"] == "3台" and node["anchor_literal"] is literal


# ── 按周计的违约金费率（#282，确认单（七）第 2 题选 C）────────────────────────
# 「每延误一（1）周……延误部分合同金额的万分之二，最高不得超过……万分之二」：与按日 / 月 / 年计的一样按合同费率写，
# 上限照写在括号末尾（确认单（八）第 3 题），不当成一次性违约金留【待补充】。虚构条款。
_WEEKLY_CLAUSE = (
    "9.2 除不可抗力原因外，甲方未能按本合同规定支付款项，甲方应向乙方支付逾期违约金，其支付方法是："
    "每延误一（1）周（不足一周的按一周计），违约金为延误部分合同金额的万分之二。"
    "此违约金最高不得超过延误部分合同金额的万分之二。"
)
_WEEKLY_RATE = "每延误一（1）周（不足一周的按一周计），按延误部分合同金额的万分之二的标准"


def _weekly(**kw):
    return _f(
        breach_clause_text=_WEEKLY_CLAUSE,
        breach_interest_rate_text=_WEEKLY_RATE,
        breach_interest_clause_location="第九条第9.2条",
        unpaid_amount="45000",
        **kw,
    )


def test_weekly_rate_penalty_uses_contract_rate_and_cap():
    fields = apply_derived_fields(_weekly())
    assert not is_lump_sum_penalty(fields)
    assert fields["interest_term"]["value"] == "违约金"
    basis = fields["interest_rate_basis"]
    assert basis["value"] == _WEEKLY_RATE and "待核实" in basis["src"]
    assert fields["penalty_cap"]["value"] == "，最高不得超过延误部分合同金额的万分之二"
    assert "待核实" in fields["penalty_cap"]["src"]
    assert "penalty_amount" not in fields  # 不是一次性违约金，不派生金额


def test_weekly_rate_penalty_rendered_with_rate_and_cap():
    from app.services.complaint_renderer import render_complaint

    text = render_complaint(_weekly())
    assert "支付违约金（以¥45000元为基数，自起诉之日起，按照⚠️ 待核实：" + _WEEKLY_RATE in text
    assert "计至实际付清之日止⚠️ 待核实：，最高不得超过延误部分合同金额的万分之二）" in text
    assert "违约金【待补充】" not in text


@pytest.mark.parametrize(
    "rate",
    [
        "每延误一周按延误部分合同金额的万分之二",
        "每逾期一周按应付未付款的千分之一",
        "按周万分之五",
        "每周按欠款的0.1%",
        "每延误一星期按延误部分合同金额的万分之二",
        "按欠款0.1%/周",
    ],
)
def test_weekly_period_counts_as_periodic_rate(rate):
    fields = _f(breach_clause_text=f"甲方逾期付款的，{rate}支付违约金。", breach_interest_rate_text=rate)
    assert not is_lump_sum_penalty(fields)
    assert apply_derived_fields(fields)["interest_rate_basis"]["value"] == rate


def test_one_week_trigger_without_rate_period_still_lump_sum():
    # 「逾期超过一周的，支付合同总价5%的违约金」：一周只是触发期限，没有按周计的标准，仍是一次性违约金
    clause = "甲方逾期付款超过一周的，应向乙方支付合同总价5%的违约金。"
    assert is_lump_sum_penalty(_f(breach_clause_text=clause, breach_interest_rate_text="合同总价5%"))


@pytest.mark.parametrize(
    "clause",
    [
        "双方应按周期结算，甲方并应支付合同总价5%的违约金。",
        "甲方逾期付款的，每个周期结束后支付合同总价5%的违约金。",
    ],
)
def test_cycle_wording_is_not_weekly_period(clause):
    # 「周期」「周年」「周转」不是按周计：没有其他计算周期时仍是一次性违约金
    assert is_lump_sum_penalty(_f(breach_clause_text=clause, breach_interest_rate_text="合同总价5%"))


@pytest.mark.parametrize(
    ("location", "clause", "quoted"),
    [
        # 原文开头的条号与「依据合同第9.2条约定，」重复：去掉
        ("第九条第9.2条", "9.2 除不可抗力原因外，甲方应向乙方支付违约金", "除不可抗力原因外，被告应向原告支付违约金"),
        ("第9.2条", "9．2、甲方逾期付款的，按每日万分之五支付违约金", "被告逾期付款的，按每日万分之五支付违约金"),
        ("第十一条", "第十一条 甲方逾期付款的，按每日万分之五支付违约金", "被告逾期付款的，按每日万分之五支付违约金"),
        # 开头是别的号、子项或期限：只去掉与位置相同的前缀，其余照抄
        ("第9.2条", "9.21 甲方逾期付款的，按每日万分之五支付违约金", "9.21 被告逾期付款的，按每日万分之五支付违约金"),
        ("第9条", "9.2 甲方逾期付款的，按每日万分之五支付违约金", "9.2 被告逾期付款的，按每日万分之五支付违约金"),
        ("第5条", "5日内甲方未付款的，按每日万分之五支付违约金", "5日内被告未付款的，按每日万分之五支付违约金"),
        # 数字与单位之间隔了空格：仍是期限 / 金额 / 比例 / 倍数，不当条号删
        ("第9条", "9 日内甲方未付款的，按每日万分之五支付违约金", "9 日内被告未付款的，按每日万分之五支付违约金"),
        ("第9.2条", "9.2 万元违约金由甲方承担", "9.2 万元违约金由被告承担"),
        ("第10条", "10 日内甲方未付款的，按每日万分之五支付违约金", "10 日内被告未付款的，按每日万分之五支付违约金"),
        ("第9条", "9 %的违约金由甲方按日计付", "9 %的违约金由被告按日计付"),
        ("第9条", "9 倍于同期利息的违约金由甲方承担", "9 倍于同期利息的违约金由被告承担"),
        # 条号后隔空格（半角 / 全角）接正文：仍去掉
        ("第9.2条", "9.2 除不可抗力原因外，甲方应支付违约金", "除不可抗力原因外，被告应支付违约金"),
        ("第9条", "9 甲方逾期付款的，按每日万分之五支付违约金", "被告逾期付款的，按每日万分之五支付违约金"),
        ("第9条", "9　甲方逾期付款的，按每日万分之五支付违约金", "被告逾期付款的，按每日万分之五支付违约金"),
    ],
)
def test_breach_clause_sentence_drops_repeated_clause_no(location, clause, quoted):
    from app.services.derived_fields import breach_clause_sentence_field

    fields = _f(
        breach_clause_text=clause,
        breach_interest_rate_text="每日万分之五的标准",
        breach_interest_clause_location=location,
    )
    sentence = breach_clause_sentence_field(fields)["value"]
    assert sentence == f"依据合同{finest_clause_no(location)}约定，{quoted}。"


# ── 条号去重的用例矩阵（PR #286 第 2 轮评审）：只在条款常见开头词前去掉，宁可重复写条号也不删原文 ──
# 应原样保留（去掉就是篡改原文）
_STRIP_KEEP = [
    # 单位、数量、期限
    ("第9条", "9 工作日内付清"),
    ("第9.2条", "9.2工作日内"),
    ("第9.2条", "9.2亿元违约金"),
    ("第9.2条", "9.2 美元"),
    ("第9条", "9 名人员"),
    ("第9.2条", "9.2 条件成就时，甲方"),
    ("第9条", "9 条件"),
    ("第9条", "9 日内甲方未付款的"),
    ("第9.2条", "9.2 万元违约金由甲方承担"),
    ("第10条", "10 日内甲方未付款的"),
    ("第9条", "9 %的违约金由甲方按日计付"),
    ("第9条", "9 倍于同期利息的违约金由甲方承担"),
    ("第5条", "5日内甲方未付款的"),
    ("第9.2条", "9.2 期满未付款的，甲方应支付违约金"),
    ("第9条", "9 年度结算后甲方逾期付款的"),
    # 别的号、子项
    ("第9.2条", "9.21 甲方逾期付款的"),
    ("第9条", "9.2 甲方逾期付款的"),
    ("第9.2条", "9.2.1 甲方逾期付款的"),
    # OCR 在小数点后插空格、数量词、编号列举、时刻
    ("第9条", "9. 5万元违约金由甲方承担"),  # OCR 在小数点后插空格：9.5万 → 5万
    ("第9条", "9 自然日内甲方未付款的"),
    ("第9条", "9 （九）日内甲方未付款的"),
    ("第9条", "9 个工作日内甲方未付款的"),
    ("第9.2条", "9.2 米以上部分的安装费"),
    ("第9.2条", "9.2m以上部分安装费"),
    ("第9.2条", "9.2 吨货物款"),
    ("第9.2条", "9.2 成的款项"),
    ("第9条", "9 部电梯的安装款甲方逾期支付的"),
    ("第9条", "9 层以上安装费甲方逾期支付的"),
    ("第9条", "9 套设备款甲方逾期支付的"),
    ("第9条", "9 份"),
    ("第9条", "9 条电缆"),
    ("第9条", "9条例"),
    ("第9条", "9、10两个月的进度款甲方逾期支付的"),
    ("第9条", "9：00前甲方未付款的"),
    # 开头词名单里的字接在数字后是数量、期限（PR #286 第 3 轮评审）
    ("第9条", "9 当日内甲方未付款的"),
    ("第9条", "9 在建工程的安装款甲方逾期支付的"),
    ("第9.2条", "9.2 每平方米安装费甲方逾期支付的"),
    ("第9条", "9 如数支付后甲方仍逾期的"),
    ("第9条", "9 因素"),
    # 「第X条」前缀后面是正文、不是条文起始
    ("第9.2条", "第9.2条款约定的期限届满后甲方逾期付款的"),
    ("第9条", "第9条约定的款项甲方逾期支付的"),
    ("第十一条", "第十一条约定的款项甲方逾期支付的"),
    ("第9.2条", "第9.2条规定的付款期限届满，甲方仍未付款的"),
    # 位置不是单一条号
    ("第11.3条及第2条", "11.3 甲方逾期付款的"),
    ("【待补充】", "9.2 甲方逾期付款的"),
]

# 应去掉条号
_STRIP_DROP = [
    ("第9.2条", "9.2 除不可抗力原因外，甲方应支付违约金", "除不可抗力原因外，甲方应支付违约金"),
    ("第9.2条", "9.2除不可抗力原因外，甲方应支付违约金", "除不可抗力原因外，甲方应支付违约金"),
    ("第9.2条", "9.2　甲方逾期付款的", "甲方逾期付款的"),
    ("第9.2条", "9．2、甲方逾期付款的", "甲方逾期付款的"),
    ("第9.2条", "9.2、甲方逾期付款的", "甲方逾期付款的"),
    ("第9.2条", "9.2. 甲方逾期付款的", "甲方逾期付款的"),
    ("第9.2条", "9.2：甲方逾期付款的", "甲方逾期付款的"),
    ("第9.2条", "9.2条 甲方逾期付款的", "甲方逾期付款的"),
    ("第9.2条", "9.2条甲方逾期付款的", "甲方逾期付款的"),
    ("第9条", "9 甲方逾期付款的", "甲方逾期付款的"),
    ("第9条", "9　甲方逾期付款的", "甲方逾期付款的"),
    ("第9条", "9. 甲方逾期付款的", "甲方逾期付款的"),
    ("第9条", "9.甲方逾期付款的", "甲方逾期付款的"),
    ("第9.2条", "第9.2条 甲方逾期付款的", "甲方逾期付款的"),
    ("第9.2条", "第9.2条：甲方逾期付款的", "甲方逾期付款的"),
    ("第十一条", "第十一条 甲方逾期付款的", "甲方逾期付款的"),
    ("第十一条", "第十一条　违约责任：甲方逾期付款的", "违约责任：甲方逾期付款的"),
    ("第9.2条", "9.2 如甲方逾期付款", "如甲方逾期付款"),
    ("第9.2条", "9.2 若甲方逾期付款", "若甲方逾期付款"),
    ("第9.2条", "9.2 因甲方原因逾期付款", "因甲方原因逾期付款"),
    ("第9.2条", "9.2 买方逾期付款的", "买方逾期付款的"),
    ("第9.2条", "9.2 发包人逾期付款的", "发包人逾期付款的"),
    ("第9.2条", "9.2 在合同履行过程中，甲方逾期付款的", "在合同履行过程中，甲方逾期付款的"),
    ("第9.2条", "9.2 每逾期一日，甲方应支付违约金", "每逾期一日，甲方应支付违约金"),
    ("第9.2条", "9.2 逾期付款的，甲方应支付违约金", "逾期付款的，甲方应支付违约金"),
    ("第9.2条", "9.2 违约金为合同总价的5%", "违约金为合同总价的5%"),
    ("第9.2条", "9.2 任何一方违约的", "任何一方违约的"),
    ("第9.2条", "9.2 本合同生效后，甲方逾期付款的", "本合同生效后，甲方逾期付款的"),
]

# 开头词不在名单里：允许保留条号（重复写一遍），但不能删掉条号以外的原文
_STRIP_TOLERATED_DUP = [
    ("第9.2条", "9.2 （1）甲方逾期付款的"),
    ("第9.2条", "9.2 “甲方”逾期付款的"),
    ("第9.2条", "9.2 付款逾期的，甲方应支付违约金"),
    ("第9.2条", "9.2 合同生效后，甲方逾期付款的"),
]


@pytest.mark.parametrize(("location", "text"), _STRIP_KEEP)
def test_strip_clause_no_keeps_original(location, text):
    assert _strip_repeated_clause_no(text, location) == (text, "")


@pytest.mark.parametrize(("location", "text", "rest"), _STRIP_DROP)
def test_strip_clause_no_drops_repeated_number(location, text, rest):
    out, dropped = _strip_repeated_clause_no(text, location)
    assert out == rest
    # 报出去掉的条号本身：不带分隔符和空白，且就是原文开头那一段
    assert dropped and dropped == dropped.strip(" \u3000\n\t、.．:：")
    assert text.lstrip().startswith(dropped)


@pytest.mark.parametrize(("location", "text"), _STRIP_TOLERATED_DUP)
def test_strip_clause_no_never_deletes_other_text(location, text):
    out, dropped = _strip_repeated_clause_no(text, location)
    assert (out, dropped) == (text, "") or (
        dropped == "9.2"
        and text.endswith(out)
        and re.fullmatch(r"\s*9\.2[\s、.．:：]*", text[: len(text) - len(out)])
    )


@pytest.mark.parametrize(
    "text", ["9.2\n甲方逾期付款的，按每日万分之五支付违约金", "9.2\r\n甲方逾期付款的，按每日万分之五支付违约金"]
)
def test_breach_clause_sentence_src_has_no_newline_from_clause_text(text):
    # 条号后面是换行（PDF 抽取常见）：出处只写条号本身，不把换行带进审核页
    from app.services.derived_fields import breach_clause_sentence_field

    fields = _f(
        breach_clause_text=text,
        breach_interest_rate_text="每日万分之五的标准",
        breach_interest_clause_location="第9.2条",
    )
    out = breach_clause_sentence_field(fields)
    assert out["value"].startswith("依据合同第9.2条约定，被告逾期付款的")
    assert "（原文开头「9.2」与引用条款号重复，未重复写）" in out["src"]
    assert "\n" not in out["src"] and "\r" not in out["src"]


def test_breach_clause_sentence_notes_dropped_clause_no():
    # 去掉了原文开头的条号：出处写明，与照抄的原文区分开；没去掉时不写
    from app.services.derived_fields import breach_clause_sentence_field

    fields = _f(
        breach_clause_text="9.2 除不可抗力原因外，甲方逾期付款的，按每日万分之五支付违约金",
        breach_interest_rate_text="每日万分之五的标准",
        breach_interest_clause_location="第九条第9.2条",
    )
    node = breach_clause_sentence_field(fields)
    assert node["value"].startswith("依据合同第9.2条约定，除不可抗力原因外，被告逾期付款的")
    assert "（原文开头「9.2」与引用条款号重复，未重复写）" in node["src"]
    fields["breach_clause_text"]["value"] = "9 工作日内甲方未付款的，按每日万分之五支付违约金"
    fields["breach_interest_clause_location"]["value"] = "第9条"
    node = breach_clause_sentence_field(fields)
    assert "9 工作日内被告未付款的" in node["value"] and "未重复写" not in node["src"]


@pytest.mark.parametrize("rate", ["按星期按欠款的0.1%", "按星期计万分之二"])
def test_by_week_wording_is_periodic_rate(rate):
    fields = _f(breach_clause_text=f"甲方逾期付款的，{rate}支付违约金。", breach_interest_rate_text=rate)
    assert not is_lump_sum_penalty(fields)
    assert apply_derived_fields(fields)["interest_rate_basis"]["value"] == rate


def test_by_cycle_settlement_still_lump_sum():
    clause = "双方按周期结算，甲方逾期付款的，应支付合同总价5%的违约金。"
    assert is_lump_sum_penalty(_f(breach_clause_text=clause, breach_interest_rate_text="合同总价5%"))


@pytest.mark.parametrize(
    "clause",
    [
        "双方按周五对账，甲方逾期付款的，应支付合同总价5%的违约金。",
        "双方按星期五对账，甲方逾期付款的，应支付合同总价5%的违约金。",
        "双方每周五对账，甲方逾期付款的，应支付合同总价5%的违约金。",
        "乙方每星期一报送进度，甲方逾期付款的，应支付合同总价5%的违约金。",
        "乙方周末不施工，甲方逾期付款的，应支付合同总价5%的违约金。",
    ],
)
def test_weekday_wording_is_not_weekly_period(clause):
    # 「周五」「星期五」是星期几、「周末」是休息日，不是按周计：没有其他计算周期时仍是一次性违约金
    assert is_lump_sum_penalty(_f(breach_clause_text=clause, breach_interest_rate_text="合同总价5%"))


@pytest.mark.parametrize("rate", ["按周按欠款的0.1%", "按星期按欠款的0.1%", "每周按欠款的万分之五"])
def test_weekday_guard_keeps_weekly_rate(rate):
    # 「周」后面不是星期几：仍是按周计的违约金
    fields = _f(breach_clause_text=f"甲方逾期付款的，{rate}支付违约金。", breach_interest_rate_text=rate)
    assert not is_lump_sum_penalty(fields)


@pytest.mark.parametrize(("text", "periodic"), [("每周五百元", True), ("每周五千元", True), ("每周五对账", False)])
def test_weekday_guard_tells_amount_from_weekday(text, periodic):
    # 「每周五百元」的「五百」是金额、仍按周计；「每周五对账」是星期五
    from app.services.derived_fields import _PERIOD_RE

    assert bool(_PERIOD_RE.search(text)) is periodic


# ── 按期计付的写法与同一分句（#293）────────────────────────────────────────────
# 「每 + 任意数量 + 日 / 周 / 月 / 年」、动词「逾期 / 延误 / 拖欠 / 满 / 超过」都是计算周期；费率与周期须在同一分句
# （「每逾期一日，按欠款的……」这种周期领起、费率在下一分句的也算）；写着「每……日 / 周 / 月 / 年」却认不出的，
# 不按一次性违约金算金额：写的是比率的先按一年期 LPR 写、标待核实，固定金额留【待补充】交律师。虚构条款
def _period_case(clause: str, rate: str | None = None) -> dict:
    fields = _f(
        breach_clause_text=clause,
        breach_interest_clause_location="第9.2条",
        total_amount="100000",
        paid_amount="55000",
        unpaid_amount="45000",
    )
    if rate:
        fields["breach_interest_rate_text"] = {"value": rate, "src": "《审批表》"}
    return fields


@pytest.mark.parametrize("lead", ["每逾期两周", "每逾期十日", "每满一周", "每拖欠一周"])
def test_issue_293_period_wordings_are_not_lump_sum(lead):
    # issue 表格四种写法：原来当一次性违约金算出 45000 × 1% = 450 元
    fields = _period_case(f"甲方逾期付款的，{lead}，按欠款的1%向乙方支付违约金。", rate="欠款的1%")
    assert not is_lump_sum_penalty(fields)
    derived = apply_derived_fields(fields)
    assert "penalty_amount" not in derived  # 不算一次性金额


@pytest.mark.parametrize("lead", ["每逾期两周", "每逾期十日", "每满一周", "每拖欠一周", "每延误一（1）周"])
def test_issue_293_period_wordings_keep_contract_rate(lead):
    # 抽出的费率带着周期：按期计付，照写费率（待核实）
    rate = f"{lead}，按欠款的1%"
    fields = _period_case(f"甲方逾期付款的，{rate}向乙方支付违约金。", rate=rate)
    basis = apply_derived_fields(fields)["interest_rate_basis"]
    assert basis["value"] == rate and "待核实" in basis["src"]


@pytest.mark.parametrize(
    ("text", "periodic"),
    [
        ("每逾期两周", True),
        ("每逾期十日", True),
        ("每满一周", True),
        ("每拖欠一周", True),
        ("每延误一（1）周", True),
        ("每逾期十五（15）日", True),
        ("每超过30日", True),
        ("每逾期满一个月", True),
        ("每迟延两个星期", True),
        ("每逾期一年", True),
        ("按日期付款", False),
        ("按年度结算", False),
        ("按月度结算", False),
        ("逾期超过一周的", False),  # 触发期限，不是计算周期
    ],
)
def test_issue_293_period_regex(text, periodic):
    from app.services.derived_fields import _PERIOD_RE

    assert bool(_PERIOD_RE.search(text)) is periodic


@pytest.mark.parametrize(
    "clause",
    [
        "双方按月结算，甲方逾期付款的，应支付合同总价5%的违约金。",  # issue：周期与费率不在同一分句
        "甲方应按日期付款，逾期付款的，应支付合同总价5%的违约金。",  # 评论：「日期」不是周期
        "双方按年度结算，甲方逾期付款的，应支付合同总价5%的违约金。",
        "双方按月度结算，甲方逾期付款的，应支付合同总价5%的违约金。",
        "甲方应按月支付进度款，逾期付款的，应支付合同总价5%的违约金。",
    ],
)
def test_issue_293_period_in_other_clause_is_lump_sum(clause):
    fields = _period_case(clause, rate="合同总价5%")
    assert is_lump_sum_penalty(fields)
    node = apply_derived_fields(fields)["penalty_amount"]
    assert node["value"] == 5000 and "待核实" in node["src"]


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，每逾期一日，按欠款的万分之五支付违约金。",  # 周期领起、费率在下一分句
        "每逾期一日，甲方应按欠款的0.05%向乙方支付违约金。",
        "甲方逾期付款的，违约金按日计算，标准为欠款的0.05%。",  # 写违约金怎么算的分句领起费率
        "甲方逾期付款的，按欠款的0.05%，每逾期一日计付一次违约金。",  # 周期在费率后一分句
    ],
)
def test_issue_293_period_leading_rate_across_comma_is_periodic(clause):
    fields = _period_case(clause, rate="欠款的0.05%")
    assert not is_lump_sum_penalty(fields)
    derived = apply_derived_fields(fields)
    assert "penalty_amount" not in derived
    # 条款按期计、抽出的费率没带周期：按确认单（九）第 4 题先写 LPR、待核实（现做法）
    assert derived["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert "待核实" in derived["interest_rate_basis"]["src"]


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，每迟付一日，按欠款的1%支付违约金。",  # 动词认不出
        "甲方逾期付款的，每推迟一（1）周，按欠款的1%支付违约金。",
        "每逾期一日，甲方应向乙方支付违约金，违约金按欠款的1%计算。",  # 周期与费率隔了一个分句
        "违约金计算方式：按日计算；标准：欠款的1%。",  # 分号隔开
        "甲方每年度按欠款的1%支付违约金。",  # 「每年度」认不出
    ],
)
def test_issue_293_unrecognized_period_left_to_lawyer(clause):
    # 写着「每……日 / 周 / 月 / 年」或违约金按期计算，但系统认不出确切周期或费率：不按一次性违约金算；
    # 写的是费率，先按一年期 LPR 写、标待核实（确认单（九）第 4 题，#330）
    fields = _period_case(clause, rate="欠款的1%")
    assert not is_lump_sum_penalty(fields)
    derived = apply_derived_fields(fields)
    assert "penalty_amount" not in derived
    basis = derived["interest_rate_basis"]
    assert basis["value"] == LPR_INTEREST_BASIS
    assert "识别不出" in basis["src"] and "（九）第 4 题" in basis["src"] and "待核实" in basis["src"]
    from app.services.complaint_renderer import render_complaint

    text = render_complaint(_period_case(clause, rate="欠款的1%"))
    assert "按照⚠️ 待核实：全国银行间同业拆借中心公布的一年期贷款市场报价利率计至实际付清之日止" in text
    assert "违约金⚠️ 待核实：¥" not in text


@pytest.mark.parametrize("rate", [None, "违约金为100元"])
def test_daily_period_apart_from_fixed_amount_left_to_lawyer(rate):
    # 「每逾期一日」与金额隔着一个分句：认不准是每日 100 元，不按日累计、也不当一次性 100 元，留【待补充】
    clause = "甲方逾期付款的，每逾期一日，甲方应支付违约金，违约金为100元。"
    derived = apply_derived_fields(_period_case(clause, rate))
    assert derived["interest_rate_basis"]["value"] is None
    assert "识别不出" in derived["interest_rate_basis"]["src"]
    assert "penalty_amount" not in derived


def test_issue_293_unrecognized_period_rate_keeps_cap():
    # 认不出周期、先按 LPR 写时，条款约定的上限照写（确认单（八）第 3 题），不当成未约定上限丢掉（#330）
    clause = "甲方逾期付款的，每迟付一日，按欠款的1%支付违约金，最高不超过合同总价的10%。"
    derived = apply_derived_fields(_period_case(clause, rate="欠款的1%"))
    assert derived["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert derived["penalty_cap"]["value"] == "，最高不超过合同总价的10%"


@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        ("甲方逾期付款的，每迟付一日按欠款的1%支付违约金，最高不超过合同总价的10%。", "每迟付一日按欠款的1%"),
        ("甲方逾期付款的，违约金为每年度欠款的6%，最高不超过合同总价的10%。", "每年度欠款的6%"),
        ("甲方逾期付款的，违约金为欠款的万分之五/期，最高不超过合同总价的10%。", "欠款的万分之五/期"),
        # 周期认得出、比率写法认不出
        ("甲方逾期付款的，每日按欠款的1/1000支付违约金，最高不超过合同总价的10%。", "每日按欠款的1/1000"),
    ],
)
def test_rate_with_unrecognized_period_or_ratio_uses_lpr(clause, rate):
    # 抽出的费率自己带着周期和比率、但系统认不出其中一样：同样先写一年期 LPR、标待核实，上限照写（确认单（九）第 4 题），不照抄费率
    derived = apply_derived_fields(_period_case(clause, rate=rate))
    basis = derived["interest_rate_basis"]
    assert basis["value"] == LPR_INTEREST_BASIS
    assert "待核实" in basis["src"] and "确认单（九）第 4 题" in basis["src"]
    assert "最高不超过合同总价的10%" in derived["penalty_cap"]["value"]
    assert "penalty_amount" not in derived


def test_issue_293_daily_amount_needs_same_clause():
    # 「双方每日对账」不是违约金的计算周期：不按每日 5000 元累计；写着「每日」又认不准，留给律师
    from app.services.derived_fields import is_daily_amount_penalty

    fields = _period_case("双方每日对账，甲方逾期付款的，应向乙方支付违约金5000元。")
    assert not is_daily_amount_penalty(fields)
    assert not is_lump_sum_penalty(fields)
    assert "penalty_amount" not in apply_derived_fields(fields)


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，每逾期一日，应向乙方支付违约金100元。",
        "甲方逾期付款的，按每日100元向乙方支付违约金。",
    ],
)
def test_issue_293_daily_amount_still_daily(clause):
    from app.services.derived_fields import is_daily_amount_penalty

    assert is_daily_amount_penalty(_period_case(clause))


@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        ("甲方逾期付款的，按日按欠款的万分之五支付违约金。", "按日按欠款的万分之五"),  # 按日计
        ("甲方逾期付款的，按周按欠款的万分之五支付违约金。", "按周按欠款的万分之五"),  # 按周计
        ("甲方逾期付款的，每日按欠款的万分之五支付违约金。", "每日按欠款的万分之五"),
    ],
)
def test_issue_293_plain_periodic_rate_unchanged(clause, rate):
    fields = _period_case(clause, rate=rate)
    assert not is_lump_sum_penalty(fields)
    assert apply_derived_fields(fields)["interest_rate_basis"]["value"] == rate


@pytest.mark.parametrize(
    ("clause", "amount"),
    [
        ("甲方逾期付款的，应向乙方支付合同总价5%的违约金。", 5000),  # 一次性比例
        ("甲方逾期付款的，应向乙方一次性支付违约金5000元。", 5000),  # 固定金额
        ("甲方逾期付款超过一周的，应向乙方支付违约金3000元。", 3000),  # 一周只是触发期限
    ],
)
def test_issue_293_lump_sum_unchanged(clause, amount):
    fields = _period_case(clause)
    assert is_lump_sum_penalty(fields)
    assert apply_derived_fields(fields)["penalty_amount"]["value"] == amount


# ── PR #316 评审：带宾语的周期写法、兜底迹象、不带「每」的周期（#293）──────────────────
@pytest.mark.parametrize(
    "lead",
    [
        "每逾期付款一周",
        "每迟延支付一个月",
        "每超过付款期限一个月",
        "每逾期付款超过一周",
        "每拖欠款项一周",
        "每逾期支付工程款一日",
        "每逾期付款二十个工作日",
        "每逾期付款满七日",
    ],
)
def test_issue_293_period_with_object_is_periodic(lead):
    # 动词后面带宾语（付款 / 支付 / 款项 / 期限……）仍是计算周期：原来判「无」、算出 45000 × 1% = 450 元
    from app.services.derived_fields import _penalty_period

    fields = _period_case(f"甲方{lead}，按欠款的1%支付违约金。", rate="欠款的1%")
    assert _penalty_period(fields) == "按期"
    assert not is_lump_sum_penalty(fields)
    assert "penalty_amount" not in apply_derived_fields(fields)


@pytest.mark.parametrize(
    "clause",
    [
        "甲方每逾期付款一日，应向乙方支付违约金100元。",
        "甲方逾期付款的，每延误一日，应向乙方支付违约金100元。",
        "甲方逾期付款的，每迟延一天，应向乙方支付违约金100元。",
        "甲方逾期付款的，每逾期一（1）日，应向乙方支付违约金100元。",
    ],
)
def test_issue_293_daily_amount_with_object_or_other_verbs(clause):
    from app.services.derived_fields import is_daily_amount_penalty

    assert is_daily_amount_penalty(_period_case(clause))


def test_issue_293_weekly_amount_with_object_not_lump_sum():
    fields = _period_case("甲方每逾期付款一周，应向乙方支付违约金1000元。")
    assert not is_lump_sum_penalty(fields)
    assert "penalty_amount" not in apply_derived_fields(fields)


@pytest.mark.parametrize(
    "clause",
    [
        "甲方每逾期付款的，自逾期之日起应支付合同总价5%的违约金。",
        "甲方逾期付款的，自每笔款项逾期之日起，应支付合同总价5%的违约金。",  # 「之日」是起算点
        # 按次 / 按笔计的（「每逾期付款一次」「每次……超过30日」）留【待补充】（#306），见 test_issue_306_per_item_*
        "每台设备验收合格后30日内付款，逾期的应支付合同总价5%的违约金。",  # 付款期限
    ],
)
def test_issue_293_per_wording_without_period_stays_lump_sum(clause):
    fields = _period_case(clause, rate="合同总价5%")
    assert is_lump_sum_penalty(fields)
    assert apply_derived_fields(fields)["penalty_amount"]["value"] == 5000


@pytest.mark.parametrize(
    "clause",
    [
        "甲方每晚付一日，按欠款的1%支付违约金。",
        "甲方每延后支付款项一个星期，按欠款的1%支付违约金。",
        "甲方每推迟付款期限一个月，按欠款的1%支付违约金。",
    ],
)
def test_issue_293_unrecognized_long_per_wording_left_to_lawyer(clause):
    from app.services.complaint_renderer import render_complaint
    from app.services.derived_fields import _penalty_period

    fields = _period_case(clause, rate="欠款的1%")
    assert _penalty_period(fields) == "认不出"
    derived = apply_derived_fields(_period_case(clause, rate="欠款的1%"))
    # 认不出、写的是费率：先按一年期 LPR 写、标待核实（确认单（九）第 4 题，#330）
    assert derived["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert "【待补充】计至" not in render_complaint(_period_case(clause, rate="欠款的1%"))


@pytest.mark.parametrize("lead", ["每延后付款一日", "每推迟支付工程款一周", "每晚于约定付款期限一个月", "每拖后一年", "每迟交款项两周"])
def test_issue_293_any_per_unit_wording_never_computes_amount(lead):
    # 兜底：「每 + 若干汉字 + 数量 + 日 / 周 / 月 / 年」与费率同一分句，一律不派生一次性金额
    fields = _period_case(f"甲方逾期付款的，{lead}按欠款的1%支付违约金。", rate="欠款的1%")
    assert "penalty_amount" not in apply_derived_fields(fields)


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，应按欠款的1%向乙方支付违约金，按月累加。",
        "甲方逾期付款的，应按欠款的1%向乙方支付违约金，按日累加至付清之日止。",
        "甲方逾期付款的，违约金为欠款的1%，按日递增。",
        "甲方逾期付款的，违约金为欠款的1%，按周叠加，直至付清。",
        "逾期付款违约金：欠款的1%。按日。",
        "甲方逾期付款的，违约金为欠款的1%，按月支付。",
    ],
)
def test_issue_293_untied_period_not_about_settlement_left_to_lawyer(clause):
    # 不带「每」的周期没和费率对上，但不是结算 / 付款安排：认不出、交律师，不算一次性金额
    from app.services.derived_fields import _penalty_period

    fields = _period_case(clause, rate="欠款的1%")
    assert _penalty_period(fields) == "认不出"
    assert "penalty_amount" not in apply_derived_fields(fields)


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，每延误一（1）周（不足一周的，按一周计），违约金为欠款的1%。",  # 括号里的逗号不切
        "甲方逾期付款的，每逾期一日，按欠款的1％支付违约金。",  # 全角百分号
        "甲方逾期付款的，每逾 期一日，按欠款的1%支付违约金。",  # 词中间有空格
        "甲方逾期付款的，每逾\n期一日，按欠款的1%支付违约金。",  # 词中间断行
    ],
)
def test_issue_293_sentence_parts_forms_periodic_rate(clause):
    from app.services.derived_fields import _penalty_period

    assert _penalty_period(_period_case(clause, rate="欠款的1%")) == "按期"


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，每逾期一日，应支付违约金1,000元。",  # 千分位逗号不切
        "甲方逾期付款的，每逾期一日，应支付违约金1，000元。",
    ],
)
def test_issue_293_sentence_parts_thousands_separator_daily(clause):
    from app.services.derived_fields import _sentence_parts, is_daily_amount_penalty

    assert is_daily_amount_penalty(_period_case(clause))
    assert _sentence_parts(clause)[0][-1].endswith("000元")


# ── PR #316 第 2 轮评审：不带「每」的周期默认交律师，只豁免严格的结算 / 付款写法；括注与分句内标点（#293）──
@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，应按欠款的1%向乙方支付违约金，按日累加至付款之日。",  # 付款
        "甲方逾期付款的，应按欠款的1%向乙方支付违约金，按日累加至实际支付欠款之日止。",  # 支付欠款
        "甲方逾期付款的，应按欠款的1%向乙方支付违约金，按日累加直至款项结清。",  # 结清
        "甲方逾期付款的，应按欠款的1%向乙方支付违约金，按月叠加至甲方付款完毕。",
        "甲方逾期付款的，应按欠款的1%向乙方支付违约金，并按月支付至欠款付清。",
        "甲方逾期付款的，应按欠款的1%向乙方支付违约金，按日累加至开具发票之日。",  # 发票
        "甲方逾期付款的，应按欠款的1%向乙方支付违约金，按月收取至结算完成。",  # 结算
        "甲方逾期付款的，应按欠款的1%向乙方支付违约金，按日累加到付款日为止。",
        "甲方逾期付款的，应按欠款的1%向乙方支付违约金，按日结算至付清为止。",
        "甲方逾期付款的，违约金为欠款的1%，按月结算。",  # 紧跟费率的结算写法
        "甲方逾期付款的，违约金为欠款的1%，按月付款。",
        "甲方逾期付款的，违约金为欠款的1%，按月对账结清。",
    ],
)
def test_issue_293_period_until_payment_left_to_lawyer(clause):
    from app.services.derived_fields import _penalty_period

    fields = _period_case(clause, rate="欠款的1%")
    assert _penalty_period(fields) == "认不出"
    assert "penalty_amount" not in apply_derived_fields(fields)


@pytest.mark.parametrize(
    ("clause", "amount"),
    [
        ("甲方逾期付款的，应支付违约金100元，按日累加至付款之日。", "100"),
        ("甲方逾期付款的，应支付违约金100元，按日支付至甲方付款之日。", "100"),
        ("甲方逾期付款的，应支付违约金1000元，按月结算。", "1000"),
    ],
)
def test_issue_293_fixed_amount_with_untied_period_not_claimed(clause, amount):
    from app.services.complaint_renderer import render_complaint
    from app.services.derived_fields import _penalty_period

    fields = _period_case(clause)
    assert _penalty_period(fields) == "认不出"
    assert f"¥{amount}元" not in render_complaint(_period_case(clause))


@pytest.mark.parametrize(
    "clause",
    [
        "甲方按月向乙方支付进度款，逾期付款的，应支付合同总价5%的违约金。",
        "双方按月计量，甲方逾期付款的，应支付合同总价5%的违约金。",
        "乙方按月开票，甲方逾期付款的，应支付合同总价5%的违约金。",
        "甲方按月付款，逾期付款的，应支付合同总价5%的违约金。",
        "双方按月结算工程款，甲方逾期付款的，应支付合同总价5%的违约金。",
    ],
)
def test_issue_293_settlement_wording_away_from_rate_is_lump_sum(clause):
    fields = _period_case(clause, rate="合同总价5%")
    assert is_lump_sum_penalty(fields)
    assert apply_derived_fields(fields)["penalty_amount"]["value"] == 5000


@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        ("甲方逾期付款的，每逾期1（壹）日，应向乙方支付违约金100元。", None),
        ("甲方逾期付款的，每延误2（贰）周，按欠款的1%支付违约金。", "欠款的1%"),
        ("甲方每逾期、迟延付款一日，按欠款的1%支付违约金。", "欠款的1%"),
        ("甲方每逾期（迟延）付款一日，按欠款的1%支付违约金。", "欠款的1%"),
        ("甲方每逾期付款“一”日，按欠款的1%支付违约金。", "欠款的1%"),
        ("每逾期一【1】日，甲方应支付违约金，违约金为合同总价的5%。", "合同总价的5%"),  # 方括号括注（第 3 轮评审）
    ],
)
def test_issue_293_brackets_and_inner_marks_never_compute_amount(clause, rate):
    fields = _period_case(clause, rate=rate)
    assert not is_lump_sum_penalty(fields)
    assert apply_derived_fields(fields).get("penalty_amount", {}).get("value") is None  # 不算出金额


def test_issue_293_daily_amount_with_capital_one_note():
    from app.services.derived_fields import is_daily_amount_penalty

    assert is_daily_amount_penalty(_period_case("甲方逾期付款的，每逾期壹（1）日，应向乙方支付违约金100元。"))


def test_issue_293_object_first_lead_ties_next_clause():
    # 「每付款满一周」以宾语开头、带动词「满」：仍是领起周期，与下一分句的费率对上
    from app.services.derived_fields import _penalty_period

    assert _penalty_period(_period_case("每付款满一周，违约金为欠款的1%。", rate="欠款的1%")) == "按期"


# ── PR #316 第 3 轮评审：结算豁免要看整条条款——写在违约内容之后、或条款写了算到何时 / 累计的，交律师（#293）──
@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        ("甲方逾期付款的，应支付违约金，按日结算，至实际付清之日止，标准为欠款的1%。", "欠款的1%"),
        ("甲方逾期付款的，应支付违约金，按月结算，直至付清全部欠款，违约金标准为欠款的1%。", "欠款的1%"),
        ("甲方逾期付款的，应承担违约责任，按月结算，结算时乙方另行通知，违约金为欠款的1%。", None),
        ("甲方逾期付款的，应支付违约金，按日结算，至实际付清之日止，违约金为1000元。", None),
        ("甲方逾期付款的，违约金为欠款的1%，由甲方向乙方支付，按日结算。", "欠款的1%"),  # 费率在前、不相邻
        ("甲方逾期付款的，应按日支付款项，并支付违约金，违约金为欠款的1%。", "欠款的1%"),
        ("甲方逾期付款的，应按日付款，并支付违约金，违约金为欠款的1%。", "欠款的1%"),
        ("甲方逾期付款的，应支付违约金。按日结算。违约金标准为欠款的1%。", "欠款的1%"),  # 跨句
        ("按日结算，至实际付清之日止，甲方逾期付款的，违约金为欠款的1%。", "欠款的1%"),  # 结算领头、后接终点
        ("双方按日结算，逐日累计，甲方逾期付款的，应支付欠款1%的违约金。", "欠款的1%"),
    ],
)
def test_issue_293_settlement_inside_or_before_accrual_left_to_lawyer(clause, rate):
    from app.services.derived_fields import _penalty_period

    fields = _period_case(clause, rate=rate)
    assert _penalty_period(fields) == "认不出"
    assert not is_lump_sum_penalty(fields)
    assert "penalty_amount" not in apply_derived_fields(fields)


@pytest.mark.parametrize(
    "clause",
    [
        "双方按月结算，甲方逾期付款的，应支付合同总价5%的违约金。",
        "甲方按月向乙方支付进度款，逾期付款的，应支付合同总价5%的违约金。",
        "工程款按月结算，甲方应将款项支付至乙方指定账户，逾期付款的，应支付合同总价5%的违约金。",
        "双方按月结算。甲方逾期付款的，应支付合同总价5%的违约金。",
    ],
)
def test_issue_293_settlement_before_breach_still_lump_sum(clause):
    fields = _period_case(clause, rate="合同总价5%")
    assert is_lump_sum_penalty(fields)
    assert apply_derived_fields(fields)["penalty_amount"]["value"] == 5000


# ── 不带「每」的按期写法（#317）、比率后写「/ 单位」（#318）、礼拜 / 季度 / 旬与「一月一计」「%/d」（#319）──────────
# 原来都认不出周期、按一次性违约金处理（#317、#319 算出 45000 × 1% = 450 元）。抽出的费率带着周期时照写合同费率；
# 没带周期时按确认单（九）第 4 题先写 LPR、待核实（同 #293）。虚构条款
@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        # #317 表格
        ("甲方逾期付款的，按欠款的1%逐日计付违约金。", "按欠款的1%逐日计付"),
        ("甲方逾期付款的，按欠款的1%逐月计付违约金。", "按欠款的1%逐月计付"),
        ("甲方逾期付款的，违约金按逾期天数乘以欠款的1%计算。", "按逾期天数乘以欠款的1%"),
        ("甲方逾期付款的，违约金按欠款的1%乘以逾期周数计算。", "按欠款的1%乘以逾期周数"),
        ("甲方逾期付款的，违约金为欠款的1%，以日为单位计算。", "欠款的1%，以日为单位计算"),
        # #317 期望 1 列出的其余写法
        ("甲方逾期付款的，按欠款的1%逐周计付违约金。", "按欠款的1%逐周计付"),
        ("甲方逾期付款的，按欠款的1%逐年计付违约金。", "按欠款的1%逐年计付"),
        ("甲方逾期付款的，违约金按逾期月数乘以欠款的1%计算。", "按逾期月数乘以欠款的1%"),
        ("甲方逾期付款的，违约金按实际逾期天数乘以欠款的1%计算。", "按实际逾期天数乘以欠款的1%"),
        ("甲方逾期付款的，违约金＝欠款×1%×逾期天数。", "欠款×1%×逾期天数"),
        ("甲方逾期付款的，违约金＝逾期天数×欠款×1%。", "逾期天数×欠款×1%"),
        # #318
        ("甲方逾期付款的，按欠款的万分之五/日支付违约金。", "欠款的万分之五/日"),
        ("甲方逾期付款的，按欠款的千分之一/天支付违约金。", "欠款的千分之一/天"),
        ("甲方逾期付款的，按欠款的百分之一/日支付违约金。", "欠款的百分之一/日"),
        ("甲方逾期付款的，按欠款的万分之五／周支付违约金。", "欠款的万分之五／周"),  # 全角斜杠
        ("甲方逾期付款的，按欠款的0.05% / 日支付违约金。", "欠款的0.05% / 日"),
        ("甲方逾期付款的，按欠款的0.5‰/天支付违约金。", "欠款的0.5‰/天"),
        # #319 表格
        ("甲方逾期付款的，每逾期一礼拜，按欠款的1%支付违约金。", "每逾期一礼拜，按欠款的1%"),
        ("甲方逾期付款的，每逾期一个季度，按欠款的1%支付违约金。", "每逾期一个季度，按欠款的1%"),
        ("甲方逾期付款的，每逾期一旬，按欠款的1%支付违约金。", "每逾期一旬，按欠款的1%"),
        ("甲方逾期付款的，违约金按欠款的1%一月一计。", "按欠款的1%一月一计"),
        ("甲方逾期付款的，违约金以月为周期按欠款的1%计收。", "以月为周期按欠款的1%计收"),
        ("甲方逾期付款的，违约金为欠款的0.1%/d。", "欠款的0.1%/d"),
        ("甲方逾期付款的，违约金为欠款的0.1％/D。", "欠款的0.1％/D"),
        ("甲方逾期付款的，每逾期一季，按欠款的1%支付违约金。", "每逾期一季，按欠款的1%"),
    ],
)
def test_issues_317_318_319_period_wordings_keep_contract_rate(clause, rate):
    from app.services.derived_fields import _penalty_period

    fields = _period_case(clause, rate=rate)
    assert _penalty_period(fields) == "按期"
    assert not is_lump_sum_penalty(fields)
    derived = apply_derived_fields(_period_case(clause, rate=rate))
    assert "penalty_amount" not in derived  # 不算一次性金额
    basis = derived["interest_rate_basis"]
    assert basis["value"] == rate and "待核实" in basis["src"]  # 照写合同费率


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，按欠款的万分之五/日支付违约金。",
        "甲方逾期付款的，每逾期一个季度，按欠款的1%支付违约金。",
        "甲方逾期付款的，违约金为欠款的0.1%/d。",
    ],
)
def test_issues_317_318_319_rate_without_period_writes_lpr(clause):
    # 条款按期计、抽出的费率没带周期：不当一次性违约金，按确认单（九）第 4 题先写 LPR、待核实
    fields = _period_case(clause, rate="欠款的1%")
    assert not is_lump_sum_penalty(fields)
    derived = apply_derived_fields(fields)
    assert "penalty_amount" not in derived
    assert derived["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert "待核实" in derived["interest_rate_basis"]["src"]


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，按欠款的1%逐日计付违约金。",
        "甲方逾期付款的，违约金按逾期天数乘以欠款的1%计算。",
        "甲方逾期付款的，违约金为欠款的1%，以日为单位计算。",  # 周期在费率后一分句，「计算」领起
        "甲方逾期付款的，违约金按欠款的1%一月一计。",
        "甲方逾期付款的，违约金按欠款的1%一个季度一计。",
    ],
)
def test_issues_317_319_accrual_wording_rate_without_period_left_to_lawyer(clause):
    # 条款里只有不带「每」的新写法、抽出的费率不带周期：认不出（PR #321 评审），不按一次性违约金算；
    # 写的是费率，先按一年期 LPR 写、标待核实（确认单（九）第 4 题，#330）
    from app.services.complaint_renderer import render_complaint
    from app.services.derived_fields import _penalty_period

    fields = _period_case(clause, rate="欠款的1%")
    assert _penalty_period(fields) == "认不出"
    assert not is_lump_sum_penalty(fields)
    derived = apply_derived_fields(_period_case(clause, rate="欠款的1%"))
    assert "penalty_amount" not in derived
    assert derived["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert "待核实" in derived["interest_rate_basis"]["src"]
    assert "【待补充】计至" not in render_complaint(_period_case(clause, rate="欠款的1%"))


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，应逐日对账后一次性支付合同总价5%的违约金。",
        "甲方逾期付款的，应一次性支付合同总价5%的违约金，以日为单位计算付款期限。",
        "甲方逾期付款的，应支付合同总价5%的违约金，按逾期天数确定是否解除合同。",
        "甲方逾期付款的，应支付合同总价5%的违约金，付款期限以日为单位计算。",
        "甲方逾期付款的，应支付合同总价5%的违约金，于2024年3月1日一计。",
    ],
)
def test_issues_317_319_accrual_wording_beside_lump_rate_left_to_lawyer(clause):
    # Codex 评审 P1：不带「每」的新写法未必管着费率；抽出的费率「合同总价5%」不带周期时，不按一次性违约金算 5000 元；
    # 认不出、写的是费率，先按一年期 LPR 写、标待核实请律师按原文核对（确认单（九）第 4 题，#330）
    from app.services.complaint_renderer import render_complaint

    fields = _period_case(clause, rate="合同总价5%")
    assert not is_lump_sum_penalty(fields)
    derived = apply_derived_fields(_period_case(clause, rate="合同总价5%"))
    assert "penalty_amount" not in derived
    assert derived["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert "待核实" in derived["interest_rate_basis"]["src"]
    assert "违约金⚠️ 待核实：¥" not in render_complaint(_period_case(clause, rate="合同总价5%"))


@pytest.mark.parametrize(
    ("text", "periodic"),
    [
        ("逐日计付", True),
        ("逐天", True),
        ("逐星期", True),
        ("逐季度", True),
        ("按逾期天数", True),
        ("按逾期周数", True),
        ("按逾期付款的天数", True),
        ("按天数", True),
        ("乘以逾期天数", True),
        ("乘逾期天数", True),
        ("×逾期天数", True),
        ("逾期天数×", True),
        ("以日为单位", True),
        ("以天为计算单位", True),
        ("以一个月为周期", True),
        ("一月一计", True),
        ("一日一计", True),
        ("一个季度一计", True),
        ("万分之五/日", True),
        ("千分之一 / 天", True),
        ("百分之零点五/月", True),
        ("1%/年", True),
        ("0.1%/d", True),
        ("100元/d", True),
        ("每逾期一礼拜", True),
        ("每逾期两个礼拜", True),
        ("每逾期一个季度", True),
        ("每季度", True),
        ("按季", True),
        ("每逾期一旬", True),
        # 反例
        ("逐一核对", False),
        ("逐步", False),
        ("逐年度", False),  # 「年度」不是周期（交律师见下）
        ("逾期天数超过30天", False),  # 触发期限
        ("按逾期款项数额", False),
        ("每礼拜五对账", False),  # 星期几
        ("礼拜天", False),
        ("季节性停工", False),
        ("每月上旬付款", True),  # 「每月」本身是周期字样；「上旬」不是
        ("上旬", False),
        ("中旬", False),
        ("0.1%/day", False),  # 认不出的单位，交律师（见下）
        ("万分之五/期", False),
        ("以元为单位", False),
        ("以30日为周期", False),  # 数量不是一，交律师
    ],
)
def test_issues_317_318_319_period_regex(text, periodic):
    from app.services.derived_fields import _PERIOD_RE

    assert bool(_PERIOD_RE.search(text)) is periodic


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，按欠款的1%逐期计付违约金。",
        "甲方逾期付款的，违约金按欠款的1%逐年度计付。",
        "甲方逾期付款的，违约金按逾期时间乘以欠款的1%计算。",
        "甲方逾期付款的，违约金按迟付期间乘以欠款的1%计算。",
        "甲方逾期付款的，违约金以30日为周期按欠款的1%计收。",
        "甲方逾期付款的，违约金以工作日为单位按欠款的1%计收。",
        "甲方逾期付款的，违约金按欠款的1%一期一计。",
        "甲方逾期付款的，违约金为欠款的0.1%/day。",
        "甲方逾期付款的，违约金为欠款的万分之五/期。",
        "甲方逾期付款的，每拖后一礼拜，按欠款的1%支付违约金。",  # 动词认不出
        "甲方逾期付款的，每晚付一个季度，按欠款的1%支付违约金。",
        "甲方逾期付款的，每晚付一旬，按欠款的1%支付违约金。",
        "甲方逾期付款的，违约金为欠款的1%，逐日。",  # 周期分句没写违约怎么算，领起不了
    ],
)
def test_issues_317_319_unrecognized_wordings_left_to_lawyer(clause):
    # 看得出按期计、拿不准的写法：不按一次性违约金算金额（#293 口径）；写的是费率，先按一年期 LPR 写、标待核实
    # （确认单（九）第 4 题，#330）
    from app.services.complaint_renderer import render_complaint
    from app.services.derived_fields import _penalty_period

    fields = _period_case(clause, rate="欠款的1%")
    assert _penalty_period(fields) == "认不出"
    assert not is_lump_sum_penalty(fields)
    derived = apply_derived_fields(_period_case(clause, rate="欠款的1%"))
    assert "penalty_amount" not in derived
    assert derived["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS
    assert "待核实" in derived["interest_rate_basis"]["src"]
    assert "【待补充】计至" not in render_complaint(_period_case(clause, rate="欠款的1%"))


def test_issues_319_daily_amount_slash_d():
    # 「100元/d」：按每日 N 元累计（补充答复 Q6），不当一次性「¥100元」
    from app.services.derived_fields import is_daily_amount_penalty

    fields = _period_case("甲方逾期付款的，违约金为100元/d。")
    assert is_daily_amount_penalty(fields)
    assert not is_lump_sum_penalty(fields)
    assert apply_derived_fields(_period_case("甲方逾期付款的，违约金为100元/d。"))["penalty_daily_text"]["value"] == "每日100元"


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，逐日支付违约金100元。",
        "甲方逾期付款的，违约金按逾期天数乘以100元计算。",
        "甲方逾期付款的，违约金以日为单位计算，每次100元。",
        "甲方逾期付款的，违约金100元一日一计。",
    ],
)
def test_issues_317_319_amount_with_accrual_wording_left_to_lawyer(clause):
    # 不带「每」的按期写法 + 固定金额：单位未必管着金额，不按日累计，也不当一次性，留【待补充】（PR #321 评审）
    from app.services.derived_fields import is_daily_amount_penalty

    fields = _period_case(clause)
    assert not is_daily_amount_penalty(fields)
    assert not is_lump_sum_penalty(fields)
    derived = apply_derived_fields(_period_case(clause))
    assert "penalty_amount" not in derived
    assert derived["interest_rate_basis"]["value"] is None


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，应一次性支付违约金5000元，以日为单位计算付款期限。",
        "甲方逾期付款的，违约金5000元，以天为单位计算逾期期间。",
        "甲方逾期付款的，逐日对账后支付违约金5000元。",
        "甲方逾期付款的，违约金5000元，按逾期天数确定是否解除合同。",
        "甲方逾期付款的，支付违约金5000元，逾期天数×2超过60日的，乙方有权解除合同。",
        "甲方逾期付款的，违约金5000元一次性支付，一日一计的利息另计。",
    ],
)
def test_issues_317_319_accrual_wording_never_daily_amount(clause):
    # 原来按每日 5000 元累计、算出 3425000 元（PR #321 评审）：不出每日金额，也不算金额
    derived = apply_derived_fields(_period_case(clause))
    assert "penalty_daily_text" not in derived
    assert derived.get("penalty_amount", {}).get("value") is None


@pytest.mark.parametrize("clause", ["违约金按欠款的1%两日一计。", "按欠款的1%半个月一计支付违约金。"])
def test_issues_317_319_n_unit_per_count_left_to_lawyer(clause):
    # 「两日一计」「半个月一计」看得出按期、认不准：交律师，不算一次性 450 元（PR #321 评审）
    from app.services.derived_fields import _penalty_period

    fields = _period_case(f"甲方逾期付款的，{clause}", rate="欠款的1%")
    assert _penalty_period(fields) == "认不出"
    assert "penalty_amount" not in apply_derived_fields(fields)


def test_issues_319_one_quarter_per_count_is_periodic():
    # 抽出的费率带着「一个季度一计」：按期，照写费率（费率不带周期的见 accrual_wording_rate_without_period）
    from app.services.derived_fields import _penalty_period

    fields = _period_case("甲方逾期付款的，违约金按欠款的1%一个季度一计。", rate="按欠款的1%一个季度一计")
    assert _penalty_period(fields) == "按期"
    assert "penalty_amount" not in apply_derived_fields(fields)


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，每逾期一礼拜，应向乙方支付违约金1000元。",
        "甲方逾期付款的，每逾期一个季度，应向乙方支付违约金1000元。",
        "甲方逾期付款的，每逾期一旬，应向乙方支付违约金1000元。",
        "甲方逾期付款的，违约金1000元一月一计。",
        "甲方逾期付款的，逐月支付违约金1000元。",
    ],
)
def test_issues_317_319_non_daily_amount_left_to_lawyer(clause):
    # 按礼拜 / 季度 / 旬 / 月计的固定金额：同按周 / 月 / 年计的固定金额，留【待补充】，不按日、不当一次性
    from app.services.derived_fields import is_daily_amount_penalty

    fields = _period_case(clause)
    assert not is_daily_amount_penalty(fields)
    assert not is_lump_sum_penalty(fields)
    derived = apply_derived_fields(_period_case(clause))
    assert "penalty_amount" not in derived
    assert derived["interest_rate_basis"]["value"] is None


@pytest.mark.parametrize(
    "clause",
    [
        "双方按季度结算，甲方逾期付款的，应支付合同总价5%的违约金。",  # 同「按月结算」
        "双方按旬对账，甲方逾期付款的，应支付合同总价5%的违约金。",
        "甲方应于每礼拜五对账，逾期付款的，应支付合同总价5%的违约金。",  # 星期几
        "甲方逾期付款的，应在季节性停工结束后支付合同总价5%的违约金。",
        "甲方逾期付款的，应支付合同总价5%的违约金，逾期天数超过30天的，乙方有权解除合同。",  # 触发期限
        "甲方逾期付款的，按逾期款项数额的5%一次性支付违约金。",
        "甲方逾期付款的，应逐一核对后支付合同总价5%的违约金。",
        "甲方逾期付款的，应按合同总价5%/次支付违约金。",  # 按次，同「每逾期付款一次」
        "甲方应于每季节交替时检修设备，逾期付款的，应支付合同总价5%的违约金。",  # 「季节」不是季度
        "甲方逾期付款的，应支付合同总价5%的违约金，违约金与其他款项一并统一计算。",
        "甲方逾期付款的，应支付合同总价5%的违约金，一律统一计入结算款。",
        "甲方逾期付款的，应支付合同总价5%的违约金，一次一计。",
    ],
)
def test_issues_317_318_319_lump_sum_unchanged(clause):
    fields = _period_case(clause, rate="合同总价5%")
    assert is_lump_sum_penalty(fields)
    assert apply_derived_fields(fields)["penalty_amount"]["value"] == 5000


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，逐日按100元向乙方支付逾期付款利息。",
        "甲方逾期付款的，每季度按1000元向乙方支付逾期付款利息。",
        "甲方逾期付款的，每礼拜按1000元向乙方支付逾期付款利息。",
    ],
)
def test_issues_317_319_clause_standard_with_new_units(clause):
    # 利率字段没抽到、条款写了按期计付的金额：是具体计付标准，先按 LPR 写、待核实（确认单（九）第 4 题），不当「未写具体标准」
    basis = apply_derived_fields(_period_case(clause))["interest_rate_basis"]
    assert basis["value"] == LPR_INTEREST_BASIS
    assert "具体计付标准" in basis["src"] and "常规话术" not in basis["src"]


# ── PR #321 第 3 轮评审：费率分句只带不带「每」的新写法时，仍收相邻的领起周期（「每逾期一日，……逐日支付」）──────────
@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        ("甲方逾期付款的，每逾期一日，甲方应按欠款的万分之五逐日向乙方支付违约金。", "欠款的万分之五"),
        ("甲方逾期付款的，每逾期一日，甲方应按欠款的万分之五逐日向乙方支付违约金。", None),  # 费率未抽出
        ("甲方逾期付款的，每逾期一日，按欠款的万分之五乘以逾期天数支付违约金。", "欠款的万分之五"),
        ("甲方逾期付款的，每逾期一日，违约金按欠款的万分之五以日为单位计算。", "欠款的万分之五"),
        ("甲方逾期付款的，违约金按日计算，按欠款的1%逐日计付。", "欠款的1%"),
        ("甲方逾期付款的，每逾期一周，按欠款的1%逐周计付违约金。", "欠款的1%"),
        ("甲方逾期付款的，每逾期一周，按欠款的1%逐周计付违约金。", "万分之五"),
    ],
)
def test_pr321_lead_period_kept_beside_accrual_wording(clause, rate):
    # 领起周期确认是按期计付、抽出的费率不带周期：按确认单（九）第 4 题先写 LPR、待核实，不算一次性金额
    derived = apply_derived_fields(_period_case(clause, rate=rate))
    basis = derived["interest_rate_basis"]
    assert basis["value"] == LPR_INTEREST_BASIS and "待核实" in basis["src"]
    assert derived.get("penalty_amount", {}).get("value") is None


def test_pr321_lead_period_beside_accrual_wording_keeps_cap():
    clause = "甲方逾期付款的，每逾期一日，甲方应按欠款的万分之五逐日向乙方支付违约金，最高不超过合同总价的10%。"
    derived = apply_derived_fields(_period_case(clause, rate="欠款的万分之五"))
    assert "最高不超过合同总价的10%" in derived["penalty_cap"]["value"]


def test_pr321_lead_daily_amount_beside_accrual_wording():
    from app.services.derived_fields import is_daily_amount_penalty

    assert is_daily_amount_penalty(_period_case("甲方逾期付款的，每逾期一日，逐日支付违约金100元。"))


@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        ("甲方逾期付款的，应逐日对账后一次性支付合同总价5%的违约金。", "合同总价5%"),  # Codex 评审
        ("甲方逾期付款的，应一次性支付合同总价5%的违约金，以日为单位计算付款期限。", "合同总价5%"),  # Codex 评审
        ("甲方逾期付款的，应一次性支付违约金5000元，以日为单位计算付款期限。", "5000元"),  # 第 1 轮评审
        ("甲方逾期付款的，逐日对账后支付违约金5000元。", "5000元"),  # 第 1 轮评审
        ("甲方逾期付款的，逐日对账后支付违约金5000元。", None),
    ],
)
def test_pr321_accrual_wording_without_lead_stays_pending(clause, rate):
    # 回归守护：没有领起周期、只有新写法的，认不出，不算金额、不按日；固定金额留【待补充】，
    # 费率先按一年期 LPR 写、标待核实（确认单（九）第 4 题，#330）
    from app.services.derived_fields import is_daily_amount_penalty

    fields = _period_case(clause, rate=rate)
    derived = apply_derived_fields(_period_case(clause, rate=rate))
    expected = LPR_INTEREST_BASIS if "%" in clause else None
    assert derived["interest_rate_basis"]["value"] == expected
    assert derived.get("penalty_amount", {}).get("value") is None
    assert not is_daily_amount_penalty(fields)


# ── 按期计付违约金的周期识别（#293）──────────────────────────────────────────
# 「每 + 任意数量 + 日 / 周 / 月 / 年」、动词「逾期 / 延误 / 拖欠 / 满 / 超过」都是计算周期，按合同费率写、不当一次性违约金；
# 计付标准与周期须在同一分句（或同句里只写周期的分句管着它）。虚构条款，欠款 45000、合同总价 100000
def _periodic_case(clause: str, rate: str | None) -> dict:
    return _f(
        breach_clause_text=clause,
        breach_interest_rate_text=rate,
        unpaid_amount="45000",
        total_amount="100000",
    )


@pytest.mark.parametrize("period", ["每逾期两周", "每逾期十日", "每满一周", "每拖欠一周"])
def test_issue_293_periods_use_contract_rate(period):
    # 改动前当成一次性违约金：45000 × 1% = 450 元（标待核实）
    rate = f"{period}，按欠款的1%"
    fields = apply_derived_fields(_periodic_case(f"甲方逾期付款的，{period}，按欠款的1%支付违约金。", rate))
    assert not is_lump_sum_penalty(fields)
    assert fields["interest_rate_basis"]["value"] == rate
    assert "待核实" in fields["interest_rate_basis"]["src"]
    assert "penalty_amount" not in fields  # 不自动算金额


@pytest.mark.parametrize(
    "text",
    [
        "每逾期两周",
        "每逾期十日",
        "每满一周",
        "每拖欠一周",
        "每超过30日",
        "每逾期满一个月",
        "每30（三十）日",
        "每逾期一（1）周",
        "每延误叁拾日",
        "每两个月",
        "按日计算",
    ],
)
def test_issue_293_period_wordings(text):
    from app.services.derived_fields import _PERIOD_RE

    assert _PERIOD_RE.search(text)


@pytest.mark.parametrize("text", ["按日期付款", "按年度结算", "按月度结算", "按月份结算", "逾期超过30日", "满一周后"])
def test_issue_293_not_period_wordings(text):
    # 「按日期 / 年度 / 月度」是付款、结算安排；不带「每」的「超过30日」「满一周」是触发期限，不是计算周期
    from app.services.derived_fields import _PERIOD_RE

    assert not _PERIOD_RE.search(text)


@pytest.mark.parametrize(
    "clause",
    [
        "双方按月结算，甲方逾期付款的，应支付合同总价5%的违约金。",
        "甲方应按日期付款，逾期付款的，应支付合同总价5%的违约金。",
        "双方按年度结算，甲方逾期付款的，应支付合同总价5%的违约金。",
        "双方按月度结算，甲方逾期付款的，应支付合同总价5%的违约金。",
        "双方按月份结算，甲方逾期付款的，应支付合同总价5%的违约金。",
    ],
)
def test_issue_293_settlement_or_payment_period_is_lump_sum(clause):
    # 周期说的是结算 / 付款，和违约金费率不在同一分句：仍是一次性比例违约金，按合同总价算出、标待核实
    fields = apply_derived_fields(_periodic_case(clause, "合同总价5%"))
    assert is_lump_sum_penalty(fields)
    assert fields["penalty_amount"]["value"] == 5000
    assert "待核实" in fields["penalty_amount"]["src"]


def test_issue_293_trigger_term_with_exceed_still_lump_sum():
    # 「逾期超过30日支付5000元」：超过 30 日是触发期限、不是周期，仍是一次性固定金额（照抄金额；守住，改动前也成立）
    fields = apply_derived_fields(_periodic_case("甲方逾期付款超过30日的，应向乙方支付违约金5000元。", None))
    assert is_lump_sum_penalty(fields)
    assert fields["penalty_amount"]["value"] == 5000


def test_issue_293_every_exceeding_period_is_periodic():
    # 带「每」的「每超过30日」是计算周期：按期计付的固定金额，写法交律师，不当一次性金额照抄
    fields = apply_derived_fields(_periodic_case("甲方逾期付款的，每超过30日，应向乙方支付违约金5000元。", None))
    assert not is_lump_sum_penalty(fields)
    assert "penalty_amount" not in fields
    assert fields["interest_rate_basis"]["value"] is None


@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        # 只写周期的分句在前、费率在后（逗号隔开）：周期管着费率
        ("甲方每逾期一日，应按欠款的万分之五向乙方支付违约金。", "每逾期一日，按欠款的万分之五"),
        # 周期在括号说明之后、括号里另有逗号
        ("甲方每延误一（1）周（不足一周的，按一周计），违约金为欠款的万分之二。", "每延误一（1）周（不足一周的，按一周计），欠款的万分之二"),
        # 说的就是违约金的计算周期，费率在下一分句
        ("甲方应按日支付违约金，违约金为欠款的万分之五。", "按日支付违约金，违约金为欠款的万分之五"),
        # 费率在前、「按日计算」在后
        ("甲方逾期付款的，违约金按欠款的万分之五，按日计算。", "按欠款的万分之五，按日计算"),
    ],
)
def test_issue_293_period_clause_governing_rate_is_periodic(clause, rate):
    # 守住「同一分句」不误伤：只写周期的分句管着同句费率时仍按期计付（改动前也成立）
    fields = apply_derived_fields(_periodic_case(clause, rate))
    assert not is_lump_sum_penalty(fields)
    assert fields["interest_rate_basis"]["value"] == rate


@pytest.mark.parametrize(
    "clause",
    [
        "甲方每逾期付款一天，应按未付款的万分之五向乙方支付违约金。",
        "甲方每超过约定付款期限一日，应按欠款的1%向乙方支付违约金。",
        "甲方每逾期一个工作日，应按欠款的1%向乙方支付违约金。",
    ],
)
def test_issue_293_unrecognized_period_rate_not_lump_sum(clause):
    # 费率旁写着「每……日」、费率没抽出来：不当一次性违约金、不算金额；
    # 写了计付标准而没识别出，先按一年期 LPR 写、标待核实（确认单（九）第 4 题）
    fields = apply_derived_fields(_periodic_case(clause, None))
    assert not is_lump_sum_penalty(fields)
    assert "penalty_amount" not in fields
    basis = fields["interest_rate_basis"]
    assert basis["value"] == LPR_INTEREST_BASIS
    assert "（九）第 4 题" in basis["src"] and "待核实" in basis["src"]


def test_issue_293_unrecognized_period_amount_left_to_lawyer():
    # 每期固定金额、周期认不出：不照抄成一次性金额，计算标准留【待补充】交律师（补充答复 Q6 只定了按日的写法）
    fields = apply_derived_fields(_periodic_case("甲方每迟付一个月，应向乙方支付违约金1000元。", None))
    assert not is_lump_sum_penalty(fields)
    assert "penalty_amount" not in fields
    basis = fields["interest_rate_basis"]
    assert basis["value"] is None and "识别不出" in basis["src"]


def test_issue_293_payment_by_date_is_not_daily_amount():
    # 「按日期付款」不是按日计：违约金 5000 元是一次性金额，不按每日 5000 元推算暂计金额
    from app.services.derived_fields import is_daily_amount_penalty

    fields = apply_derived_fields(
        _periodic_case("甲方应按日期付款，逾期付款的，应向乙方支付违约金5000元。", None)
    )
    assert not is_daily_amount_penalty(fields)
    assert is_lump_sum_penalty(fields)
    assert fields["penalty_amount"]["value"] == 5000


def test_issue_293_daily_amount_split_by_comma_still_daily():
    # 「每逾期一日，支付违约金100元」：周期分句管着金额，仍按每日固定金额处理（守住，改动前也成立）
    from app.services.derived_fields import is_daily_amount_penalty

    fields = apply_derived_fields(_periodic_case("甲方每逾期一日，应向乙方支付违约金100元。", None))
    assert is_daily_amount_penalty(fields)
    assert not is_lump_sum_penalty(fields)


# ── #293 第 1 轮评审：周期写法别退回一次性（A–E、G 组），「每笔 / 每次 / 每期」不是周期 ───────────────
@pytest.mark.parametrize(
    "clause",
    [
        # A 周期分句后跟别的字（「每 + 逾期类动词」不看收尾）
        "甲方每延迟一天付款，应按欠款的万分之五向乙方支付违约金。",
        "甲方每逾期一个月以上的，按欠款的1%支付违约金。",
        # B 日历日 / 日历月 / 自然月
        "甲方每逾期一个日历月，按欠款的1%支付违约金。",
        "甲方每逾期一（1）个日历日，按欠款的万分之五支付违约金。",
        "甲方每逾期一个自然月，按欠款的1%支付违约金。",
        # C 周期另起一句：见 test_issue_293_r1_period_in_other_sentence_left_to_lawyer
        # D 周期在括注里
        "甲方应支付违约金（按日计算），违约金为欠款的万分之五。",
        "甲方逾期付款（每逾期一日），按欠款的万分之五支付违约金。",
        # E 收尾词
        "甲方逾期付款的，违约金为欠款的万分之五，按日计算至实际付清之日止。",
        "甲方逾期付款的，违约金为欠款的万分之五，按日计息。",
    ],
)
def test_issue_293_r1_periodic_rate_not_lump_sum(clause):
    for rate in (clause, None):
        fields = apply_derived_fields(_periodic_case(clause, rate))
        assert not is_lump_sum_penalty(fields)
        assert "penalty_amount" not in fields  # 不算一次性金额
    # 抽出的费率带着周期时照写合同费率（待核实），不当认不出周期改写 LPR
    assert apply_derived_fields(_periodic_case(clause, clause))["interest_rate_basis"]["value"] == clause


@pytest.mark.parametrize(
    ("clause", "basis"),
    [
        ("甲方逾期付款的，应按欠款的万分之五支付违约金。违约金按日计算，直至付清之日止。", LPR_INTEREST_BASIS),
        ("甲方每逾期一日，应向乙方支付违约金。违约金标准为欠款的万分之五。", LPR_INTEREST_BASIS),
        ("甲方应向乙方支付违约金500元。甲方向乙方逾期付款的，违约金按日计算，直至付清之日止。", None),
    ],
)
def test_issue_293_r1_period_in_other_sentence_left_to_lawyer(clause, basis):
    # 周期与费率 / 金额隔句：系统认不出（PR #316 口径），不当一次性违约金、不算金额；费率先按一年期 LPR 写、标待核实
    # （确认单（九）第 4 题），每期固定金额留【待补充】。PR #304 原按合同费率 / 每日金额写，合并时按 master 口径改
    for rate in (clause, None):
        fields = apply_derived_fields(_periodic_case(clause, rate))
        assert not is_lump_sum_penalty(fields)
        assert "penalty_amount" not in fields
        assert fields["interest_rate_basis"]["value"] == basis


@pytest.mark.parametrize(
    "clause",
    [
        "甲方每逾期一个月，应向乙方支付违约金1000元。",  # 守护用例：周期分句以周期收尾，改动前也成立
        "甲方每逾期一个月付款，应向乙方支付违约金1000元。",
    ],
)
def test_issue_293_r1_periodic_amount_not_copied_as_lump_sum(clause):
    # G 每期固定金额：不当一次性金额照抄 100 / 1000 元，计算标准交律师
    fields = apply_derived_fields(_periodic_case(clause, None))
    assert not is_lump_sum_penalty(fields)
    assert "penalty_amount" not in fields
    assert fields["interest_rate_basis"]["value"] is None


@pytest.mark.parametrize(
    "clause",
    [
        "甲方每逾期一日付款，应向乙方支付违约金100元。",
        "甲方逾期付款的，违约金100元，按日计算至付清之日止。",
    ],
)
def test_issue_293_r1_daily_amount_still_daily(clause):
    from app.services.derived_fields import is_daily_amount_penalty

    fields = apply_derived_fields(_periodic_case(clause, None))
    assert is_daily_amount_penalty(fields)
    assert not is_lump_sum_penalty(fields)
    assert fields["penalty_daily_text"]["value"] == "每日100元"


@pytest.mark.parametrize(
    "clause",
    [
        "每逾期两周，乙方有权催告；甲方应支付合同总价5%违约金。",
    ],
)
def test_issue_293_r1_other_period_still_lump_sum(clause):
    # 守住期望 3：周期说的是催告，不管违约金费率
    fields = apply_derived_fields(_periodic_case(clause, "合同总价5%"))
    assert is_lump_sum_penalty(fields)
    assert fields["penalty_amount"]["value"] == 5000


@pytest.mark.parametrize(
    ("clause", "amount"),
    [
        # 没有逾期字样的分期付款安排、「每期」只是起算点：不是按期款触发，仍按一次性违约金处理。
        # 第一例条款里另有 20% 的比例，一次性金额按「多个比例」不自动计算（与 #306 无关）
        ("每期应付款为合同总价的20%，甲方逾期付款的，应支付合同总价5%的违约金。", None),
        ("每期付款前乙方开具发票，甲方逾期付款的，应支付合同总价5%的违约金。", 5000),
        ("甲方逾期付款的，自每期款项逾期之日起，应支付合同总价5%的违约金。", 5000),
    ],
)
def test_issue_306_per_installment_boundary_stays_lump_sum(clause, amount):
    fields = _periodic_case(clause, "合同总价5%")
    assert is_lump_sum_penalty(fields)
    derived = apply_derived_fields(_periodic_case(clause, "合同总价5%"))
    assert derived["interest_rate_basis"]["value"].startswith("不适用")
    assert derived["penalty_amount"]["value"] == amount
    assert "按笔 / 按次触发" not in derived["penalty_amount"]["src"]


@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        ("甲方逾期付款的，每逾期一日，按欠款的万分之五支付违约金。", "每逾期一日，按欠款的万分之五"),
        ("甲方逾期付款的，每逾期一个月，按欠款的1%支付违约金。", "每逾期一个月，按欠款的1%"),
    ],
)
def test_issue_306_per_installment_does_not_hit_periods(clause, rate):
    # 「每逾期一日 / 一个月」是计算周期，不算按期款触发：照写合同费率
    derived = apply_derived_fields(_periodic_case(clause, rate))
    assert derived["interest_rate_basis"]["value"] == rate


@pytest.mark.parametrize(
    "clause",
    [
        "每笔款项逾期超过30日的，甲方应按合同总价5%支付违约金。",
        "甲方每次逾期付款超过30日的，应支付合同总价5%的违约金。",
        "每期款项逾期超过15日的，甲方应支付该期款项5%的违约金。",
    ],
)
def test_issue_306_per_item_penalty_left_to_lawyer(clause):
    # #306 三例：「每笔 / 每次 / 每期……逾期超过 N 日」是触发期限，不是计算周期（不套 LPR）；违约金可能每笔都计，
    # 律师确认前不按一次性违约金算金额，计付标准留【待补充】，出处提示按笔 / 按次触发、待核实（维护者决定）
    from app.services.complaint_renderer import render_complaint
    from app.services.derived_fields import _penalty_period

    for rate in (None, "合同总价5%"):
        fields = _periodic_case(clause, rate)
        assert _penalty_period(fields) == "无"
        assert not is_lump_sum_penalty(fields)
        derived = apply_derived_fields(_periodic_case(clause, rate))
        assert "penalty_amount" not in derived
        basis = derived["interest_rate_basis"]
        assert basis["value"] is None
        assert "按笔 / 按次触发" in basis["src"] and "待核实" in basis["src"]
        assert "按照【待补充】计至实际付清之日止" in render_complaint(_periodic_case(clause, rate))


# ── #293 第 2 轮评审：另一句 / 同句的周期说的是乙方违约、催告、顺延，或是按笔触发期限 ────────────────────
_LUMP_5PCT = "甲方逾期付款的，应支付合同总价5%的违约金"


@pytest.mark.parametrize(
    "clause",
    [
        # 另一句的周期说的是乙方违约 / 通用期限 / 催告，不管甲方的一次性违约金
        f"{_LUMP_5PCT}。乙方每延误一日，应向甲方支付违约金。",
        f"{_LUMP_5PCT}；乙方延误工期的，违约金按日计算。",
        f"本合同中的期限均按日计算。{_LUMP_5PCT}。",
        f"{_LUMP_5PCT}。乙方延误工期每满一周，应支付违约金。",
        f"{_LUMP_5PCT}。乙方每逾期一日可书面催告一次。",
        f"{_LUMP_5PCT}；乙方每逾期完工一日，应向甲方支付违约金。",
        # 同句逗号连着的催告 / 顺延分句，「每 + 逾期类动词」不放宽
        "甲方逾期付款的，乙方每逾期一日可书面催告一次，甲方应支付合同总价5%违约金。",
        f"{_LUMP_5PCT}，甲方每延迟一日付款，乙方有权顺延工期。",
    ],
)
def test_issue_293_r2_foreign_period_still_lump_sum(clause):
    fields = apply_derived_fields(_periodic_case(clause, "合同总价5%"))
    assert is_lump_sum_penalty(fields)
    assert fields["penalty_amount"]["value"] == 5000


@pytest.mark.parametrize(
    "clause",
    [
        # 「每逾期一笔 / 一次 / 一期……超过 / 满 / 逾 N 日」同样是按笔触发期限：不是周期，留【待补充】（#306）
        "甲方每逾期一笔款项超过30日的，应支付合同总价5%的违约金。",
        "甲方每逾期一次付款超过两周的，应支付合同总价5%的违约金。",
        "每拖欠一期进度款满30日的，甲方应支付合同总价5%的违约金。",
        "甲方每未付一笔款项超过30日的，应支付合同总价5%的违约金。",
        "甲方每有一笔款项超过30日的，应支付合同总价5%的违约金。",
        "甲方每逾期一期款项逾30日的，应支付合同总价5%的违约金。",
        "甲方每逾期一次付款超过30日的，应支付违约金5000元。",  # 固定金额同样不照抄
        # 没写天数门槛、按每一次 / 每一笔逾期计的同样归入 #306（维护者决定）
        "甲方每逾期付款一次，应支付合同总价5%的违约金。",
        "甲方每次逾期付款的，应支付合同总价5%的违约金。",
        "每笔款项逾期的，甲方应支付合同总价5%的违约金。",
        "甲方每逾期一笔款项，应向乙方支付违约金5000元。",
        # 「每期」按期款逾期计的也归入（维护者决定）
        "每期款项逾期的，甲方应支付合同总价5%的违约金。",
        "每期款项逾期的，甲方应按该期款项5%支付违约金。",
        "甲方每逾期一期付款，应支付违约金5000元。",
    ],
)
def test_issue_306_per_item_variants_left_to_lawyer(clause):
    from app.services.derived_fields import _penalty_period

    fields = _periodic_case(clause, "合同总价5%")
    assert _penalty_period(fields) == "无"
    derived = apply_derived_fields(_periodic_case(clause, "合同总价5%"))
    assert not is_lump_sum_penalty(derived)
    assert "penalty_amount" not in derived
    assert derived["interest_rate_basis"]["value"] is None
    assert "按笔 / 按次触发" in derived["interest_rate_basis"]["src"]


@pytest.mark.parametrize(
    "clause",
    [
        # 守护用例（改动前也成立）：另起一句只写周期；乙方是收款 / 计收一方；甲方向乙方付款
        "逾期付款违约金按欠款的万分之五计算；按日累计至付清之日。",
        "甲方逾期付款的，应按欠款的万分之五支付违约金；按日计。",
        "甲方逾期付款的，应按欠款的万分之五支付违约金。乙方每逾期一日可向甲方收取违约金。",
        "甲方逾期付款的，应按欠款的万分之五支付违约金。乙方按日计收违约金。",
        "甲方每延迟一天付款，应向乙方支付违约金。违约金为欠款的万分之五。",
        "甲方每逾期一日向乙方付款的，应按欠款的万分之五支付违约金。",
        # 守护用例：真周期带「一期」字样，认不出周期也不当一次性
        "甲方每逾期一期付款一日，按欠款的万分之五支付违约金。",
    ],
)
def test_issue_293_r2_own_period_not_lump_sum(clause):
    for rate in (clause, None):
        fields = apply_derived_fields(_periodic_case(clause, rate))
        assert not is_lump_sum_penalty(fields)
        assert "penalty_amount" not in fields


def test_issue_293_r2_per_payment_daily_amount_not_copied():
    # 守护用例：「每逾期一次付款一天」后面没有超过 / 满，是认不出的周期，不照抄 100 元
    fields = apply_derived_fields(_periodic_case("甲方每逾期一次付款一天，应支付违约金100元。", None))
    assert not is_lump_sum_penalty(fields)
    assert "penalty_amount" not in fields


# ── #293 第 3 轮评审：甲方按期违约金被乙方检查误伤；乙方条款另起一句带费率；「逾一日」；每满 / 每超过 ──────────
@pytest.mark.parametrize(
    "clause",
    [
        "甲方每逾期一日支付乙方款项，应向乙方支付违约金500元。",
        "甲方每逾期一日向乙方付款的，应支付违约金500元。",
    ],
)
def test_issue_293_r3_daily_amount_with_payee_plaintiff(clause):
    # 「支付乙方款项」「向乙方付款」里的乙方是收款方：仍按每日固定金额，不当一次性照抄 500 元
    from app.services.derived_fields import is_daily_amount_penalty

    fields = apply_derived_fields(_periodic_case(clause, None))
    assert not is_lump_sum_penalty(fields)
    assert is_daily_amount_penalty(fields)
    assert fields["penalty_daily_text"]["value"] == "每日500元"


@pytest.mark.parametrize(
    "clause",
    [
        "甲方每延迟一日付款，经催告后仍未支付的，应向乙方支付违约金500元。",
        "发包人每延迟一日支付承包人工程款，应向承包人支付违约金200元。",
        "甲方每逾期一日付款的，除应继续付款外，还应向乙方支付违约金200元。",
        "甲方每逾期一日付款，且未说明理由的，应向乙方支付违约金300元。",
        "甲方每逾期一期付款逾一日，应向乙方支付违约金100元。",  # 「逾一日」是周期，不是按笔门槛
    ],
)
def test_issue_293_r3_periodic_amount_not_lump_sum(clause):
    # 不照抄成一次性金额：「每逾期一日……N元」按每日固定金额推算暂计金额，其余每期金额不派生、交律师
    from app.services.derived_fields import is_daily_amount_penalty

    fields = apply_derived_fields(_periodic_case(clause, None))
    assert not is_lump_sum_penalty(fields)
    assert is_daily_amount_penalty(fields) or "penalty_amount" not in fields


@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        ("甲方应按合同总价的1%向乙方支付违约金。甲方向乙方逾期付款的，违约金每日计算一次。", "合同总价的1%"),
        ("甲方每逾期一日支付乙方款项，按欠款的万分之五支付违约金。", "按欠款的万分之五"),
        ("甲方每逾期一个月支付乙方进度款的，按欠款的1%支付违约金。", "按欠款的1%"),
        ("甲方每逾期两周支付乙方款项，按欠款的1%支付违约金。", "按欠款的1%"),
        # 「每满 / 每超过」与逾期类动词一样，周期分句后跟别的字也算
        ("甲方每满一个月未付款的，按欠款的1%支付违约金。", "按欠款的1%"),
        ("甲方每满一周未付清的，按欠款的1%支付违约金。", "按欠款的1%"),
        ("甲方每超过一个月未付款，按欠款的1%支付违约金。", "按欠款的1%"),
        # 另起一句只写周期，前面是收款的乙方
        ("甲方逾期付款的，应按欠款的万分之五向乙方支付违约金。乙方有权按日计收。", "按欠款的万分之五"),
    ],
)
def test_issue_293_r3_periodic_rate_not_lump_sum(clause, rate):
    fields = apply_derived_fields(_periodic_case(clause, rate))
    assert not is_lump_sum_penalty(fields)
    assert "penalty_amount" not in fields


@pytest.mark.parametrize(
    ("clause", "amount"),
    [
        # 乙方条款另起一句、带自己的费率或金额：乙方的周期不管着甲方合同总价 5% 的一次性违约金。
        # 条款里另有乙方的比例或金额时，一次性金额按「多个比例 / 比例与金额混用」不自动计算，留【待补充】
        (f"{_LUMP_5PCT}。乙方每逾期完工一日，应按合同总价万分之五向甲方支付违约金。", 5000),
        (f"{_LUMP_5PCT}。乙方每逾期两周，应按合同总价1%向甲方支付违约金。", None),
        (f"{_LUMP_5PCT}。乙方每逾期完工一日，应向甲方支付违约金500元。", None),
        (f"{_LUMP_5PCT}。乙方每超过约定工期一日，应按合同总价万分之五向甲方支付违约金。", 5000),
        (f"乙方每超过约定工期一日，应按合同总价万分之五向甲方支付违约金；{_LUMP_5PCT}。", 5000),
    ],
)
def test_issue_293_r3_plaintiff_period_with_own_rate_still_lump_sum(clause, amount):
    fields = apply_derived_fields(_periodic_case(clause, "合同总价5%"))
    assert is_lump_sum_penalty(fields)
    assert fields["penalty_amount"]["value"] == amount


# 金额里的千分位逗号（「1,000元」；全角输入法、OCR 写成「1，000元」）不是分句边界（#293 Codex 评审）
@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，每日支付1,000元违约金。",
        "甲方逾期付款的，每日支付1，000元违约金。",
        "甲方逾期付款的，应按每日1,000元向乙方支付违约金。",
        "甲方逾期付款的，每日按1,000元支付违约金。",
        # 守护用例（改动前也成立）：违约金与周期在千分位逗号前同一分句
        "甲方逾期付款的，每逾期一日支付违约金1,000元。",
        "甲方逾期付款的，每逾期一日，应向乙方支付违约金1,000元。",
    ],
)
def test_issue_293_thousands_comma_daily_amount_not_lump_sum(clause):
    # 改动前「每日支付1」「000元违约金」切成两个分句，当成一次性违约金照抄 1000 元
    from app.services.derived_fields import is_daily_amount_penalty

    fields = apply_derived_fields(_periodic_case(clause, None))
    assert not is_lump_sum_penalty(fields)
    assert is_daily_amount_penalty(fields)
    assert fields["penalty_daily_text"]["value"] == "每日1000元"


@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        ("甲方逾期付款的，每月按5,000元支付违约金。", None),
        ("甲方逾期付款的，每月按5，000元支付违约金。", None),
        # 守护用例（改动前也成立）：费率与周期在同一分句或前一分句，封顶金额的千分位逗号不影响
        ("甲方逾期付款的，按欠款的万分之五每日支付违约金，最高不超过10,000元。", "按欠款的万分之五"),
        ("甲方逾期付款的，每逾期两周，按欠款的1%支付违约金，最高不超过100,000元。", "按欠款的1%"),
        ("甲方逾期付款的，每逾期两周，按欠款的1%支付违约金，最高不超过100，000元。", "按欠款的1%"),
    ],
)
def test_issue_293_thousands_comma_periodic_not_lump_sum(clause, rate):
    # 改动前「每月按5」「000元支付违约金」切开，当成一次性违约金照抄 5000 元
    fields = apply_derived_fields(_periodic_case(clause, rate))
    assert not is_lump_sum_penalty(fields)
    assert "penalty_amount" not in fields


@pytest.mark.parametrize(
    ("clause", "rate", "amount"),
    [
        # 守护用例（改动前也成立）：没有计算周期，千分位金额仍是一次性违约金
        ("甲方逾期付款的，应支付合同总价5%的违约金，即5,000元。", "合同总价5%", None),
        ("甲方逾期付款的，应支付违约金5,000元。", None, 5000),
        ("甲方逾期付款的，应支付违约金1，000，000元。", None, 1000000),
    ],
)
def test_issue_293_thousands_comma_lump_sum_guard(clause, rate, amount):
    fields = apply_derived_fields(_periodic_case(clause, rate))
    assert is_lump_sum_penalty(fields)
    assert fields.get("penalty_amount", {}).get("value") == amount


_LATE_INTEREST = "甲方逾期付款的，按每日万分之三支付利息"
_LATE_LOAN_RATE = "甲方逾期付款的，按同期贷款利率支付利息"


# 去掉千分位逗号的写法结果相同（#313）
def _both_spellings(clause: str, rate: str, amount: str):
    for m in (amount, re.sub("[,，]", "", amount)):
        yield m, apply_derived_fields(_f(breach_interest_rate_text=rate, breach_clause_text=clause.format(m)))


@pytest.mark.parametrize("amount", ["10,000元", "10，000元", "1,234,567.89元"])
@pytest.mark.parametrize(
    ("clause", "rate", "key", "part", "text"),
    [
        # 另约定的违约金：引用不截断，按贷款利率计付的认得出金额
        (f"{_LATE_INTEREST}；逾期超过90日的，另应支付违约金{{}}。", "每日万分之三", "interest_term", "src", "「另应支付违约金{}」"),
        (f"{_LATE_LOAN_RATE}；逾期超过90日的，甲方另支付{{}}违约金。", "同期贷款利率", "interest_term", "src", "「甲方另支付{}违约金」"),
        # 「不超过……元的」是条件，不是上限：后面的金额照样提示
        (f"{_LATE_LOAN_RATE}；逾期金额不超过{{}}的另付违约金500元。", "同期贷款利率", "interest_term", "src", "另有违约金的写法"),
        # 上限照写进诉请
        (f"{_LATE_INTEREST}；违约金总额以{{}}为限。", "每日万分之三", "penalty_cap", "value", "，总额以{}为限"),
        # 同一分句里违约金、利息两种叫法
        ("甲方逾期付款的，支付{}违约金并按每日万分之三支付利息。", "每日万分之三", "interest_term", "src", "核对叫法，待核实"),
    ],
)
def test_thousands_comma_reads_as_plain_amount(clause, rate, key, part, text, amount):
    for m, fields in _both_spellings(clause, rate, amount):
        assert text.format(m) in fields[key][part]


@pytest.mark.parametrize("amount", ["10,000元", "10，000元", "1,234,567.89元"])
@pytest.mark.parametrize(
    ("clause", "rate"),
    [
        # 上限整个去掉，不把剩下的「000元」当成另约定的金额
        (f"{_LATE_LOAN_RATE}，违约金最高不超过{{}}。", "同期贷款利率"),
        (f"{_LATE_LOAN_RATE}，违约金总额以{{}}为限。", "同期贷款利率"),
        # 违约条件写着金额，违约金是乙方付的
        (f"{_LATE_INTEREST}；乙方逾期交货造成损失{{}}以上的，甲方有权要求支付违约金。", "每日万分之三"),
        (f"{_LATE_INTEREST}；乙方因可归责于自身的原因造成损失{{}}以上的，应向甲方支付违约金。", "每日万分之三"),
        (f"{_LATE_INTEREST}；乙方逾期交货造成损失{{}}以上的，甲方还要求支付违约金。", "每日万分之三"),
        (f"{_LATE_INTEREST}；乙方逾期交货造成损失{{}}以上的，甲方应扣除违约金后支付余款。", "每日万分之三"),
        (f"{_LATE_INTEREST}；乙方逾期交货造成损失{{}}以上的，甲方应支付的违约金由乙方承担。", "每日万分之三"),
        (f"{_LATE_INTEREST}；乙方逾期交货造成损失{{}}以上的，导致甲方支付违约金的由乙方赔偿。", "每日万分之三"),
        # 费率与「违约金」在同一分句，叫法分得清
        ("甲方逾期付款的，每日违约金按{}的万分之三计算，不另支付利息。", "万分之三"),
    ],
)
def test_thousands_comma_adds_no_note(clause, rate, amount):
    for _, fields in _both_spellings(clause, rate, amount):
        assert "待核实" not in fields["interest_term"]["src"]


# 「金额不超过……元的」是分档条件，不是上限：后面的倍数不能一起去掉、直接写 LPR
@pytest.mark.parametrize("amount", ["100,000元", "100，000元"])
@pytest.mark.parametrize(
    "tail",
    ["的按", "整的按", "及以下的按", "或以下的按", "或者更少的按", "人民币的按", "（含）的按", "或以下部分按", "按", "的以", "或合同总价5%的部分按", "或合同总价5%的部分支付"],
)
def test_tier_condition_is_not_a_cap(tail, amount):
    clause = f"甲方逾期付款金额不超过{{}}{tail}同期贷款利率的1.5倍支付利息。"
    for _, fields in _both_spellings(clause, "同期贷款利率", amount):
        assert fields["interest_rate_basis"]["value"] is None


# 倍数在上限说法前面、或金额没写「元」：也不能当成上限的一部分去掉
@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期付款的，以同期贷款利率的1.5倍支付利息并以{}元为限。",
        "甲方逾期付款的，以同期贷款利率的1.5倍支付利息但不超过{}元为限。",
        "甲方逾期付款的，应以LPR的1.5倍支付违约金但最高不高于{}元为限。",
        "甲方逾期付款金额不超过¥{}部分按同期贷款利率的1.5倍支付利息。",
    ],
)
def test_cap_does_not_swallow_the_multiplier(clause):
    for _, fields in _both_spellings(clause, "同期贷款利率", "10,000"):
        assert fields["interest_rate_basis"]["value"] is None


# 上限取不干净的留给律师，不悄悄漏
@pytest.mark.parametrize("cap", ["以超过{}部分的5%为限", "累计{}为限"])
def test_unreadable_cap_is_left_to_the_lawyer(cap):
    for _, fields in _both_spellings(f"{_LATE_INTEREST}，{cap}。", "每日万分之三", "10,000元"):
        assert fields["penalty_cap"]["value"] is None


# 真上限里的百分比不是加成，照旧写 LPR
@pytest.mark.parametrize(
    "tail",
    ["整", "人民币", "/台", "为限", "（合同总价的5%）", "整（大写：壹万元整）", "且不超过合同总价的5%"],
)
def test_cap_after_loan_rate_is_not_an_adjustment(tail):
    for _, fields in _both_spellings(f"{_LATE_LOAN_RATE}，最高不超过{{}}{tail}。", "同期贷款利率", "10,000元"):
        assert fields["interest_rate_basis"]["value"] == LPR_INTEREST_BASIS and "待核实" not in fields["interest_term"]["src"]


@pytest.mark.parametrize(
    "text",
    ["逾期1,支付违约金", "第3，4条", "10，20日", "每日100，累计不超过5000元", "合同2024，100元", "12,3456元"],
)
def test_comma_between_other_numbers_still_splits(text):
    from app.services.derived_fields import _PART_RE, _sentence_parts

    parts = re.split("[，,]", text)
    assert _PART_RE.findall(text) == parts and _sentence_parts(text) == [parts]


# ── #400「逾期一日按……」没有「每」字：不当一次性违约金算金额；触发期限、「一次性」、乙方逾期的不变 ─────────
@pytest.mark.parametrize(
    ("clause", "rate", "cap"),
    [
        ("甲方逾期付款的，逾期一日按欠款的1%支付违约金。", "欠款的1%", ""),
        ("甲方逾期付款的，应按约定支付违约金。", "逾期一日按欠款的1%", ""),  # 条款原文没摘到这一句
        ("甲方逾期付款的，逾期一日按欠款的1%支付违约金，最高不超过合同总价的5%。", None, "，最高不超过合同总价的5%"),
        ("甲方逾期付款的，逾期一天，应按欠款的万分之五向乙方支付违约金。", "欠款的万分之五", ""),
        ("甲方逾期付款的，逾期壹日，甲方除应继续履行付款义务外，还应向乙方支付欠款1%的违约金。", "欠款1%", ""),
        # 抽出的费率与条款原文全角、半角写法不同
        ("甲方付款延误一（1）\n日的，按欠款的１％支付违约金。", "欠款的1%", ""),
        ("甲方逾期付款的，逾期一日按欠款的1%支付违约金。", "欠款的１％", ""),
        # 抽出的费率认不出标准：没法比对，照样不算金额
        ("甲方逾期付款的，逾期一日按欠款的1%支付违约金。", "按约定比例", ""),
        # 前面提到乙方，但逾期的是甲方
        ("甲方未按合同约定向乙方支付工程款逾期一日的，按欠款的1%支付违约金。", "欠款的1%", ""),
        ("乙方应按期完工，逾期一日按合同总价的万分之三支付违约金；甲方逾期一日按欠款的1%支付违约金。", "欠款的1%", ""),
        ("甲方应在收到乙方发票后7日内付款，逾期付款1日按欠款的1%支付违约金。", "欠款的1%", ""),
    ],
)
def test_issue_400_overdue_one_day_rate_falls_back_to_lpr(clause, rate, cap):
    fields = apply_derived_fields(_periodic_case(clause, rate))
    assert not is_lump_sum_penalty(fields)
    assert "penalty_amount" not in fields
    basis = fields["interest_rate_basis"]
    assert basis["value"] == LPR_INTEREST_BASIS
    assert "逾期一日" in basis["src"] and "（九）第 4 题" in basis["src"] and "待核实" in basis["src"]
    assert fields["penalty_cap"]["value"] == cap


@pytest.mark.parametrize(
    "clause",
    [
        "甲方逾期30日的，应支付合同总价5%的违约金。",
        "甲方逾期超过一日的，应支付合同总价5%的违约金。",
        "甲方逾期1日至30日的，应支付合同总价5%的违约金。",
        "甲方逾期一个月的，应支付合同总价5%的违约金。",
        "甲方逾期一日的，一次性支付合同总价5%的违约金。",
        "甲方逾期一日的，乙方有权书面催告，逾期超过30日的，应支付合同总价5%的违约金。",
        "甲方逾期一日的，乙方有权停工；甲方逾期付款的，应支付合同总价5%的违约金。",
        "甲方逾期一日的，乙方有权停工。甲方逾期付款的，应支付合同总价5%的违约金。",
        # 「逾期一日」后面的标准与抽出的费率不同：说的是乙方
        "乙方应按期完工，逾期一日按合同总价的万分之三支付违约金；甲方逾期付款的，应支付合同总价5%的违约金。",
    ],
)
def test_issue_400_lump_sum_unchanged(clause):
    fields = apply_derived_fields(_periodic_case(clause, "合同总价5%"))
    assert is_lump_sum_penalty(fields)
    assert fields["penalty_amount"]["value"] == 5000


def test_issue_400_standard_compared_as_a_whole():
    # 乙方的「1%」不是甲方「11%」的一部分：仍是一次性违约金，两个比例分不清、金额留给律师
    clause = "乙方应按期完工，逾期一日按合同总价的1%支付违约金；甲方逾期付款的，应支付合同总价11%的违约金。"
    fields = apply_derived_fields(_periodic_case(clause, "合同总价11%"))
    assert is_lump_sum_penalty(fields)
    assert fields["penalty_amount"]["value"] is None


@pytest.mark.parametrize(
    ("clause", "rate", "src"),
    [
        ("甲方逾期付款的，逾期一日支付违约金1，000元。", "违约金1000元", "可能是按期计付"),  # 千分位写法不同
        ("甲方每次逾期一日按欠款的1%支付违约金。", "欠款的1%", "按次触发"),  # 按次触发的不变，不套 LPR
    ],
)
def test_issue_400_left_to_lawyer(clause, rate, src):
    fields = apply_derived_fields(_periodic_case(clause, rate))
    assert "penalty_amount" not in fields
    basis = fields["interest_rate_basis"]
    assert basis["value"] is None and src in basis["src"]


def test_issue_400_lawyer_edited_penalty_amount_kept():
    # 律师改过的违约金金额照旧写进诉请
    fields = _periodic_case("甲方逾期付款的，逾期一日按欠款的1%支付违约金。", "欠款的1%")
    fields["penalty_amount"] = {"value": 3000, "src": "律师人工确认修改"}
    assert is_lump_sum_penalty(apply_derived_fields(fields))
    assert fields["penalty_amount"]["value"] == 3000


@pytest.mark.parametrize("arbitration", [False, True])
@pytest.mark.parametrize(
    ("standard", "calc"),
    [
        ("按欠款的1%支付违约金", f"按照⚠️ 待核实：{LPR_INTEREST_BASIS}计至实际付清之日止）"),
        ("支付违约金100元", "按照【待补充】计至实际付清之日止）"),
    ],
)
def test_issue_400_rendered(standard, calc, arbitration):
    # 端到端：请求、事实与理由两句都不出现按一次性算出的金额
    from app.services.complaint_renderer import render_complaint

    fields = _periodic_case(f"甲方逾期付款的，逾期一日{standard}。", None)
    if arbitration:
        fields["dispute_clause_text"] = {"value": "提交南京仲裁委员会仲裁", "src": "《虚构合同.pdf》第17条"}
    text = render_complaint(fields)
    assert text.startswith("仲 裁 申 请 书") is arbitration
    assert text.count(calc) == 2
    assert not re.search(r"违约金(?:⚠️ 待核实：)?¥", text)
