# 抽取后的律师规则把关 + 质保金断点（律师确认单第 5、8、9 题）
import asyncio
from unittest.mock import AsyncMock

from app.agent import nodes as nodes_mod
from app.agent.runner import run_analyze, run_resume
from app.services.extraction import apply_rule_guards


def test_defendant_address_from_approval_form_dropped():
    fields = {
        "defendant_address": {
            "value": "南京市秦淮区某路",
            "src": "《诉讼审批表.pdf》买方单位地址",
        },
        "defendant_legal_rep": {"value": "某人", "src": "《诉讼审批表.pdf》法定代表人"},
    }
    apply_rule_guards(fields)
    assert fields["defendant_address"]["value"] is None
    assert "工商登记" in fields["defendant_address"]["src"]
    assert fields["defendant_legal_rep"]["value"] is None


def test_defendant_address_from_other_source_moved_to_reference():
    # 确认单第 5 题：被告住址只用工商登记信息。验收报告上的「使用单位地址」不写进起诉状、不推断法院，
    # 挪到参考地址供审核页查看（确认单（九）第 2 题选 C）
    fields = {
        "defendant_address": {"value": "南京市雨花台区某路", "src": "《电梯监督检验报告1.pdf》第1页使用单位地址"}
    }
    apply_rule_guards(fields)
    assert fields["defendant_address"]["value"] is None
    assert "工商登记" in fields["defendant_address"]["src"]
    assert fields["defendant_address_ref"] == {
        "value": "南京市雨花台区某路",
        "src": "《电梯监督检验报告1.pdf》第1页使用单位地址",
    }


def test_defendant_address_from_contract_stamp_page_moved_to_reference():
    # 合同盖章页的甲方地址也不是工商登记信息：清空，挪到参考地址
    fields = {
        "defendant_address": {"value": "虚构市虚构区某路1号", "src": "《电梯安装合同.pdf》第6页盖章页甲方地址"},
        "defendant_legal_rep": {"value": "王某某", "src": "《电梯安装合同.pdf》第6页甲方法定代表人"},
    }
    apply_rule_guards(fields)
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == "虚构市虚构区某路1号"
    # 法定代表人同样只用工商登记信息，合同上的清空（法定代表人没有参考栏）
    assert fields["defendant_legal_rep"]["value"] is None
    assert "工商登记" in fields["defendant_legal_rep"]["src"]


def test_defendant_address_without_source_dropped():
    # 说不出来源的值不能当工商登记信息
    fields = {"defendant_address": {"value": "虚构市虚构区某路1号", "src": ""}}
    apply_rule_guards(fields)
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == "虚构市虚构区某路1号"


def test_defendant_info_from_business_registry_query_kept():
    # 工商查询结果 / 截图（企查查、爱企查、启信宝、天眼查、公示系统）与营业执照算工商登记信息，照留
    for filename in (
        "被告企查查信息.pdf",
        "虚构置业有限公司（爱企查）.png",
        "启信宝截图.jpg",
        "天眼查工商信息.pdf",
        "国家企业信用信息公示系统查询结果.pdf",
        "被告营业执照.pdf",
        "被告工商登记信息.docx",
    ):
        fields = {
            "defendant_address": {"value": "虚构市虚构区某路1号", "src": f"《{filename}》第1页住所"},
            "defendant_legal_rep": {"value": "王某某", "src": f"《{filename}》第1页法定代表人"},
        }
        apply_rule_guards(fields)
        assert fields["defendant_address"]["value"] == "虚构市虚构区某路1号", filename
        assert fields["defendant_legal_rep"]["value"] == "王某某", filename
        assert "defendant_address_ref" not in fields, filename


def test_registry_keyword_outside_filename_does_not_count():
    # 出处带文件名时只看文件名：模型在合同出处后面写「工商登记」字样不算工商登记来源；
    # 文件名里的「工商银行」（付款回单）也不算
    fields = {
        "defendant_address": {"value": "虚构市虚构区某路1号", "src": "《电梯安装合同.pdf》甲方地址（与工商登记一致）"},
        "defendant_legal_rep": {"value": "王某某", "src": "《工商银行付款回单.pdf》付款人"},
    }
    apply_rule_guards(fields)
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_legal_rep"]["value"] is None


def test_lawyer_written_defendant_info_kept():
    # 律师写回的值（出处以「律师」开头）不清空，哪怕律师照抄的是合同上的地址
    fields = {
        "defendant_address": {"value": "虚构市虚构区某路1号", "src": "律师人工确认修改"},
        "defendant_legal_rep": {"value": "王某某", "src": "律师确认修改"},
    }
    apply_rule_guards(fields)
    assert fields["defendant_address"] == {"value": "虚构市虚构区某路1号", "src": "律师人工确认修改"}
    assert fields["defendant_legal_rep"] == {"value": "王某某", "src": "律师确认修改"}
    assert "defendant_address_ref" not in fields


def test_other_source_address_does_not_overwrite_existing_reference():
    # 已有参考地址（审批表买方地址）时，合同地址不覆盖它，照样从被告住址里清掉
    fields = {
        "defendant_address": {"value": "某省某市甲区某路1号", "src": "《电梯安装合同.pdf》第6页盖章页甲方地址"},
        "defendant_address_ref": {"value": "某省某市乙区某路2号", "src": "《审批表.pdf》买方单位地址"},
    }
    apply_rule_guards(fields)
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"] == {"value": "某省某市乙区某路2号", "src": "《审批表.pdf》买方单位地址"}


def test_payment_summary_marked_ai():
    fields = {
        "payment_clause_summary": {
            "value": "安装完成后付60%",
            "src": "《合同.pdf》第二十八章",
        }
    }
    apply_rule_guards(fields)
    apply_rule_guards(fields)  # 幂等
    assert fields["payment_clause_summary"]["src"].count("AI 归纳，待核实") == 1


def test_retention_pauses_then_sets_ratio(monkeypatch):
    extracted = {
        "retention_ratio": {"value": "5%", "src": "《合同》"},
        "retention_clause_text": {
            "value": "质保期满一年支付2%，满二年支付3%",
            "src": "《合同》",
        },
        "retention_unpaid_amount": {"value": "0.00元", "src": "《审批表》"},
    }
    monkeypatch.setattr(
        nodes_mod,
        "chat",
        AsyncMock(side_effect=[extracted, "无\n---HIGHLIGHT---\n"]),
    )
    state = asyncio.run(run_analyze([{"filename": "审批表.pdf", "text": "x"}], True))
    assert state.pending is not None
    assert state.pending.kind == "confirm"
    assert state.pending.field_keys == ["payable_ratio"]
    assert state.pending.options == ["100%", "97%", "95%"]
    assert "0.00元" in state.pending.question

    resumed = asyncio.run(run_resume(state.run_id, {"payable_ratio": "97%"}))
    assert resumed.pending is None
    assert resumed.extracted_fields["payable_ratio"]["value"] == "97%"


def test_no_retention_no_pause(monkeypatch):
    extracted = {"retention_ratio": {"value": "无", "src": "《合同》"}}
    monkeypatch.setattr(
        nodes_mod,
        "chat",
        AsyncMock(side_effect=[extracted, "无\n---HIGHLIGHT---\n"]),
    )
    state = asyncio.run(run_analyze([{"filename": "审批表.pdf", "text": "x"}], True))
    assert state.pending is None
    assert state.extracted_fields["payable_ratio"]["value"] == "100%"


def test_approval_defendant_address_kept_as_reference():
    # 审批表买方地址不写进起诉状、也不推断法院，只挪到 defendant_address_ref 供审核页参考（确认单（九）第 2 题选 C）
    from app.services.extraction import apply_rule_guards

    fields = {"defendant_address": {"value": "某省某市某区某路1号", "src": "《审批表.pdf》买方单位地址"}}
    apply_rule_guards(fields)
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == "某省某市某区某路1号"


def test_approval_defendant_address_does_not_overwrite_existing_reference():
    # 已有参考地址（如合同盖章页甲方地址）时不被审批表地址覆盖；审批表地址照样从被告住址里清掉
    fields = {
        "defendant_address": {"value": "某省某市甲区某路1号", "src": "《审批表.pdf》买方单位地址"},
        "defendant_address_ref": {"value": "某省某市乙区某路2号", "src": "《合同.pdf》第5页盖章页甲方地址"},
    }
    apply_rule_guards(fields)
    assert fields["defendant_address"]["value"] is None
    assert fields["defendant_address_ref"]["value"] == "某省某市乙区某路2号"


def test_contacts_source_rule_lives_in_extraction_prompt():
    # 联系人取哪一栏没有代码把关，只靠抽取提示词：取审批表「联系人」「联系电话」，不取「甲方收款联系人」
    # （律师未明确，待确认单（十一）第 17 题）。改提示词时这条规则不能丢
    from app.services.prompt_loader import read_template

    line = next(ln for ln in read_template("prompt-a-extract.md").splitlines() if ln.startswith("- `contacts`"))
    assert "审批表「联系人」「联系电话」" in line and "不取「甲方收款联系人」" in line


def test_defendant_address_ref_prompt_says_reference_only():
    # 参考地址只在审核页供律师参考、不推断法院（确认单（九）第 2 题选 C）；被告住址只取工商登记信息（确认单第 5 题）。
    # 提示词曾写「只供系统推断被告所在地法院」，与规则相反
    from app.services.prompt_loader import read_template

    lines = read_template("prompt-a-extract.md").splitlines()
    ref = next(ln for ln in lines if ln.startswith("- `defendant_address_ref`"))
    assert "只在审核页供律师参考，不写进起诉状、也不用来推断法院" in ref and "推断被告所在地法院" not in ref
    rep = next(ln for ln in lines if ln.startswith("- `defendant_legal_rep` / `defendant_address`"))
    assert "只取企查查、爱企查、启信宝等工商查询结果或截图" in rep and "填进 `defendant_address_ref`" in rep


def test_acceptance_date_from_approval_marked_uncertain():
    from app.services.extraction import apply_rule_guards

    fields = {
        "acceptance_latest_date": {"value": "2022年12月26日", "src": "《审批表.pdf》政府验收时间"}
    }
    apply_rule_guards(fields)
    assert "待核实" in fields["acceptance_latest_date"]["src"]


def test_report_numbers_with_parentheses_are_counted():
    # 检验机构编号带括号（「WJ-TJ(3110)-2023-01211」）：之前不认括号，20 份报告一份都数不出来
    from app.services.extraction import count_acceptance_units

    text = "\n".join(
        f"电梯监督检验报告\n报告编号：XX-TJ(3110)-2023-{n:05d}\n设备品种" for n in range(1, 4)
    ) + "\n报告编号：XX-TJ（3110）-2024-00001\n"
    counted = count_acceptance_units(
        [{"identified_type": "验收报告", "filename": "报告.pdf", "text": text}]
    )
    assert counted is not None and counted[0] == 4


def test_acceptance_units_prefer_equipment_codes_over_report_numbers():
    # 文本里有设备代码就按不同设备代码数，台数不取报告编号数（2 个设备代码、3 个报告编号 → 仍是 2 台）；
    # 报告编号多于设备代码，可能有报告没认出设备代码：出处标可能不全、待核实（#209）
    from app.services.extraction import count_acceptance_units

    text = (
        "报告编号：XX-2024-00001\n设备代码：31104401002024000001\n"
        "报告编号：XX-2024-00002\n设备代码：31104401002024000002\n"
        "报告编号：XX-2024-00003\n"
    )
    counted = count_acceptance_units(
        [{"identified_type": "验收报告", "filename": "报告.pdf", "text": text}]
    )
    assert counted is not None and counted[0] == 2
    assert "按设备代码计数" in counted[1]
    assert "可能不全，待核实" in counted[1]
    assert "《报告.pdf》报告编号 3 个、设备代码 2 个" in counted[1]


def _report_file(name: str, text: str) -> dict:
    return {"identified_type": "验收报告", "filename": name, "text": text}


def test_acceptance_units_codes_match_report_numbers_no_hint():
    # 每份报告的报告编号与设备代码一一对应（封面、首页各写一次同一编号）：不提示
    from app.services.extraction import count_acceptance_units

    files = [
        _report_file(f"报告{n}.pdf", f"报告编号：XX-2024-0000{n}\n设备代码：3110440100202400000{n}\n报告编号：XX-2024-0000{n}\n")
        for n in (1, 2)
    ]
    counted = count_acceptance_units(files)
    assert counted == (2, "《报告1.pdf》、《报告2.pdf》按设备代码计数：共 2 个不同设备代码（代码计数）")


def test_acceptance_units_hint_names_report_without_code():
    # 三份文字版报告分三个文件，第三份的设备代码行版式不同没认出：台数仍按设备代码 2 台，点名第三份
    from app.services.extraction import count_acceptance_units

    files = [
        _report_file("报告1.pdf", "报告编号：XX-2024-00001\n设备代码：31104401002024000001"),
        _report_file("报告2.pdf", "报告编号：XX-2024-00002\n设备代码：31104401002024000002"),
        _report_file("报告3.pdf", "报告编号：XX-2024-00003\n设备注册代码 3110 4401 0020 2400 0003"),
    ]
    qty, src = count_acceptance_units(files)
    assert qty == 2
    assert src.endswith("；《报告3.pdf》报告编号 1 个、设备代码 0 个，有报告没认出设备代码，台数可能不全，待核实")
    assert "报告1.pdf》报告编号" not in src


def test_uncoded_report_note_parenthesized():
    # 汇总出处里括在对应那一项后面用（nodes._merge_acceptance_qty）：有提示加全角括号，没提示仍是空串
    from app.services.extraction import uncoded_report_note

    uncoded = [_report_file("报告1.pdf", "报告编号：XX-2024-00001\n设备代码：31104401002024000001\n报告编号：XX-2024-00002")]
    plain = uncoded_report_note(uncoded)
    assert plain.endswith("台数可能不全，待核实")
    assert uncoded_report_note(uncoded, parenthesized=True) == f"（{plain}）"
    matched = [_report_file("报告1.pdf", "报告编号：XX-2024-00001\n设备代码：31104401002024000001")]
    assert uncoded_report_note(matched, parenthesized=True) == ""


def test_acceptance_units_hint_ignores_bracket_width():
    # 同一报告编号在封面写半角括号、首页写全角括号：算一个编号，不提示
    from app.services.extraction import count_acceptance_units

    text = "报告编号：WJ-TJ(3110)-2023-01211\n设备代码：31104401002024000001\n报告编号：WJ-TJ（3110）-2023-01211"
    qty, src = count_acceptance_units([_report_file("报告.pdf", text)])
    assert qty == 1 and "待核实" not in src


def test_acceptance_units_by_report_numbers_no_hint():
    # 一个设备代码都没认出：按报告编号计数，不提示
    from app.services.extraction import count_acceptance_units

    qty, src = count_acceptance_units([_report_file("报告.pdf", "报告编号：XX-2024-00001\n报告编号：XX-2024-00002")])
    assert qty == 2 and "按报告编号计数" in src and "待核实" not in src