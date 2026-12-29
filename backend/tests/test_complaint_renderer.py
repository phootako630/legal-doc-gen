# complaint_renderer 单测：人民币大写 + 模板填槽 + 代码按状态贴标注
import copy
import re

import pytest

from app.services.complaint_renderer import (
    amount_to_chinese_rmb,
    fill_status,
    missing_fields,
    render_complaint,
)
from app.services.prompt_loader import load_prompt

TEMPLATE = (
    "款{{unpaid_amount}}；签订{{contract_sign_date}}；"
    "台数{{elevator_qty}}台；被告{{defendant_name}}；"
    "法院{{court_name}}人民法院；联系人{{contacts}}；条款{{payment_clause_text}}。"
)


# ── 人民币大写 ────────────────────────────────────────────────────────────
def test_rmb_integer_zheng():
    assert amount_to_chinese_rmb(894934) == "捌拾玖万肆仟玖佰叁拾肆元整"


def test_rmb_with_jiao():
    assert amount_to_chinese_rmb(638667.2) == "陆拾叁万捌仟陆佰陆拾柒元贰角"
    assert amount_to_chinese_rmb(256266.8) == "贰拾伍万陆仟贰佰陆拾陆元捌角"


def test_rmb_reconcile_sample_sum():
    # 审批表勾稽样例：638667.2 + 256266.8 = 894934
    assert amount_to_chinese_rmb(894934) == "捌拾玖万肆仟玖佰叁拾肆元整"


def test_rmb_zeros_and_sections():
    assert amount_to_chinese_rmb(0) == "零元整"
    assert amount_to_chinese_rmb(100) == "壹佰元整"
    assert amount_to_chinese_rmb(100000) == "壹拾万元整"
    assert amount_to_chinese_rmb(1000000) == "壹佰万元整"
    assert amount_to_chinese_rmb(10005) == "壹万零伍元整"
    assert amount_to_chinese_rmb(100000001) == "壹亿零壹元整"


def test_rmb_jiao_fen():
    assert amount_to_chinese_rmb(123.45) == "壹佰贰拾叁元肆角伍分"
    # 元与分之间需补零（角为 0）
    assert amount_to_chinese_rmb(100.05) == "壹佰元零伍分"


def test_rmb_parse_failure_returns_none():
    assert amount_to_chinese_rmb("无") is None
    assert amount_to_chinese_rmb(None) is None


# ── 渲染 + 标注 ───────────────────────────────────────────────────────────
def _fields(**overrides):
    base = {
        "total_amount": {"value": 894934, "src": "《审批表》"},
        "paid_amount": {"value": 638667.2, "src": "《审批表》"},
        "unpaid_amount": {"value": 256266.8, "src": "《审批表》"},
        "elevator_qty": {"value": 6, "src": "《审批表》"},
        "elevator_qty_by_approval": {"value": 6, "src": "《审批表》"},
        "elevator_qty_by_contract": {"value": 6, "src": "《合同》"},
        "elevator_qty_by_acceptance": {"value": 6, "src": "《验收报告》"},
        "contract_sign_date": {"value": "2023年5月1日", "src": "《审批表》"},
        "defendant_name": {"value": "北京虚构电梯工程有限公司", "src": "《审批表》"},
    }
    base.update(overrides)
    return base


def test_render_normal_fills_slots_with_amounts_and_dates():
    out = render_complaint(_fields(), TEMPLATE)
    # 金额只出数字（模板自带 ¥…元），日期不补零——对齐律师诉状模板
    assert "款256266.8；" in out
    assert "2023年5月1日" in out
    assert "台数6台" in out
    assert "北京虚构电梯工程有限公司" in out
    # 无冲突/OCR，不应出现标注
    assert "【高亮冲突" not in out
    assert "待核实" not in out


def test_render_missing_field_marks_placeholder():
    out = render_complaint(_fields(defendant_name={"value": None, "src": ""}), TEMPLATE)
    assert "被告【待补充】" in out
    # 模板中未提供的 court_name 也应为待补充
    assert "法院【待补充】人民法院" in out


def test_render_conflict_amount_is_highlighted():
    # 金额不勾稽 → unpaid_amount 冲突（900000 ≠ 638667.2 + 256266.8）
    out = render_complaint(
        _fields(total_amount={"value": 900000, "src": "《审批表》"}), TEMPLATE
    )
    assert "【高亮冲突：256266.8】" in out


def test_render_ocr_source_marks_uncertain():
    out = render_complaint(
        _fields(
            defendant_name={
                "value": "虚构电梯",
                "src": "《合同.pdf》（OCR识别，请核实）",
            }
        ),
        TEMPLATE,
    )
    assert "⚠️ 待核实：虚构电梯" in out


def test_render_qty_without_acceptance_not_filled():
    # 没有验收报告台数（审批表 6 台 vs 合同 5 台）：签约台数不能证明已验收，不写进「N 台均于……验收合格」，
    # 留【待补充】由 qty_check 断点请律师确认（#168 复审）
    out = render_complaint(
        _fields(
            elevator_qty_by_contract={"value": 5, "src": "《合同》"},
            elevator_qty_by_acceptance={"value": None, "src": ""},
        ),
        TEMPLATE,
    )
    assert "台数【待补充】台" in out


def test_render_qty_without_acceptance_lawyer_confirmed_not_highlighted():
    # 没有验收报告、审批表 6 台 vs 合同 5 台：律师确认过台数（含审核页手改）即不算冲突，
    # 起诉状不标高亮冲突（维护者决定，#213；律师未明确，待确认单（十一）第 15 题）；律师清空台数时仍按未确认，留【待补充】
    no_report = {
        "elevator_qty_by_contract": {"value": 5, "src": "《合同》"},
        "elevator_qty_by_acceptance": {"value": None, "src": ""},
    }
    for src in ("律师确认", "律师确认修改", "律师人工确认修改"):
        out = render_complaint(
            _fields(**no_report, elevator_qty={"value": "5", "src": src}), TEMPLATE
        )
        assert "台数5台" in out and "【高亮冲突" not in out
    cleared = _fields(**no_report, elevator_qty={"value": None, "src": "律师人工确认修改"})
    assert "台数【待补充】台" in render_complaint(cleared, TEMPLATE)


def test_render_qty_follows_acceptance_report():
    # 律师规则：以验收报告台数为准；审批表与合同一致（6）而报告为 5 → 写 5 并标待核实
    out = render_complaint(
        _fields(elevator_qty_by_acceptance={"value": 5, "src": "《验收报告》"}),
        TEMPLATE,
    )
    assert "台数⚠️ 待核实：5台" in out
    assert "【高亮冲突" not in out


def test_render_mark_fills_wraps_values():
    out = render_complaint(_fields(), TEMPLATE, mark_fills=True)
    assert "款⟦256266.8⟧；" in out
    assert "被告⟦北京虚构电梯工程有限公司⟧" in out


def test_render_uses_real_template_when_none():
    # 不传模板时读取 prompts/complaint-template.md，应含标题与落款
    out = render_complaint(_fields())
    assert out.startswith("民 事 起 诉 状")
    assert "此致" in out
    assert "诉讼请求：" in out and "事实和理由：" in out
    # 未知占位符不应残留
    assert "{{" not in out


def test_render_contacts_list_formatted():
    contacts = [
        {
            "name": {"value": "李四", "src": "《审批表》"},
            "phone": {"value": "13800000000", "src": "《审批表》"},
        },
        {
            "name": {"value": "李四", "src": "《审批表》"},
            "phone": {"value": None, "src": ""},
        },
    ]
    out = render_complaint(_fields(contacts=contacts), TEMPLATE)
    assert "联系人李四 13800000000；李四；" in out


def test_render_contacts_missing_marks_placeholder():
    out = render_complaint(_fields(contacts=[]), TEMPLATE)
    assert "联系人【待补充】；" in out


def test_render_clause_text_trailing_punct_not_doubled():
    out = render_complaint(
        _fields(
            payment_clause_text={"value": "验收后30日内付清。", "src": "《审批表》"}
        ),
        TEMPLATE,
    )
    assert "条款验收后30日内付清。" in out
    assert "。。" not in out


# ── 填写值里的换行、首尾空白、自带的 ⟦⟧（审核页粘贴、识别断行）────────────────────
@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("defendant_address", "虚构大街 \r\n 1号", "\n住址：⟦虚构大街1号⟧\n"),
        ("defendant_address", "虚构大街1号\u2028A座", "\n住址：⟦虚构大街1号A座⟧\n"),
        ("defendant_address", "虚构大厦—\x0b“A”座…\x851楼", "\n住址：⟦虚构大厦—“A”座…1楼⟧\n"),
        # 两侧都不是中文：补空格，两个号码不拼成一个
        ("plaintiff_phone", "025-00000000\n025-11111111", "\n电话：⟦025-00000000 025-11111111⟧\n"),
        ("defendant_name", "Fictional\r\nElevator Ltd", "\n被告：⟦Fictional Elevator Ltd⟧\n"),
        # 值在句子中间，末尾或前面带换行
        ("contract_no", "XG0000001\n", "（合同编号：⟦XG0000001⟧），约定"),
        ("plaintiff_name_final", "\n虚构电梯有限公司", "\n原告：⟦虚构电梯有限公司⟧\n"),
        # 措辞字段不包 ⟦⟧，同样不能断段
        ("debt_term", "剩余\n合同款", "支付剩余合同款¥⟦256266.8⟧元；"),
        ("payment_clause_text", "验收后付至100%\r30日内付清", "验收后付至100%30日内付清"),
        ("defendant_credit_code", "9132\n", "\n统一社会信用代码：⟦【高亮冲突：9132】⟧\n"),
        ("defendant_name", " \n ", "\n被告：⟦【待补充】⟧\n"),
        ("defendant_name", "南京虚构⟧\n⟦置业", "\n被告：⟦南京虚构置业⟧\n"),
    ],
)
def test_render_fill_values_stay_on_one_line(key, value, expected):
    out = render_complaint({**_SAMPLE, key: {"value": value, "src": "律师填写"}}, mark_fills=True)
    assert expected in out
    # 模板每行就是一段：值里带换行，全文行数也不变（splitlines 认得各种换行符）
    assert len(out.splitlines()) == len(render_complaint(_SAMPLE).splitlines())


@pytest.mark.parametrize("line_break", ["\n", "\r", "\x0b", "\u2028"])
def test_render_clause_item_no_after_any_line_break_dropped(line_break):
    # 编号没去掉就并行，会和前面的金额拼成「1000002.」
    clause = {"value": f"验收后支付100000{line_break}2. 移交后付清", "src": "《合同》"}
    out = render_complaint(_fields(payment_clause_text=clause), TEMPLATE)
    assert "条款验收后支付100000移交后付清。" in out


@pytest.mark.parametrize(
    ("key", "value", "src", "expected"),
    [
        ("defendant_name", "⟦⟧", "律师填写", "\n被告：⟦【待补充】⟧\n"),
        ("defendant_name", "\x00", "律师填写", "\n被告：⟦【待补充】⟧\n"),
        ("defendant_name", "\u200b", "律师填写", "\n被告：⟦【待补充】⟧\n"),
        # 方向控制符：从网页或 PDF 复制时会带上，看不见
        ("defendant_name", "\u202c", "律师填写", "\n被告：⟦【待补充】⟧\n"),
        ("defendant_name", "\u2066\u2069", "律师填写", "\n被告：⟦【待补充】⟧\n"),
        ("defendant_name", "⟦⟧", "《合同》（扫描件）OCR", "\n被告：⟦【待补充】⟧\n"),
        ("dispute_clause_text", "。", "《合同》", "约定，⟦【待补充】⟧。"),
    ],
)
def test_render_value_empty_after_cleanup_counts_as_missing(key, value, src, expected):
    fields = {**_SAMPLE, key: {"value": value, "src": src}}
    assert expected in render_complaint(fields, mark_fills=True)
    assert key in fill_status(fields)[1]


def test_render_contact_empty_after_cleanup_is_missing():
    contacts = [{"name": {"value": "⟦⟧", "src": "律师填写"}, "phone": {"value": None, "src": ""}}]
    assert "联系人【待补充】；" in render_complaint(_fields(contacts=contacts), TEMPLATE)


def test_render_contact_values_stay_on_one_line():
    contacts = [
        {"name": {"value": "李\n四\n", "src": "律师填写"}, "phone": {"value": "13800000000\n", "src": "律师填写"}},
        {"name": {"value": "\n", "src": "律师填写"}, "phone": {"value": None, "src": ""}},
    ]
    out = render_complaint(_fields(contacts=contacts), TEMPLATE)
    assert "联系人李四 13800000000；条款" in out


def test_render_mark_fills_drops_stray_fill_marks_in_values():
    fields = {
        **_SAMPLE,
        "defendant_name": {"value": "南京⟧虚构⟦置业", "src": "律师填写"},
        "debt_term": {"value": "剩余⟦合同款", "src": "律师填写"},
    }
    out = render_complaint(fields, mark_fills=True)
    assert "被告：⟦南京虚构置业⟧\n" in out and "支付剩余合同款¥⟦" in out


# ── 律师样例全文回归：以律师诉状模板（样例案件，已脱敏）的真实取值渲染 ─────────────
_SAMPLE = {
    "plaintiff_name_final": {
        "value": "某电梯（中国）有限公司江苏分公司",
        "src": "《审批表》合同分公司",
    },
    "plaintiff_credit_code": {"value": "91320100000000000X", "src": "律师填写"},
    "plaintiff_person_in_charge": {"value": "张三，总经理", "src": "律师填写"},
    "plaintiff_address": {
        "value": "江苏省南京市鼓楼区某路1号101室",
        "src": "律师填写",
    },
    "plaintiff_phone": {"value": "025-00000000", "src": "律师填写"},
    "defendant_name": {
        "value": "南京某置业有限公司",
        "src": "《审批表》合同买方名称",
    },
    "defendant_credit_code": {"value": "91320114MA0000000H", "src": "企查查"},
    "defendant_legal_rep": {"value": "王五", "src": "企查查"},
    "defendant_address": {
        "value": "南京市雨花台区某街道某大街1号",
        "src": "企查查",
    },
    "contacts": [
        {
            "name": {"value": "李四", "src": "《审批表》"},
            "phone": {"value": "13800000000", "src": "《审批表》"},
        }
    ],
    "contract_sign_date": {"value": "2024-02-26", "src": "《合同》封面"},
    "contract_title": {
        "value": "南京某某二期电梯安装工程合同",
        "src": "《合同》封面",
    },
    "contract_no": {"value": "AH0000001", "src": "《审批表》"},
    "elevator_qty": {"value": 14, "src": "《审批表》情况说明"},
    "elevator_qty_by_contract": {"value": 14, "src": "《合同》协议书"},
    "elevator_qty_by_acceptance": {"value": 14, "src": "《验收报告》按设备代码计数"},
    "total_amount": {"value": 894934, "src": "《审批表》合同总额"},
    "paid_amount": {"value": 638667.2, "src": "《审批表》已付款"},
    "unpaid_amount": {"value": 256266.8, "src": "《审批表》未付款金额"},
    # 律师样例没写质保期句：欠款不含质保金（读不到时质保期句会写出并留【待补充】，用户决定 2026-12-09）
    "retention_unpaid_amount": {"value": "0.00元", "src": "《审批表》未付款项构成-质保金"},
    "acceptance_latest_date": {"value": "2024年10月25日", "src": "《验收报告》"},
    "payment_clause_location": {"value": "第二十八章", "src": "《合同》"},
    "payment_clause_text": {
        "value": "电梯安装完成后，30个工作日内支付合同总价的60%；电梯验收合格、移交并办理结算手续后支付至合同总价的100%",
        "src": "《合同》",
    },
    "dispute_clause_location": {
        "value": "第二十章第1.1条及第一条第2款",
        "src": "《合同》",
    },
    "dispute_clause_text": {
        "value": "履行合同时发生争议，协商、调解不成的，双方向工程所在地的当地法院提起诉讼。",
        "src": "《合同》",
    },
    "project_site": {
        "value": "江苏省南京市雨花台区某某二期项目",
        "src": "《验收报告》",
    },
}


def test_render_lawyer_sample_matches_template_wording():
    out = render_complaint(_SAMPLE)
    for expected in [
        "原告：某电梯（中国）有限公司江苏分公司",
        "联系人：李四 13800000000",
        "1、判令被告向原告支付剩余合同款¥256266.8元；",
        ("2、判令被告向原告支付逾期付款利息（以¥256266.8元为基数，自起诉之日起，"
        "按照全国银行间同业拆借中心公布的一年期贷款市场报价利率计至实际付清之日止）；"),
        ("2024年2月26日，原、被告双方签订了《南京某某二期电梯安装工程合同》"
        "（合同编号：AH0000001），约定原告负责安装14台电梯，合同总价为¥894934元。"),
        # 确认单（五）第 3 题：只引用欠款对应的付款节点，照抄原文
        "依据合同第二十八章约定，“电梯验收合格、移交并办理结算手续后支付至合同总价的100%”。",
        # 确认单（五）第 6 题：合同未约定移交物业 → 移交被告
        "案涉合同项下14台电梯均于2024年10月25日前验收合格。案涉电梯已全部移交被告并办理结算，",
        # 确认单（五）第 5 题：写出应付金额（已付 + 欠款）
        "100%合同款¥894934元，但被告",
        # 确认单（五）第 4 题：占合同款比例默认不写
        "仅支付了¥638667.2元，尚欠剩余合同款¥256266.8元未付",
        ("依据案涉合同第二十章第1.1条及第一条第2款约定，履行合同时发生争议，"
        "协商、调解不成的，双方向工程所在地的当地法院提起诉讼。因工程所在地为"
        "江苏省南京市雨花台区某某二期项目，属南京市雨花台区法院辖区，"
        "故原告向南京市雨花台区人民法院提起诉讼。"),
        "此致\n南京市雨花台区人民法院",
    ]:
        # 去掉待核实标注后比对正文措辞（导出 Word 时前端同样会去掉标注）
        assert expected in out.replace("⚠️ 待核实：", ""), expected
    # 系统生成的管辖句与推定法院一律标待核实，交律师确认
    assert "。⚠️ 待核实：因工程所在地为" in out
    assert "此致\n⚠️ 待核实：南京市雨花台区人民法院" in out
    assert "{{" not in out and "【待补充】" not in out


def test_render_clause_text_tidied_into_one_sentence():
    # OCR 摘录带条目编号、换行与插入的空格 → 起诉状里是连贯一句（换行会被导出成新段落）
    raw = (
        "1. 进度款：安装完成后，30 个工作日内支付合同总价的 60%；\n"
        "2. 验收款：验收合格后，30 个工作日内支付合同总价的 20%。"
    )
    out = render_complaint(
        _fields(payment_clause_text={"value": raw, "src": "《审批表》"}), TEMPLATE
    )
    assert (
        "条款进度款：安装完成后，30个工作日内支付合同总价的60%；"
        "验收款：验收合格后，30个工作日内支付合同总价的20%。"
    ) in out


def test_render_clause_keeps_article_numbers():
    out = render_complaint(
        _fields(
            payment_clause_text={"value": "按第1.1条约定付款。", "src": "《审批表》"}
        ),
        TEMPLATE,
    )
    assert "条款按第1.1条约定付款。" in out


def test_render_arbitration_becomes_application():
    # 律师补充确认单第 6 题：约定仲裁 → 整篇改为仲裁申请书
    fields = dict(_SAMPLE)
    fields["dispute_clause_text"] = {
        "value": "提交南京仲裁委员会仲裁",
        "src": "《合同》",
    }
    out = render_complaint(fields).replace("⚠️ 待核实：", "")
    assert out.startswith("仲 裁 申 请 书")
    assert "申请人：某电梯（中国）有限公司江苏分公司" in out
    assert "被申请人：南京某置业有限公司" in out
    assert "仲裁请求：" in out and "诉讼请求" not in out
    assert "1、裁决被申请人向申请人支付剩余合同款" in out
    assert "申请人、被申请人双方签订了" in out
    assert "3、裁决被申请人承担本案全部的仲裁费用。" in out
    assert "故申请人向南京仲裁委员会提请仲裁。" in out
    assert "此致\n南京仲裁委员会" in out
    assert "贵委" in out and "贵院" not in out
    # 填入的值不被替换（原告名称里没有「原告」二字，这里验证替换只作用于模板文字）
    assert "原告" not in out


def test_render_sale_contract_hq_legal_rep_label():
    fields = dict(_SAMPLE)
    fields["contract_type"] = {"value": "买卖合同", "src": "《审批表》"}
    out = render_complaint(fields)
    assert "\n法定代表人：张三，总经理\n" in out
    assert "约定原告负责供货14台电梯" in out
    assert "双方对产品价格、付款方式" in out


# ── 台数带「台」字（#561）：模板自带「台」，写进正文时去掉末尾的「台」，字段保留原值 ─────────────
_QTY_SENTENCES = {
    "elevator_qty": "案涉合同项下{}台电梯均于",
    "elevator_qty_contract": "约定原告负责安装{}台电梯，",
}


def test_every_template_slot_before_tai_is_covered():
    # 模板以后再有「{{…}}台」的填空，也要去掉末尾的「台」：加进 complaint_renderer._QTY_KEYS 和这里
    slots = re.findall(r"\{\{(\w+)\}\}\s*台", load_prompt("complaint-template.md"))
    assert set(slots) == set(_QTY_SENTENCES)


@pytest.mark.parametrize("key", _QTY_SENTENCES)
@pytest.mark.parametrize(
    ("value", "shown"),
    [
        ("13台", "13"),
        (" 13 台 ", "13"),
        ("13\u3000台\n", "13"),
        ("十三台", "十三"),
        ("13台台", "13"),
        (13, "13"),
        ("13", "13"),
        # 不解析数字：parse_qty 会拼成 1315
        ("13或15", "13或15"),
        ("13或15台", "13或15"),
        # 末尾不是「台」的照原样
        ("13台（含1台VGE）", "13台（含1台VGE）"),
    ],
)
def test_render_qty_drops_trailing_tai_and_keeps_field_value(key, value, shown):
    fields = {**_SAMPLE, key: {"value": value, "src": "律师人工确认修改"}}
    before = copy.deepcopy(fields)
    out = render_complaint(fields, mark_fills=True)
    assert _QTY_SENTENCES[key].format(f"⟦{shown}⟧") in out
    assert key not in fill_status(fields)[1]
    assert fields == before


@pytest.mark.parametrize("key", _QTY_SENTENCES)
@pytest.mark.parametrize("value", ["台", " 台 "])
def test_render_qty_with_only_tai_is_missing(key, value):
    fields = {**_SAMPLE, key: {"value": value, "src": "律师人工确认修改"}}
    before = copy.deepcopy(fields)
    out = render_complaint(fields, mark_fills=True)
    assert _QTY_SENTENCES[key].format("⟦【待补充】⟧") in out
    # 就绪度与预览页的【待补充】清单同样算缺失
    assert key in fill_status(fields)[1] and key in missing_fields(fields)
    assert fields == before


@pytest.mark.parametrize("key", _QTY_SENTENCES)
def test_render_qty_uncertain_mark_stays_before_number(key):
    fields = {**_SAMPLE, key: {"value": "13台", "src": "律师人工确认修改，待核实"}}
    assert _QTY_SENTENCES[key].format("⚠️ 待核实：13") in render_complaint(fields)


def test_render_qty_conflict_mark_wraps_number_only():
    # 中文数字校验认不出，审批表与合同台数又不一致：仍标冲突，标记里不带「台」
    fields = {
        **_SAMPLE,
        "elevator_qty_by_approval": {"value": 6, "src": "《审批表》"},
        "elevator_qty_by_contract": {"value": 5, "src": "《合同》"},
        "elevator_qty_by_acceptance": {"value": None, "src": ""},
        "elevator_qty": {"value": "十三台", "src": "律师确认"},
    }
    assert "案涉合同项下【高亮冲突：十三】台电梯均于" in render_complaint(fields)


def test_render_arbitration_qty_drops_trailing_tai():
    fields = {
        **_SAMPLE,
        "dispute_clause_text": {"value": "提交南京仲裁委员会仲裁", "src": "《合同》"},
        "elevator_qty": {"value": "13台", "src": "律师确认"},
        "elevator_qty_contract": {"value": "十三台", "src": "律师人工确认修改"},
    }
    out = render_complaint(fields)
    assert out.startswith("仲 裁 申 请 书")
    assert "约定申请人负责安装十三台电梯，" in out and "案涉合同项下13台电梯均于" in out
