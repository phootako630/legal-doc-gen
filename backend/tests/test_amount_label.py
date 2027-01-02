# 金额等价命中要看旁边的栏名（#303）：数值相等、但旁边写的是另一栏的，不算命中。金额、名称均为虚构
import unicodedata

import pytest

from app.services.amount_label import amount_kind, beside_own_label
from app.services.anchoring import anchor_value, field_value_kind
from app.services.extraction import enrich_provenance

_TOTAL, _PAID, _UNPAID, _RETENTION = "total_amount", "paid_amount", "unpaid_amount", "retention_unpaid_amount"


def _hit(key: str, value, source: str) -> bool:
    return anchor_value(value, source, field_value_kind(key)).hit


def test_unpaid_missing_decimals_is_not_verified_by_equal_paid_amount():
    # issue 的例子：未付款 45,000.50 读成 45000，同页已付款正好是 45,000.00
    source = "已付款金额：45,000.00\n未付款金额：45,000.50"
    assert _hit(_UNPAID, "45000", source) is False
    assert _hit(_PAID, "45000", source) is True
    # 两栏对调：丢了小数的已付款也不拿未付款那一处证实
    swapped = "未付款金额：45,000.00\n已付款金额：45,000.50"
    assert _hit(_PAID, "45000", swapped) is False
    assert _hit(_UNPAID, "45000", swapped) is True


def test_every_equal_amount_is_checked_not_only_the_first():
    # 两栏金额本来就相等：前一处是已付款，后一处才是未付款，位置取对得上的那一处
    source = "已付款金额：45,000.00 未付款金额：45,000.00"
    r = anchor_value("45000", source, "amount_unpaid")
    assert (r.hit, r.quality, r.literal, r.position) == (True, "exact", False, source.rindex("45,000"))


def test_provenance_note_when_only_another_column_matches():
    files = [{
        "filename": "审批表.pdf", "identified_type": "审批表",
        "pages": [{"page": 1, "text": "安装合同总额\n90,000.50\n已付款金额\n45,000.00\n未付款金额\n45,000.50"}],
    }]
    fields = {
        _PAID: {"value": "45000", "src": "《审批表.pdf》已付款金额栏"},
        _UNPAID: {"value": "45000", "src": "《审批表.pdf》未付款金额栏"},
    }
    enrich_provenance(fields, files)
    assert fields[_PAID]["verified"] is True and "待核实" not in fields[_PAID]["src"]
    assert fields[_UNPAID]["verified"] is False and "原文未找到，待核实" in fields[_UNPAID]["src"]


@pytest.mark.parametrize(
    ("key", "value", "source"),
    [
        # 审批表：栏名与取值各占一行，或排成一行、带星号、表格竖线
        (_UNPAID, "45000", "实际履行台数\n2\n未付款总金额\n45,000.00\n安装合同总额\n90,000.00"),
        (_TOTAL, "90000", "未付款总金额\n45,000.00\n安装合同总额\n90,000.00\n已付款金额\n45,000.00"),
        (_PAID, 45000.0, "安装合同总额* 90,000.00 已付款金额* 45,000.00 未付款金额* 45,000.50"),
        (_UNPAID, "45000", "| 已付款金额 | 40,000.00 | 未付款金额(元) | ¥45,000.00 |"),
        (_UNPAID, "45000", "未｜付款总\n金 额：￥４５，０００．００"),
        (_UNPAID, "45000", "未 付 款 金 额 ： 45,000.00"),
        (_RETENTION, 50000.0, "安装合同未付款项 构成* 工程款：验收款 60,000元、 质保金 50,000元（质保金付款期限）"),
        (_RETENTION, "0", "未付款项构成\n质保金\n0.00元"),
        # 合同正文、协议书
        (_TOTAL, "100000", "乙方负责安装电梯2台。本合同安装总价为人民币100,000元（大写：壹拾万元整）。"),
        (_TOTAL, "200000", "设备合同总金额为人民币200,00 0元"),
        ("contract_total_in_contract", "9000000", "2. 1 本合同全年暂定总价为人民币9,000,000元"),
        (_TOTAL, "100000", "合同总价（含税13%）：人民币（大写）壹拾万元整（小写）￥100,000.00"),
        (_TOTAL, "100000", "甲方应支付的合同价款为100,000.00元"),
        (_TOTAL, "400000", "设备总价为300,000元，安装总价为100,000元，合计400,000元"),
        # 价格表的合计行：不含税、税额、含税排成一串
        (_TOTAL, "300000", "| 总计 | / | 275,229.36 | 24,770.64 | 300,000.00 |"),
        # 叙述里的欠付、已付
        (_UNPAID, "45000", "买方尚欠安装款45,000.00元"),
        (_UNPAID, "45000", "被告至今拖欠原告工程款共计45,000.00元"),
        (_PAID, "45000", "累计已付款合计45,000.00元"),
        # 说明括号里的字样是口径，不是另一栏；栏名与金额之间的常见写法
        (_TOTAL, "100000", "合同总价（含增值税）为人民币100,000.00元"),
        (_TOTAL, "100000", "合同总价（含13%增值税）：100,000.00元"),
        (_TOTAL, "100000", "含税总价（税率9%）：100,000.00元"),
        (_TOTAL, "100000", "合同总价（固定总价）：100,000.00元"),
        (_TOTAL, "100000", "合同总价（以下简称“合同价”）为100,000.00元"),
        (_TOTAL, "100000", "合同总价：大写：壹拾万元整；小写：100,000.00元"),
        (_TOTAL, "500000", "合计 3台 人民币500,000元（含税）"),
        (_TOTAL, "100000", "合同总价暂定为人民币100,000.00元"),
        (_TOTAL, "100000", "合同总额（单位：人民币元）\n100,000.00"),
        (_RETENTION, "50000", "质保金（5%）：50,000.00元"),
        (_UNPAID, "45000", "未付款金额（含质保金）：45,000.00元"),
        # 前一栏空着：栏名连在一起，但金额后面没有接着另一个金额
        (_UNPAID, "45000", "已付款金额 未付款金额 45,000.00"),
        (_UNPAID, "45000", "| 已付款金额 | | 未付款金额 | 45,000.00 |"),
        # 合计行取最大的（含税），台数列不影响
        (_TOTAL, "100000", "| 合计 | 88,495.58 | 11,504.42 | 100,000.00 |"),
        (_TOTAL, "100000", "| 合计 | 2 | 88,495.58 | 11,504.42 | 100,000.00 |\n| 备注 |"),
        (_TOTAL, "100000", "价税合计：100,000.00元"),
        (_TOTAL, "100000", "| 合计 | 88,495.58元 | 11,504.42元 | 100,000.00元 |"),
        (_TOTAL, "100000", "| 合计（元） | 88,495.58 | 11,504.42 | 100,000.00 |"),
        (_TOTAL, "100000", "| 合计 | 88,495.58 | 11,504.42 | 100, 000.00 |"),
        (_TOTAL, "100000", "| 合计 | 88,495.58 | 11,504.42 | 100,00 0.00 |"),
        (_TOTAL, "100000", "合计 2台 88,495.58元 11,504.42元 100,000.00元"),
        # 括号里的币种、方头括号；「即」紧跟中文大写金额
        (_TOTAL, "100000", "合同总价为人民币【100,000.00】元"),
        (_TOTAL, "100000", "合同总价为人民币壹拾万元整（即¥100,000.00）"),
        (_TOTAL, "100000", "合同总价(RMB)：100,000.00"),
        (_TOTAL, "100000", "合同总价（人民币/元）：100,000.00"),
        # 后面的「已付」接着自己的金额，是下一栏，不是说前面这个金额已付
        (_UNPAID, "45000", "未付款金额 45,000.00 已付 30,000.00"),
        # 金额写在前面
        (_UNPAID, "45000", "尚有安装款45,000.00元未付。"),
        (_PAID, "45000", "进度款45,000.00元（50%）已付清，验收款45,000.50元未付。"),
    ],
)
def test_amount_beside_its_own_label_is_a_hit(key, value, source):
    r = anchor_value(value, source, field_value_kind(key))
    assert (r.hit, r.quality, r.literal) == (True, "exact", False)


@pytest.mark.parametrize(
    ("key", "value", "source"),
    [
        # 「未付款」「已付款」「付款」互相包含，不能混
        (_PAID, "45000", "未付款总金额：45,000.00"),
        (_UNPAID, "45000", "已付款金额：45,000.00"),
        (_PAID, "45000", "本次付款45,000.00元"),
        (_TOTAL, "45000", "未付款总金额：45,000.00"),
        # 离金额最近的是别的款项，不越过它认到前面的栏名
        (_TOTAL, "30000", "合同总价按附件执行，首付款30,000.00元"),
        (_TOTAL, "30000", "合同总价见附件，甲方先行支付30,000.00元"),
        (_TOTAL, "92035.4", "不含税总价：92,035.40元"),
        (_TOTAL, "50000", "单价\n50,000.00"),
        (_UNPAID, "5000", "未付质保金5,000.00元"),
        (_RETENTION, "60000", "质保金 50,000元 验收款 60,000元"),
        # 空着的栏：「未付款」后面接着下一栏的栏名，金额是下一栏的
        (_UNPAID, "90000", "未付款 安装合同总额 90,000.00"),
        (_PAID, "90000", "已付 合同总额 90,000.00"),
        # 中间隔着另一个金额、句号、「的50%」
        (_TOTAL, "30000", "合同总价为100,000元，其中30,000.00元于进场后结清"),
        (_TOTAL, "30000", "本合同为固定总价。甲方于签约当日汇入30,000.00元"),
        (_TOTAL, "50000", "合同总价的50%即50,000.00元"),
        # 栏名与金额之间的文字说的是另一笔钱
        (_UNPAID, "45000", "未付款情况：45,000.00元已付，45,000.50元未付。"),
        (_PAID, "45000", "已付款情况：45,000.00元未付，45,000.50元已付。"),
        # 后面写明是相反的一栏，换几种说法
        (_UNPAID, "45000", "未付款：45,000.00元已经支付，45,000.50元未付。"),
        (_UNPAID, "45000", "未付款：45,000.00已付，45,000.50未付。"),
        (_UNPAID, "45000", "未付款：45,000.00元已于5月付清，余45,000.50元"),
        (_UNPAID, "45000", "未付款：45,000.00元业已付清。"),
        (_PAID, "45000", "已付款：45,000.00尚未付清，"),
        (_TOTAL, "50000", "合同总价（50%）：50,000.00元"),
        (_TOTAL, "50000", "合同总价 | / | 50,000.00"),
        (_UNPAID, "45000", "未付款原因：甲方仅付45,000.00元，余款45,000.50元未付。"),
        (_UNPAID, "45000", "未付款说明：买方2024年9月5日转账45,000.00元"),
        (_TOTAL, "45000", "合同总价50%（45,000.00元）"),
        (_TOTAL, "45000", "合同总价百分之五十即45,000.00元"),
        (_RETENTION, "45000", "未付款金额（含质保金）：45,000.00元"),
        (_TOTAL, "100000", "合同总价（不含税）：100,000.00元"),
        # 横排表格：金额在下一行，分不清是哪一栏的
        (_UNPAID, "45000", "| 已付款 | 未付款 |\n| 45,000.00 | 45,000.50 |"),
        (_UNPAID, "45000", "已付款 未付款\n45,000.00 45,000.50"),
        (_UNPAID, "45000", "已付款（元） 未付款（元）\n45,000.00 45,000.50"),
        (_UNPAID, "90000", "合同总额 已付款 未付款\n90,000.00 45,000.00 45,000.50"),
        (_UNPAID, "45000", "| 已付款 | 未付款 |\n|---|---|\n| 45,000.00 | 45,000.50 |"),
        (_UNPAID, "45000", "| 已付款 | 未付款 |\n| 45,000.00 | |"),
        (_UNPAID, "45000", "| 已付款 | 备注 | 未付款 |\n| 45,000.00 | - | 45,000.50 |"),
        # 前一格写的不是已知的栏名，一样是表头
        (_UNPAID, "45000", "| 收款金额 | 未付款金额 |\n| 45,000.00 | 45,000.50 |"),
        (_UNPAID, "45000", "收款金额 未付款金额\n45,000.00 45,000.50"),
        (_UNPAID, "45000", "收款金额 未付款金额\n45,000.00元 45,000.50元"),
        (_UNPAID, "45000", "| 收款金额 | 未付款金额 |\n| 45,000.00 | |"),
        (_UNPAID, "45000", "| 付款比例(%) | 买方尚欠安装款 |\n| 45,000.00 | 45,000.50 |"),
        (_UNPAID, "45000", "已付款未付款\n45,000.00 45,000.50"),
        # 结算价与合同总价是两个概念
        (_TOTAL, "90000", "合同总价：90,000.50元\n结算价：90,000.00元"),
        (_TOTAL, "90000", "合同总价：90,000.50元\n结算总价：90,000.00元"),
        # 合计行里的不含税额、税额；已付款、未付款的合计不走合计行
        (_TOTAL, "88495.58", "| 合计 | 88,495.58 | 11,504.42 | 100,000.00 |"),
        (_TOTAL, "11504.42", "| 合计 | 88,495.58 | 11,504.42 | 100,000.00 |"),
        (_TOTAL, "88495.58", "| 合计 | 88,495.58元 | 11,504.42元 | 100,000.00元 |"),
        (_TOTAL, "88495.58", "| 合计（元） | 88,495.58 | 11,504.42 | 100,000.00 |"),
        (_TOTAL, "88495.58", "| 合计 | 88,495.58 | 11,504.42 | 100, 000.00 |"),
        (_TOTAL, "88495.58", "| 合计 | 88,495.58 | 11,504.42 | 100,00 0.00 |"),
        (_TOTAL, "88495.58", "合计 2台 88,495.58元 11,504.42元 100,000.00元"),
        (_UNPAID, "45000", "未付款合计 45,000.50 45,000.00"),
        # 旁边什么栏名都没有，或隔着别的文字
        (_TOTAL, "45000", "45,000.00"),
        (_TOTAL, "45000", "合同总价" + "虚构说明文字" * 8 + "45,000.00"),
        # 金额后面是审批表下一栏的栏名，不是「45,000元已付款」
        (_PAID, "90000", "安装合同总额 90,000.00元 已付款金额 45,000.00元"),
    ],
)
def test_amount_beside_another_label_is_not_a_hit(key, value, source):
    assert _hit(key, value, source) is False


@pytest.mark.parametrize(
    ("value", "source"),
    [("45000", "其他：45000元"), ("45,000.00", "其他：45,000.00"), ("45000.00", "其他：45000 .00 元")],
)
def test_literal_hits_do_not_need_a_label(value, source):
    # 原文逐字写着这个值（含只差空白的），不是「只有数值相等」：照原来算按字面命中
    r = anchor_value(value, source, "amount_unpaid")
    assert (r.hit, r.literal) == (True, True)


def test_only_amounts_read_beside_a_label_need_one():
    assert field_value_kind("total_amount") == field_value_kind("contract_total_in_contract") == "amount_total"
    assert field_value_kind("paid_amount") == "amount_paid"
    assert field_value_kind("unpaid_amount") == "amount_unpaid"
    assert field_value_kind("retention_unpaid_amount") == "amount_retention"
    # 一体化合同的两项小计由代码按表头从价格表读出，表头离小计隔着好几个数：不要求旁边有栏名
    row = "安装总价(元)\n客梯 2 50,000.00 97,087.38 2,912.62 100,000.00\n小计 97,087.38 2,912.62 100,000.00"
    for key in ("contract_equipment_amount", "contract_install_amount"):
        assert amount_kind(key) is None and field_value_kind(key) == "text"
        assert _hit(key, 100000.0, row) is True
        assert _hit(key, 97087.38, row) is True
        assert _hit(key, 97087, row) is _hit(key, "97,087", row) is False


def test_beside_own_label_looks_at_the_given_amount():
    text = unicodedata.normalize("NFKC", "已付款金额：45,000.00；未付款金额：45,000.00")
    first, second = text.index("45,000"), text.rindex("45,000")
    assert beside_own_label("amount_paid", text, first, first + 9) is True
    assert beside_own_label("amount_unpaid", text, first, first + 9) is False
    assert beside_own_label("amount_unpaid", text, second, second + 9) is True
