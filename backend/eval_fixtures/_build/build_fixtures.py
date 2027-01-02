"""生成虚构案卷集的材料 PDF（#82）。所有当事人、金额、地址、编号都是虚构的。

用法（在 backend/ 目录下）：python eval_fixtures/_build/build_fixtures.py
生成的 PDF 已提交进仓库；改了这里的文字要重新生成，并用 --mode live 重录该案件的缓存
（扫描件按页面图片哈希缓存，图片一变缓存就对不上）。
"""
from __future__ import annotations

import os
import shutil

import fitz

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_FONT = "china-s"


def _text_pdf(path: str, pages: list[str], watermark: list[str] | None = None) -> None:
    """文字版 PDF：每页一个文本框，自动换行。watermark：每页正文前的水印行（模拟电子签章平台水印，虚构签章水印案AW）。"""
    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        body = "\n".join([*(watermark or []), text.strip()])
        page.insert_textbox(fitz.Rect(50, 50, 545, 800), body, fontname=_FONT, fontsize=10.5)
    doc.save(path, garbage=4, deflate=True)


def _draw_table(page: fitz.Page, top: float, rows: list[list[str]]) -> None:
    """画一张带框线的表格（设备清单），扫描后 OCR 会识别成表格。"""
    widths = [60, 140, 140, 80]
    for r, cells in enumerate(rows):
        y = top + r * 28
        x = 60
        for w, cell in zip(widths, cells):
            page.draw_rect(fitz.Rect(x, y, x + w, y + 28), color=(0, 0, 0), width=0.8)
            page.insert_text((x + 8, y + 19), cell, fontname=_FONT, fontsize=12)
            x += w


def _scanned_pdf(path: str, pages: list[str | tuple[str, list[list[str]]]]) -> None:
    """模拟扫描件：先排版成文字页（可带一张表格），再渲染成图片放进新 PDF（没有文字层，只能 OCR）。"""
    src = fitz.open()
    for item in pages:
        text, table = item if isinstance(item, tuple) else (item, None)
        page = src.new_page()
        page.insert_textbox(fitz.Rect(60, 60, 535, 790), text.strip(), fontname=_FONT, fontsize=12)
        if table:
            _draw_table(page, 260, table)
    out = fitz.open()
    for page in src:
        pix = page.get_pixmap(dpi=120, colorspace=fitz.csGRAY)
        new = out.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, stream=pix.tobytes("png"))
    out.save(path, garbage=4, deflate=True)


def _scan_layer_pdf(path: str, pages: list[str], layer: list[str]) -> None:
    """模拟扫描仪 OCR 过的 PDF（#202）：页面是扫描图（同 _scanned_pdf），上面叠一层扫描仪识别出的隐形文字（layer，
    逐页对应，可以故意写错几处模拟扫描仪认错）。按字数看像文字版，现行解析以前会把这层文字当原文用。"""
    _scanned_pdf(path, pages)
    with fitz.open(path) as doc:
        for page, text in zip(doc, layer):
            page.insert_textbox(fitz.Rect(60, 60, 535, 790), text.strip(), fontname=_FONT, fontsize=12, render_mode=3)
        doc.save(path + ".tmp", garbage=4, deflate=True)
    os.replace(path + ".tmp", path)


def _seal(page: fitz.Page, center: fitz.Point, opacity: float) -> None:
    """红色圆形公章（环 + 半透明填充 + 「合同专用章」），盖在页面上。"""
    page.draw_circle(center, 42, color=(0.85, 0.1, 0.1), fill=(0.9, 0.2, 0.2), width=3, fill_opacity=opacity)
    page.insert_text(fitz.Point(center.x - 30, center.y + 5), "合同专用章", fontname=_FONT, fontsize=12,
                     color=(0.8, 0.05, 0.05))


def _sealed_scanned_pdf(path: str, clause_pages: list[str], sign: dict) -> None:
    """扫描合同（彩色）：前几页条款，最后一页签署栏——公共签约日期被甲方红色公章盖住，
    乙方（我方）盖章旁另写清楚的日期（确认单（七）第 7 题的情形）。"""
    src = fitz.open()
    for text in clause_pages:
        src.new_page().insert_textbox(fitz.Rect(60, 60, 535, 790), text.strip(), fontname=_FONT, fontsize=12)
    page = src.new_page()
    page.insert_text((60, 120), "本合同一式四份，签约方各执二份，各方盖章后生效。", fontname=_FONT, fontsize=12)
    prefix = "签约方于 "
    page.insert_text((60, 170), f"{prefix}{sign['shared_date']} 在 盖章前确认以上条款：", fontname=_FONT, fontsize=12)
    date_x = 60 + fitz.get_text_length(prefix, fontname=_FONT, fontsize=12)
    date_w = fitz.get_text_length(sign["shared_date"], fontname=_FONT, fontsize=12)
    page.insert_text((60, 240), f"甲方（盖章）：{sign['party_a']}", fontname=_FONT, fontsize=12)
    page.insert_text((320, 240), f"乙方（盖章）：{sign['party_b']}", fontname=_FONT, fontsize=10)
    page.insert_text((360, 300), f"日期：{sign['our_date']}", fontname=_FONT, fontsize=12)
    _seal(page, fitz.Point(date_x + date_w / 2, 166), opacity=0.92)  # 甲方章正好压在公共日期上，几乎盖死
    _seal(page, fitz.Point(470, 250), opacity=0.25)  # 乙方章在名称旁，不挡日期
    out = fitz.open()
    for pg in src:
        pix = pg.get_pixmap(dpi=120)
        new = out.new_page(width=pg.rect.width, height=pg.rect.height)
        new.insert_image(new.rect, stream=pix.tobytes("png"))
    out.save(path, garbage=4, deflate=True)


def _approval(case: str, filename: str, v: dict) -> None:
    """仿 KA 诉讼审批表：标签与取值各占一行（与真实审批表 PDF 提取出的文字形态一致）。"""
    rows = [
        ("收款不良合同提起诉讼/仲裁审批表", None),
        ("编号", v["serial"]),
        ("标题", v["title"]),
        ("合同号", v["contract_no"]),
        ("合同分类", "工程合同"),
        ("合同分公司", v["branch_path"]),
        ("合同买方名称", v["buyer"]),
        ("法定代表人", ""),
        ("联系人", v["contact"]),
        ("买方单位地址", v["buyer_address"]),
        ("联系电话", v["contact_phone"]),
        ("电梯安装地点", v["site"]),
        ("合同相关信息", None),
        ("合同类型", v["contract_type"]),
        ("签约时间", v["sign_date"]),
        ("签约台数", v["qty"]),
        ("实际履行台数", v["qty_actual"]),
        ("未付款总金额", v.get("unpaid_total", v["unpaid"])),
        (f"{v['amount_label']}合同总额", v["total"]),
        ("已付款金额", v["paid"]),
        ("未付款金额", v["unpaid"]),
        ("未付款项构成", None),
        ("质保金", v.get("retention", "0.00元")),
        ("政府验收时间", v["gov_accept"]),
        ("最后一次付款时间", v["last_pay_date"]),
        ("申请原因", v["reason"]),
    ]
    lines = []
    for label, value in rows:
        lines.append(label)
        if value is not None:
            lines.append(str(value) if value != "" else "-")
    _text_pdf(os.path.join(ROOT, case, "materials", filename), ["\n".join(lines)])


def _report(case: str, filename: str, v: dict) -> None:
    """
    仿电梯监督检验报告：封面（报告编号、设备代码）+ 首页表格（设备品种、安装地点）+ 结论页（批准日期）。
    report_label 改报告编号的标签（默认「报告编号」）；remark 有值时整段加在首页表格末尾（如「备注」栏注明本项目台数）。
    """
    label = v.get("report_label", "报告编号")
    remark = f"\n{v['remark']}" if v.get("remark") else ""
    cover = f"""{label}：{v['report_no']}
曳引驱动乘客电梯监督检验报告
使用单位名称：
{v['user']}
施工单位名称：
{v['installer']}
设 备 代 码：
{v['device_code']}
施 工 类 别：
安装
检 验 日 期：
{v['inspect_date']}
虚构市特种设备检验研究院"""
    first = f"""曳引驱动乘客电梯监督检验报告
{label}：{v['report_no']}
使用单位名称
{v['user']}
安装地点
{v['site']}
设备品种
曳引驱动乘客电梯
产品型号
{v['model']}
设备代码
{v['device_code']}
施工类别
安装{remark}
检验结论
合格"""
    conclusion = f"""检验结论：合格
检验:
日期: {v['inspect_date']}
审核:
日期: {v['inspect_date']}
批  准：虚构检验员  日期：{v['approve_date']}
（检验机构公章或者检验专用章）"""
    _text_pdf(os.path.join(ROOT, case, "materials", filename), [cover, first, conclusion])


def case_install_scanned() -> None:
    """扫描合同按需 OCR、质保金断点、多份文字版验收报告取最晚批准日期。"""
    case = "虚构安装案A"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000001南京虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000101", "title": "AH9000001南京虚构置业有限公司虚构花园项目",
        "contract_no": "AH9000001", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "南京虚构置业有限公司", "contact": "虚构乙", "contact_phone": "13800000001",
        "buyer_address": "南京市雨花台区虚构路66号", "site": "南京市雨花台区虚构路88号虚构花园",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-03-01", "qty": "3", "qty_actual": "3",
        "total": "300,000.00", "paid": "270,000.00", "unpaid": "30,000.00", "retention": "30,000.00元",
        "gov_accept": "2024-11-10", "last_pay_date": "2024-12-20", "reason": "质保期已满，买方未返还质保金，多次催收未果。",
    })
    _scanned_pdf(os.path.join(ROOT, case, "materials", "南京虚构花园项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000001
项目名称：南京虚构花园项目
甲方（发包方）：南京虚构置业有限公司
乙方（安装方）：日立电梯（中国）有限公司梧桐分公司

甲乙双方经友好协商，就南京虚构花园项目电梯安装工程事宜，订立本合同。""",
        """第一条 工程概况
1.1 工程名称：南京虚构花园项目电梯安装工程。
1.2 工程地点：南京市雨花台区虚构路88号。
1.3 乙方负责安装电梯共3台，型号见附件设备清单。

第二条 合同价款
2.1 本合同安装总价为人民币300,000元（大写：叁拾万元整），含税。""",
        """第三条 付款方式
3.1 电梯设备进场后15日内，甲方支付合同价款的30%。
3.2 电梯安装完毕后15日内，甲方支付至合同价款的60%。
3.3 电梯经政府验收合格后30日内，甲方支付至合同价款的90%。
3.4 合同价款的10%作为质保金，质保期自验收合格之日起24个月，质保期满后30日内甲方无息返还质保金。""",
        """第四条 违约责任
4.1 甲方逾期付款的，每逾期一日，按应付未付款的万分之五向乙方支付违约金。
4.2 乙方逾期完工的，每逾期一日按合同价款的万分之三向甲方支付违约金。

第五条 争议解决
因本合同引起的争议，双方应协商解决；协商不成的，任何一方均可向工程所在地人民法院提起诉讼。""",
        """第六条 其他
6.1 本合同一式四份，甲乙双方各执两份。
6.2 本合同自双方盖章之日起生效。
（以下无正文）

甲方（盖章）：南京虚构置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年3月5日""",
    ])
    for i, (code, approve) in enumerate(
        [("31103201202400000011", "2024年11月12日"), ("31103201202400000012", "2024年11月18日"),
         ("31103201202400000013", "2024年11月15日")], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-90{i:02d}", "user": "南京虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年11月6日", "approve_date": approve,
            "site": "南京市雨花台区虚构路88号虚构花园1栋", "model": "HGP",
        })


def case_sales_arbitration() -> None:
    """买卖合同争议条款转引战略合作协议，协议约定仲裁 → 仲裁申请书。"""
    case = "虚构买卖案B"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000002苏州虚构商业管理有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000102", "title": "AH9000002苏州虚构商业管理有限公司虚构广场项目",
        "contract_no": "AH9000002", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "苏州虚构商业管理有限公司", "contact": "虚构丙", "contact_phone": "13800000002",
        "buyer_address": "苏州市吴江区虚构大道9号", "site": "苏州市吴江区虚构大道9号虚构广场",
        "contract_type": "买卖合同", "amount_label": "买卖", "sign_date": "2024-04-10", "qty": "2", "qty_actual": "2",
        "total": "500,000.00", "paid": "400,000.00", "unpaid": "100,000.00",
        "gov_accept": "2024-12-02", "last_pay_date": "2025-01-15", "reason": "电梯已验收交付，买方逾期未付到期货款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "苏州虚构广场项目电梯买卖合同.pdf"), [
        """电梯买卖合同

合同编号：AH9000002
买方（甲方）：苏州虚构商业管理有限公司
卖方（乙方）：日立电梯（中国）有限公司

第一条 标的
乙方向甲方供应电梯2台，用于苏州虚构广场项目，交货地点：苏州市吴江区虚构大道9号。

第二条 合同价款
本合同设备总价为人民币500,000元（大写：伍拾万元整）。

第三条 付款方式
3.1 合同签订后10日内，甲方支付合同价款的20%。
3.2 设备到达工地后15日内，甲方支付至合同价款的80%。
3.3 电梯经政府验收合格后30日内，甲方支付至合同价款的100%。""",
        """第四条 违约责任
4.1 乙方逾期交货的，按迟交部分货款的万分之三按日向甲方支付违约金。

第五条 争议解决
5.1 本合同争议的解决，按双方签订的《电梯战略合作协议》约定执行。

第六条 其他
本合同自双方盖章之日起生效。
（以下无正文）

买方（盖章）：苏州虚构商业管理有限公司
卖方（盖章）：日立电梯（中国）有限公司
签订日期：2024年4月12日""",
    ])
    _text_pdf(os.path.join(ROOT, case, "materials", "虚构商业集团电梯战略合作协议.pdf"), [
        """电梯战略合作协议

甲方：虚构商业集团有限公司（含其下属项目公司）
乙方：日立电梯（中国）有限公司

第一条 合作范围
甲方及其下属项目公司在合作期内采购电梯，按本协议约定的条件与乙方签订具体合同。

第十条 争议解决
10.1 因本协议及各项目具体合同引起的争议，提交上海国际经济贸易仲裁委员会，按其仲裁规则在上海仲裁。仲裁裁决是终局的。

第十一条 其他
本协议有效期三年，自双方盖章之日起生效。""",
    ])
    for i, code in enumerate(["31103205202400000021", "31103205202400000022"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-91{i:02d}", "user": "苏州虚构商业管理有限公司",
            "installer": "虚构电梯工程有限公司", "device_code": code,
            "inspect_date": "2024年11月25日", "approve_date": "2024年12月2日",
            "site": "苏州市吴江区虚构大道9号虚构广场", "model": "HGP",
        })


def case_install_vge() -> None:
    """合同 4 台（含 1 台 VGE 家用电梯）、验收报告 3 份；争议在原告所在地法院。"""
    case = "虚构安装案C"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000003无锡虚构房地产开发有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000103", "title": "AH9000003无锡虚构房地产开发有限公司虚构苑项目",
        "contract_no": "AH9000003", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "无锡虚构房地产开发有限公司", "contact": "虚构丁", "contact_phone": "13800000003",
        "buyer_address": "无锡市梁溪区虚构街3号", "site": "无锡市梁溪区虚构街3号虚构苑",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-02-20", "qty": "4", "qty_actual": "4",
        "total": "160,000.00", "paid": "120,000.00", "unpaid": "40,000.00",
        "gov_accept": "2024-09-26", "last_pay_date": "2024-10-30", "reason": "电梯已验收合格，买方拖欠安装款。",
    })
    # 设备清单是带框线的表格，合同按扫描件处理（真实案卷里含 VGE 的合同都是扫描件）
    _scanned_pdf(os.path.join(ROOT, case, "materials", "无锡虚构苑项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000003
甲方：无锡虚构房地产开发有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：无锡市梁溪区虚构街3号。乙方负责安装电梯共4台，明细见设备清单。

第二条 合同价款
本合同安装总价为人民币160,000元（大写：壹拾陆万元整）。""",
        ("""第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的30%。
3.2 电梯经政府验收合格后30日内，甲方支付至合同价款的100%。

附件：设备清单""", [["序号", "型号", "层站", "台数"], ["1", "HGP", "18/18/18", "3"],
                    ["2", "VGE-2", "3/3/3", "1"], ["合计", "", "", "4"]]),
        """第四条 违约责任
甲方逾期付款的，应按应付未付款项每日万分之三向乙方支付逾期付款违约金。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向乙方所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：无锡虚构房地产开发有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年2月22日""",
    ])
    for i, code in enumerate(["31103202202400000031", "31103202202400000032", "31103202202400000033"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-92{i:02d}", "user": "无锡虚构房地产开发有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年9月20日", "approve_date": "2024年9月26日",
            "site": "无锡市梁溪区虚构街3号虚构苑2栋", "model": "HGP",
        })


def case_lump_sum_penalty() -> None:
    """一次性违约金（合同总价的 5%）、合同签订地管辖（县级市法院）、无质保金。"""
    case = "虚构安装案D"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000004昆山虚构实业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000104", "title": "AH9000004昆山虚构实业有限公司虚构厂房项目",
        "contract_no": "AH9000004", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "昆山虚构实业有限公司", "contact": "虚构戊", "contact_phone": "13800000004",
        "buyer_address": "昆山市虚构镇虚构路12号", "site": "昆山市虚构镇虚构路12号",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-05-08", "qty": "2", "qty_actual": "2",
        "total": "80,000.00", "paid": "40,000.00", "unpaid": "40,000.00",
        "gov_accept": "2024-10-15", "last_pay_date": "2024-08-01", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "昆山虚构厂房项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000004
甲方：昆山虚构实业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司
合同签订地：昆山市虚构镇

第一条 工程概况
工程地点：昆山市虚构镇虚构路12号。乙方负责安装货梯2台。

第二条 合同价款
本合同安装总价为人民币80,000元（大写：捌万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方未按约定付款的，应向乙方支付合同总价5%的违约金。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向合同签订地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：昆山虚构实业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年5月10日""",
    ])
    for i, code in enumerate(["31103203202400000041", "31103203202400000042"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-93{i:02d}", "user": "昆山虚构实业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年10月9日", "approve_date": "2024年10月15日",
            "site": "昆山市虚构镇虚构路12号", "model": "HGE",
        })


def case_unread_page() -> None:
    """扫描合同 10 页，条款与签章页在前 5 页、质保期只写在第 9 页附件里：按需 OCR 找齐条款就停，
    第 9 页没读到，质保期缺失 → 错误归因「可能未读到」（#108）。付款写「合同总价的X%」
    （「合同价款 / 合同金额」等写法自 #116 起同样认得，见虚构首批即停案J）。"""
    case = "虚构未读页案F"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000006常州虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000106", "title": "AH9000006常州虚构置业有限公司虚构湾项目",
        "contract_no": "AH9000006", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "常州虚构置业有限公司", "contact": "虚构己", "contact_phone": "13800000006",
        "buyer_address": "常州市武进区虚构路6号", "site": "常州市武进区虚构路6号虚构湾",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-06-01", "qty": "2", "qty_actual": "2",
        "total": "120,000.00", "paid": "60,000.00", "unpaid": "60,000.00",
        "gov_accept": "2024-12-10", "last_pay_date": "2024-09-01", "reason": "电梯已验收，买方未付验收款。",
    })
    appendix = [f"附件{n}：施工组织说明（第{n}部分）\n本附件仅供施工参考，不构成付款条件。" for n in range(1, 4)]
    _scanned_pdf(os.path.join(ROOT, case, "materials", "常州虚构湾项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000006
甲方：常州虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司""",
        """第一条 工程概况
工程地点：常州市武进区虚构路6号。乙方负责安装电梯共2台。

第二条 合同价款
本合同安装总价为人民币120,000元（大写：壹拾贰万元整）。""",
        """第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同总价的50%。
3.2 电梯经政府验收合格后30日内，甲方支付至合同总价的100%。""",
        """第四条 违约责任
甲方逾期付款的，每逾期一日按应付未付款的万分之五向乙方支付违约金。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。""",
        """第六条 其他
本合同自双方盖章之日起生效，附件为本合同组成部分。
（以下无正文）
甲方（盖章）：常州虚构置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年6月3日""",
        *appendix,
        """附件4：质量保修
质保期：自电梯验收合格之日起24个月。""",
        """附件5：联系人名单
甲方现场联系人、乙方项目经理名单另行书面通知。""",
    ])
    for i, code in enumerate(["31103204202400000061", "31103204202400000062"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-96{i:02d}", "user": "常州虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年12月3日", "approve_date": "2024年12月10日",
            "site": "常州市武进区虚构路6号虚构湾", "model": "HGP",
        })


def case_mixed_breach_clause() -> None:
    """同一条违约责任里既有乙方未按期交货的违约金、又有甲方逾期付款的利息（#124）→ 逾期付款利息。"""
    case = "虚构买卖案G"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000007苏州虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000107", "title": "AH9000007苏州虚构置业有限公司虚构花园项目",
        "contract_no": "AH9000007", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "苏州虚构置业有限公司", "contact": "虚构庚", "contact_phone": "13800000007",
        "buyer_address": "苏州市吴江区虚构路7号", "site": "苏州市吴江区虚构路7号虚构花园",
        "contract_type": "买卖合同", "amount_label": "买卖", "sign_date": "2024-05-08", "qty": "2", "qty_actual": "2",
        "total": "600,000.00", "paid": "480,000.00", "unpaid": "120,000.00",
        "gov_accept": "2024-12-10", "last_pay_date": "2025-01-20", "reason": "电梯已验收交付，买方逾期未付到期货款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "苏州虚构花园项目电梯买卖合同.pdf"), [
        """电梯买卖合同

合同编号：AH9000007
买方（甲方）：苏州虚构置业有限公司
卖方（乙方）：日立电梯（中国）有限公司

第一条 标的
乙方向甲方供应电梯2台，用于苏州虚构花园项目，交货地点：苏州市吴江区虚构路7号。

第二条 合同价款
本合同设备总价为人民币600,000元（大写：陆拾万元整）。

第三条 付款方式
3.1 合同签订后10日内，甲方支付合同总价的20%。
3.2 设备到达工地后15日内，甲方支付至合同总价的80%。
3.3 电梯经政府验收合格后30日内，甲方支付至合同总价的100%。""",
        """第四条 违约责任
4.1 乙方未按期交货的，每逾期一日按迟交部分货款的万分之五向甲方支付违约金；甲方未按期付款的，应就逾期未付款项向乙方支付逾期付款利息。

第五条 争议解决
5.1 因本合同发生的争议，双方协商解决；协商不成的，向工程所在地人民法院提起诉讼。

第六条 其他
本合同自双方盖章之日起生效。
（以下无正文）

买方（盖章）：苏州虚构置业有限公司
卖方（盖章）：日立电梯（中国）有限公司
签订日期：2024年5月10日""",
    ])
    for i, code in enumerate(["31103205202400000071", "31103205202400000072"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-97{i:02d}", "user": "苏州虚构置业有限公司",
            "installer": "虚构电梯工程有限公司", "device_code": code,
            "inspect_date": "2024年12月3日", "approve_date": "2024年12月10日",
            "site": "苏州市吴江区虚构路7号虚构花园", "model": "HGP",
        })


def case_period_payment() -> None:
    """付款条款写成「第一期：……。第二期：……」、各期之间用句号（#127）→ 欠款付至 95%，引用第4.2条第二期原文。"""
    case = "虚构安装案H"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000008徐州虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000108", "title": "AH9000008徐州虚构置业有限公司虚构苑项目",
        "contract_no": "AH9000008", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "徐州虚构置业有限公司", "contact": "虚构辛", "contact_phone": "13800000008",
        "buyer_address": "徐州市鼓楼区虚构路8号", "site": "徐州市鼓楼区虚构路8号虚构苑",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-03-06", "qty": "2", "qty_actual": "2",
        "total": "200,000.00", "paid": "80,000.00", "unpaid": "110,000.00",
        "gov_accept": "2024-09-20", "last_pay_date": "2024-04-01", "reason": "电梯已验收并移交，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "徐州虚构苑项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000008
甲方：徐州虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：徐州市鼓楼区虚构路8号虚构苑。乙方负责安装客梯2台。

第二条 合同价款
本合同安装总价为人民币200,000元（大写：贰拾万元整）。

第三条 工期
乙方在电梯到场后60日内完成安装。

第四条 付款条件
4.1 甲方须采用电汇方式向乙方付款。
4.2 甲方分三期向乙方支付安装费用，具体如下：第一期：甲方在安装前7日向乙方支付需要安装楼号电梯总价的40%的安装款，作为动工款。第二期：在经技术监督部门验收合格后15日内，乙方向甲方移交电梯钥匙、监督检验报告等全部资料后，甲方应向乙方支付已安装完楼号电梯总价的55%安装款作为验收款。第三期：余款5%为质保金，质保期（自验收合格起24个月）满后无质保问题后30日内无息付清。""",
        """第五条 违约责任
甲方逾期付款的，应向乙方支付逾期付款利息。

第六条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：徐州虚构置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年3月8日""",
    ])
    for i, code in enumerate(["31103203202400000081", "31103203202400000082"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-98{i:02d}", "user": "徐州虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年9月13日", "approve_date": "2024年9月20日",
            "site": "徐州市鼓楼区虚构路8号虚构苑", "model": "HGP",
        })


def case_strategic_not_uploaded() -> None:
    """争议解决写在「合同的组成」列表第 2 项、转引战略合同，战略合同没上传（#126）→ 文书类型与管辖留空并提醒。"""
    case = "虚构买卖案I"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000009上海虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000109", "title": "AH9000009上海虚构置业有限公司虚构湾项目",
        "contract_no": "AH9000009", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "上海虚构置业有限公司", "contact": "虚构壬", "contact_phone": "13800000009",
        "buyer_address": "上海市嘉定区虚构路9号", "site": "上海市嘉定区虚构路9号虚构湾",
        "contract_type": "买卖合同", "amount_label": "买卖", "sign_date": "2024-02-18", "qty": "2", "qty_actual": "2",
        "total": "700,000.00", "paid": "560,000.00", "unpaid": "140,000.00",
        "gov_accept": "2024-11-12", "last_pay_date": "2025-01-10", "reason": "电梯已验收交付，买方逾期未付到期货款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "上海虚构湾项目电梯设计及供货合同.pdf"), [
        """电梯设计及供货合同

合同编号：AH9000009
购货方（甲方）：上海虚构置业有限公司
供货方（乙方）：日立电梯（中国）有限公司
就上述项目物料供应采购事宜，通过友好协商后按下列条款签订：

1. 以下文件为本合同的组成部分：（1）本合同书；（2）虚构集团与日立电梯（中国）有限公司签署的电梯战略合作合同文件及其补充协议（以下简称“战略合同”）。
2. 本合同的供货范围、货款结算和支付、违约责任、争议的解决与其他约定按“战略合同”内相关条款执行，其中：
（1）本合同供货电梯2台，设备总价为人民币700,000元（大写：柒拾万元整）；
（2）付款方式：合同签订后10日内，甲方支付合同总价的20%；设备到达工地后15日内，甲方支付至合同总价的80%；电梯经政府验收合格后30日内，甲方支付至合同总价的100%。
3. 交货地点：上海市嘉定区虚构路9号。""",
        """4. 本合同自双方盖章之日起生效。
（以下无正文）

购货方（盖章）：上海虚构置业有限公司
供货方（盖章）：日立电梯（中国）有限公司
签订日期：2024年2月20日""",
    ])
    for i, code in enumerate(["31103101202400000091", "31103101202400000092"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-99{i:02d}", "user": "上海虚构置业有限公司",
            "installer": "虚构电梯工程有限公司", "device_code": code,
            "inspect_date": "2024年11月5日", "approve_date": "2024年11月12日",
            "site": "上海市嘉定区虚构路9号虚构湾", "model": "HGP",
        })


def case_stop_after_first_batch() -> None:
    """扫描合同 10 页，付款写「合同金额的X%」、签章栏是表格（「甲 方 | （盖章）」）：条款与签章页都在前 5 页，
    按需 OCR 读完第一批 5 页就停（#116）。缓存只录了前 5 页：以后改动若让它多读，严格回放即缓存未命中、CI 失败。"""
    case = "虚构首批即停案J"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000010南通虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000110", "title": "AH9000010南通虚构置业有限公司虚构庭项目",
        "contract_no": "AH9000010", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "南通虚构置业有限公司", "contact": "虚构癸", "contact_phone": "13800000010",
        "buyer_address": "南通市崇川区虚构路10号", "site": "南通市崇川区虚构路10号虚构庭",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-07-01", "qty": "2", "qty_actual": "2",
        "total": "90,000.00", "paid": "45,000.00", "unpaid": "45,000.00",
        "gov_accept": "2024-12-18", "last_pay_date": "2024-09-01", "reason": "电梯已验收，买方未付验收款。",
    })
    appendix = [f"附件{n}：施工组织说明（第{n}部分）\n本附件仅供施工参考，不构成付款条件。" for n in range(1, 6)]
    _scanned_pdf(os.path.join(ROOT, case, "materials", "南通虚构庭项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000010
甲方：南通虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司""",
        """第一条 工程概况
工程地点：南通市崇川区虚构路10号。乙方负责安装电梯共2台。

第二条 合同价款
本合同安装总价为人民币90,000元（大写：玖万元整）。""",
        """第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同金额的50%。
3.2 电梯经政府验收合格后30日内，甲方支付至合同金额的100%。

第四条 质量保修
质保期：自电梯验收合格之日起24个月。""",
        """第五条 违约责任
甲方逾期付款的，每逾期一日按应付未付款的万分之五向乙方支付违约金。

第六条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。""",
        ("""第七条 其他
本合同自双方盖章之日起生效，附件为本合同组成部分。""", [
            ["甲 方", "（盖章）", "南通虚构置业有限公司"],
            ["乙 方", "（盖章）", "日立电梯（中国）有限公司梧桐分公司"],
            ["签订日期", "2024年7月3日", ""],
        ]),
        *appendix,
    ])
    for i, code in enumerate(["31103206202400000101", "31103206202400000102"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-90{i:02d}", "user": "南通虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年12月11日", "approve_date": "2024年12月18日",
            "site": "南通市崇川区虚构路10号虚构庭", "model": "HGP",
        })


def case_retention_not_due() -> None:
    """质保金未到期（#138）：审批表已付 + 未付 = 总价，未付含 5% 质保金；as_of 时质保期未满 →
    按 95% 节点（第二期）匹配，诉请金额只诉到期部分 = 未付 − 质保金，审批表未付款照旧。"""
    case = "虚构安装案K"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000011徐州虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000111", "title": "AH9000011徐州虚构置业有限公司虚构湾项目",
        "contract_no": "AH9000011", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "徐州虚构置业有限公司", "contact": "虚构庚", "contact_phone": "13800000011",
        "buyer_address": "徐州市鼓楼区虚构路11号", "site": "徐州市鼓楼区虚构路11号虚构湾",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-03-06", "qty": "2", "qty_actual": "2",
        "total": "200,000.00", "paid": "80,000.00", "unpaid": "120,000.00", "retention": "10,000.00元",
        "gov_accept": "2024-09-20", "last_pay_date": "2024-04-01", "reason": "电梯已验收并移交，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "徐州虚构湾项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000011
甲方：徐州虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：徐州市鼓楼区虚构路11号虚构湾。乙方负责安装客梯2台。

第二条 合同价款
本合同安装总价为人民币200,000元（大写：贰拾万元整）。

第三条 工期
乙方在电梯到场后60日内完成安装。

第四条 付款条件
4.1 甲方须采用电汇方式向乙方付款。
4.2 甲方在安装前7日向乙方支付合同总价的40%作为动工款。
4.3 电梯经技术监督部门验收合格后15日内，甲方支付至合同总价的95%。
4.4 余款5%为质保金，质保期（自验收合格之日起24个月）满后30日内无息付清。""",
        """第五条 违约责任
甲方逾期付款的，应向乙方支付逾期付款利息。

第六条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：徐州虚构置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年3月8日""",
    ])
    for i, code in enumerate(["31103203202400000111", "31103203202400000112"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-91{i:02d}", "user": "徐州虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年9月13日", "approve_date": "2024年9月20日",
            "site": "徐州市鼓楼区虚构路11号虚构湾", "model": "HGP",
        })


def case_integrated_contract() -> None:
    """一体化合同只诉安装款（#140）：价格表设备款小计 + 安装款小计 = 总计 → 合同总价写全部总价并括注，
    审批表只列安装合同总额。"""
    case = "虚构一体化案L"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000012徐州虚构置业有限公司诉讼审批表（一体化安装）.pdf", {
        "serial": "SS2099-000112", "title": "AH9000012徐州虚构置业有限公司虚构岭项目",
        "contract_no": "AH9000012", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "徐州虚构置业有限公司", "contact": "虚构壬", "contact_phone": "13800000012",
        "buyer_address": "徐州市鼓楼区虚构路12号", "site": "徐州市鼓楼区虚构路12号虚构岭",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-03-06", "qty": "2", "qty_actual": "2",
        "total": "100,000.00", "paid": "60,000.00", "unpaid": "40,000.00",
        "gov_accept": "2024-09-20", "last_pay_date": "2024-04-01", "reason": "电梯已验收并移交，买方未支付安装尾款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "徐州虚构岭项目电梯一体化合同.pdf"), [
        """电梯设备供货及安装一体化合同

合同编号：AH9000012
甲方：徐州虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 合同价款
（一）设备价格
序号  物资名称  数量  设备含税单价(元)  设备不含税总价(元)  设备税额(元)  设备总价(元)
1  客梯  2  100000  176991.15  23008.85  200000
小计  /  /  176991.15  23008.85  200000
（二）安装价格
序号  物资名称  数量  安装含税单价(元)  安装不含税总价(元)  安装税额(元)  安装总价(元)
1  客梯  2  50000  97087.38  2912.62  100000
小计  /  /  97087.38  2912.62  100000
总计  /  /  274078.53  25921.47  300000
总计金额：大写人民币叁拾万元（小写：￥300000.00元）

第二条 工程概况
工程地点：徐州市鼓楼区虚构路12号虚构岭。乙方负责供货并安装客梯2台。""",
        """第三条 付款方式
3.1 设备款由甲方按供货进度支付。
3.2 安装款：甲方在安装前支付安装总价的60%；电梯经技术监督部门验收合格后30日内付清全部安装款。

第四条 违约责任
甲方逾期付款的，应向乙方支付逾期付款利息。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：徐州虚构置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年3月8日""",
    ])
    for i, code in enumerate(["31103203202400000121", "31103203202400000122"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-92{i:02d}", "user": "徐州虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年9月13日", "approve_date": "2024年9月20日",
            "site": "徐州市鼓楼区虚构路12号虚构岭", "model": "HGP",
        })


def case_amount_reminders() -> None:
    """金额提醒（#171）：合同写安装总价 210000、审批表合同总额 200000 → 提醒核对结算价（确认单（七）第 4 题）；
    审批表「未付款总金额」130000 多于「未付款金额」120000 → 提醒可能另有欠款。只提醒，起诉金额仍按审批表。"""
    case = "虚构提醒案M"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000013苏州虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000131", "title": "AH9000013苏州虚构置业有限公司虚构苑项目",
        "contract_no": "AH9000013", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "苏州虚构置业有限公司", "contact": "虚构辛", "contact_phone": "13800000013",
        "buyer_address": "苏州市姑苏区虚构路13号", "site": "苏州市姑苏区虚构路13号虚构苑",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-04-08", "qty": "2", "qty_actual": "2",
        "total": "200,000.00", "paid": "80,000.00", "unpaid": "120,000.00", "unpaid_total": "130,000.00",
        "gov_accept": "2024-10-18", "last_pay_date": "2024-05-01", "reason": "电梯已验收并移交，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "苏州虚构苑项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000013
甲方：苏州虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：苏州市姑苏区虚构路13号虚构苑。乙方负责安装客梯2台。

第二条 合同价款
本合同安装总价为人民币210,000元（大写：贰拾壹万元整）。

第三条 付款条件
3.1 甲方须采用电汇方式向乙方付款。
3.2 甲方在安装前7日向乙方支付合同总价的40%作为动工款。
3.3 电梯经技术监督部门验收合格后15日内，甲方支付至合同总价的100%。""",
        """第四条 违约责任
甲方逾期付款的，应向乙方支付逾期付款利息。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：苏州虚构置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年4月10日""",
    ])
    for i, code in enumerate(["31103203202400000131", "31103203202400000132"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-93{i:02d}", "user": "苏州虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年10月11日", "approve_date": "2024年10月18日",
            "site": "苏州市姑苏区虚构路13号虚构苑", "model": "HGP",
        })


def case_sealed_sign_date() -> None:
    """签约日期被印章遮挡（确认单（七）第 7 题选 B）：扫描合同签署栏的公共日期「2024年8月10日」被甲方红色公章几乎盖死，
    乙方（我方）盖章旁写「2024年6月18日」（与审批表签约时间一致）。录制后人为改了普通 OCR 缓存（见 README）：
    签署页那份写成确定的 8 月 10 日、去掉我方日期，模拟真实案件的错读；签署栏专用识别改取我方日期。"""
    case = "虚构遮挡案N"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000014无锡虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000141", "title": "AH9000014无锡虚构置业有限公司虚构园项目",
        "contract_no": "AH9000014", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "无锡虚构置业有限公司", "contact": "虚构壬", "contact_phone": "13800000014",
        "buyer_address": "无锡市梁溪区虚构路14号", "site": "无锡市梁溪区虚构路14号虚构园",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-06-18", "qty": "2", "qty_actual": "2",
        "total": "100,000.00", "paid": "40,000.00", "unpaid": "60,000.00",
        "gov_accept": "2024-11-20", "last_pay_date": "2024-07-01", "reason": "电梯已验收，买方未付验收款。",
    })
    _sealed_scanned_pdf(os.path.join(ROOT, case, "materials", "无锡虚构园项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000014
甲方：无锡虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：无锡市梁溪区虚构路14号虚构园。乙方负责安装电梯共2台。

第二条 合同价款
本合同安装总价为人民币100,000元（大写：拾万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同金额的40%。
3.2 电梯经政府验收合格后30日内，甲方支付至合同金额的100%。

第四条 违约责任
甲方逾期付款的，应向乙方支付逾期付款利息。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。""",
    ], {
        "shared_date": "2024年8月10日", "party_a": "无锡虚构置业有限公司",
        "party_b": "日立电梯（中国）有限公司梧桐分公司", "our_date": "2024年6月18日",
    })
    for i, code in enumerate(["31103202202400000141", "31103202202400000142"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-94{i:02d}", "user": "无锡虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年11月13日", "approve_date": "2024年11月20日",
            "site": "无锡市梁溪区虚构路14号虚构园", "model": "HGP",
        })


def case_payment_sections() -> None:
    """付款节点（核对表 Q18 / Q22 / Q23）：一体化合同付款条款分「设备付款方式 / 安装付款方式」两段，本案诉安装款 →
    只按安装段拆节点；安装段末期写成「留安装合同价的5%作为质保金」（先写比例后写名称）；欠款对上的第2项带
    「该笔款支付最晚不超过安装完成之日起6个月」→ 照抄原文、引用写到「安装付款方式第2项」。审批表未付 70000 含
    质保金 5000、as_of 在质保期内 → 只诉到期部分（应付到 95%，#138）。"""
    case = "虚构付款节点案O"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000015常州虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000151", "title": "AH9000015常州虚构置业有限公司虚构城项目",
        "contract_no": "AH9000015", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "常州虚构置业有限公司", "contact": "虚构子", "contact_phone": "13800000015",
        "buyer_address": "常州市天宁区虚构路15号", "site": "常州市天宁区虚构路15号虚构城",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-02-20", "qty": "2", "qty_actual": "2",
        "total": "100,000.00", "paid": "30,000.00", "unpaid": "70,000.00", "retention": "5,000.00元",
        "gov_accept": "2024-09-26", "last_pay_date": "2024-03-01", "reason": "电梯已验收，买方未付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "常州虚构城项目电梯设备及安装一体化合同.pdf"), [
        """电梯设备及安装一体化合同

合同编号：AH9000015
买方：常州虚构置业有限公司
卖方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：常州市天宁区虚构路15号虚构城。卖方负责供货并安装客梯2台。

第二条 合同价款
设备总价为人民币300,000元，安装总价为人民币100,000元。

第三条 付款方式
设备付款方式：1. 合同签订后买方支付设备总价的30%作为定金；2. 发货前买方付至设备总价的90%；3. 余款10%为质保金，质保期满后付清。
安装付款方式：1. 安装进场后买方支付安装合同价的30%。2. 电梯经政府部门验收合格后30日内，买方付至安装合同价的95%，该笔款支付最晚不超过安装完成之日起6个月。3. 留安装合同价的5%作为质保金，质保期（自验收合格之日起24个月）满后无息付清。""",
        """第四条 违约责任
买方逾期付款的，应向卖方支付逾期付款利息。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
买方（盖章）：常州虚构置业有限公司
卖方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年2月22日""",
    ])
    for i, code in enumerate(["31103204202400000151", "31103204202400000152"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-95{i:02d}", "user": "常州虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年9月19日", "approve_date": "2024年9月26日",
            "site": "常州市天宁区虚构路15号虚构城", "model": "HGP",
        })


def case_toc_guided() -> None:
    """长扫描合同按目录定位读页（#12）：合同 64 页，第 2 页总目录按「页数」列出各部分，中间 50 页是技术参数表；
    专用条件第 19 条只写「采用相类于主合同解决争议方式处理」，仲裁机构写在第 63 页专用条件附录。从头顺序读到
    50 页上限读不到第 63 页；按目录先读合同协议书和专用条件，22 页内读到。缓存只录了按目录读的这些页：
    以后改动若改回顺序读，严格回放即缓存未命中、CI 失败。"""
    case = "虚构目录案P"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000016盐城虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000116", "title": "AH9000016盐城虚构置业有限公司虚构府项目",
        "contract_no": "AH9000016", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "盐城虚构置业有限公司", "contact": "虚构戌", "contact_phone": "13800000016",
        "buyer_address": "盐城市亭湖区虚构路16号", "site": "盐城市亭湖区虚构路16号虚构府",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-03-01", "qty": "2", "qty_actual": "2",
        "total": "100,000.00", "paid": "30,000.00", "unpaid": "70,000.00",
        "gov_accept": "2024-11-20", "last_pay_date": "2024-06-01", "reason": "电梯已验收，买方未付验收款。",
    })
    tech = [f"技术参数表（第{n}页）\n序号{n}：电梯额定载重、速度、层站数等参数，详见附表。" for n in range(1, 51)]
    _scanned_pdf(os.path.join(ROOT, case, "materials", "盐城虚构府项目电梯安装合同文件.pdf"), [
        """盐城虚构府项目电梯安装

合 同 文 件

发包方：盐城虚构置业有限公司
分包方：日立电梯（中国）有限公司梧桐分公司""",
        """合同目录

| 序号 | 文件内容 | 页数 |
| 1 | 合同协议书 | 3 |
| 2 | 技术参数表 | 50 |
| 3 | 分包合同专用条件及其附录 | 6 |""",
        "合同协议书",
        """合同协议书
合同编号：AH9000016
发包方：盐城虚构置业有限公司（以下简称雇主）
分包方：日立电梯（中国）有限公司梧桐分公司（以下简称分包商）
工程地点：盐城市亭湖区虚构路16号。分包商负责安装电梯共2台，安装总价为人民币100,000元。""",
        """6. 付款方式
6.1 电梯进场后10日内，雇主支付合同总价的30%。
6.2 电梯经政府验收合格后30日内，雇主支付至合同总价的100%。""",
        """本协议书由双方盖章立据。（以下无正文）
发包方（盖章）：盐城虚构置业有限公司
分包方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年3月5日""",
        "技术参数表",
        *tech,
        "分包合同专用条件及其附录",
        """分包合同专用条件
16.9 付款方式
所有支付给分包商的款项，应按合同协议书第6条及本分包合同附录所规定的方式支付。""",
        """分包合同专用条件
18.1 分包合同的终止
第18.1款有下列修改：在「承包商」前加上「雇主或工程师或」。""",
        """分包合同专用条件
19. 争端的解决
无论是工程施工期间或竣工之后，雇主和分包商之间产生的任何争端，均应采用相类于主合同解决争议方式处理。""",
        """分包合同专用条件
20.1 发出通知和指示
所有通知均应以书面形式送达对方的主要营业地点。""",
        """分包合同专用条件附录

预付款　　　　　16.8　　参见合同协议书第6条
支付的货币　　　22　　　人民币元
仲裁机构　　　　19　　　上海国际经济贸易仲裁委员会""",
        """分包合同专用条件附录（续）
分项工程定义：不适用。""",
    ])
    for i, code in enumerate(["31103209202400000161", "31103209202400000162"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-94{i:02d}", "user": "盐城虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年11月13日", "approve_date": "2024年11月20日",
            "site": "盐城市亭湖区虚构路16号虚构府", "model": "HGP",
        })


def case_toc_breach_not_agreed() -> None:
    """长扫描合同按目录读完条款部分、仍没有甲方逾期付款违约条款（#175，用户选定）：合同 93 页，第 2 页目录按「页数」
    列出合同协议书 3 页、技术参数表 80 页、专用条件 6 页；签章页只写「盖章 2024-03-05」，不像签章页的固定写法，
    按需 OCR 一直读到合同上限 80 页、技术参数表没读完。条款部分（协议书、专用条件）都读到了，没有违约条款 →
    按合同未约定写逾期付款利息 + 一年期 LPR，标待核实；不再只提示「页数已达上限」。"""
    case = "虚构目录违约案Q"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000017盐城虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000117", "title": "AH9000017盐城虚构置业有限公司虚构苑项目",
        "contract_no": "AH9000017", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "盐城虚构置业有限公司", "contact": "虚构亥", "contact_phone": "13800000017",
        "buyer_address": "盐城市亭湖区虚构路17号", "site": "盐城市亭湖区虚构路17号虚构苑",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-03-01", "qty": "2", "qty_actual": "2",
        "total": "100,000.00", "paid": "30,000.00", "unpaid": "70,000.00",
        "gov_accept": "2024-11-22", "last_pay_date": "2024-06-01", "reason": "电梯已验收，买方未付验收款。",
    })
    tech = [f"技术参数表（第{n}页）\n序号{n}：电梯额定载重、速度、层站数等参数，详见附表。" for n in range(1, 81)]
    _scanned_pdf(os.path.join(ROOT, case, "materials", "盐城虚构苑项目电梯安装合同文件.pdf"), [
        """盐城虚构苑项目电梯安装

合 同 文 件

发包方：盐城虚构置业有限公司
分包方：日立电梯（中国）有限公司梧桐分公司""",
        """合同目录

| 序号 | 文件内容 | 页数 |
| 1 | 合同协议书 | 3 |
| 2 | 技术参数表 | 80 |
| 3 | 分包合同专用条件 | 6 |""",
        "合同协议书",
        """合同协议书
合同编号：AH9000017
发包方：盐城虚构置业有限公司（以下简称雇主）
分包方：日立电梯（中国）有限公司梧桐分公司（以下简称分包商）
工程地点：盐城市亭湖区虚构路17号。分包商负责安装电梯共2台，安装总价为人民币100,000元。""",
        """6. 付款方式
6.1 电梯进场后10日内，雇主支付合同总价的30%。
6.2 电梯经政府验收合格后30日内，雇主支付至合同总价的100%。""",
        """本协议书由双方盖章立据：

发包方　　　　　盖章
分包方　　　　　盖章　2024-03-05""",
        "技术参数表",
        *tech,
        "分包合同专用条件",
        """分包合同专用条件
16.9 付款方式
所有支付给分包商的款项，应按合同协议书第6条规定的方式支付。""",
        """分包合同专用条件
18.1 分包合同的终止
第18.1款有下列修改：在「承包商」前加上「雇主或工程师或」。""",
        """分包合同专用条件
19. 争端的解决
因本合同发生的争议，双方协商不成的，任何一方可向工程所在地人民法院提起诉讼。""",
        """分包合同专用条件
20.1 发出通知和指示
所有通知均应以书面形式送达对方的主要营业地点。""",
        """分包合同专用条件
22. 货币
本合同以人民币计价和支付。""",
    ])
    for i, code in enumerate(["31103209202400000171", "31103209202400000172"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-93{i:02d}", "user": "盐城虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年11月15日", "approve_date": "2024年11月22日",
            "site": "盐城市亭湖区虚构路17号虚构苑", "model": "HGP",
        })


def case_no_dispute_clause() -> None:
    """合同没有争议解决条款（新案件核对）：按未约定、依民诉法第二十四条向被告住所地法院起诉，不按工程所在地推定；
    起诉状不写「依据案涉合同……约定」那半句。工程在上海市杨浦区，审批表买方地址在广州市海珠区 → 广州市海珠区人民法院。"""
    case = "虚构未约定管辖案R"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000018广州虚构建设有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000118", "title": "AH9000018广州虚构建设有限公司虚构中心项目",
        "contract_no": "AH9000018", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "广州虚构建设有限公司", "contact": "虚构子", "contact_phone": "13800000018",
        "buyer_address": "广州市海珠区虚构中路18号", "site": "上海市杨浦区虚构路18号虚构中心",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-04-08", "qty": "2", "qty_actual": "2",
        "total": "70,000.00", "paid": "35,000.00", "unpaid": "35,000.00",
        "gov_accept": "2024-10-18", "last_pay_date": "2024-08-01", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "上海虚构中心项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000018
甲方：广州虚构建设有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

一、总则
工程地点：上海市杨浦区虚构路18号。乙方负责安装电梯2台。

二、合同价格及付款方式
2.1 本合同安装总价为人民币70,000元（大写：柒万元整）。
2.2 电梯进场后10日内，甲方支付合同价款的50%；电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

三、违约责任
3.1 乙方未按约定期限竣工的，应承担甲方因此造成的直接损失。

四、其他
4.1 本合同一式肆份，甲乙双方各执贰份。

（以下无正文）
甲方（盖章）：广州虚构建设有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年4月10日""",
    ])
    for i, code in enumerate(["31103101202400000181", "31103101202400000182"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-92{i:02d}", "user": "广州虚构建设有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年10月11日", "approve_date": "2024年10月18日",
            "site": "上海市杨浦区虚构路18号虚构中心", "model": "HGP",
        })


def case_sign_stamp_misread() -> None:
    """签约日期戳疑似识别有误 + 末期质保金分两次付（新案件核对）：扫描合同签章页日期戳为「2024-08-03」，
    **普通识别和签署栏专用识别的缓存是人为改过的**——都写成「2024-03-03」（模拟真实案件里日期戳的 8 盖得淡、
    读成 3），审批表签约时间 2024-08-03 → 「需处理」清单的「请留意」提醒「只差一位易混数字，疑似识别有误」（只提醒、不改值）。
    付款条款 5.2.5「合同价的3%为质保金……一年后支付1.5%，期满后支付1.5%」只用逗号分隔 → 按 3% 算一期，
    累计到 100%，引用写到欠款对应的 5.2.3–5.2.5。"""
    case = "虚构日期戳案S"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000019泰州虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000119", "title": "AH9000019泰州虚构置业有限公司虚构湾项目",
        "contract_no": "AH9000019", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "泰州虚构置业有限公司", "contact": "虚构丑", "contact_phone": "13800000019",
        "buyer_address": "泰州市海陵区虚构路19号", "site": "泰州市海陵区虚构路19号虚构湾",
        "contract_type": "买卖合同", "amount_label": "买卖", "sign_date": "2024-08-03", "qty": "2", "qty_actual": "2",
        "total": "100,000.00", "paid": "77,000.00", "unpaid": "23,000.00",
        "gov_accept": "2025-03-20", "last_pay_date": "2024-12-01", "reason": "电梯已验收，买方未付验收款及质保金。",
    })
    _scanned_pdf(os.path.join(ROOT, case, "materials", "泰州虚构湾项目电梯采购合同.pdf"), [
        """电梯采购合同

合同编号：AH9000019
甲方：泰州虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 标的
乙方向甲方供应电梯2台，交货地点：泰州市海陵区虚构路19号。合同总价为人民币100,000元。""",
        """第五条 付款方式
5.2 甲方应按以下付款计划完成合同价的支付：
5.2.1 合同签订后十五天内，甲方支付供货总价的5%；
5.2.2 排产前十五天内，甲方支付供货总价的15%；
5.2.3 电梯运达现场验收后十五日内，甲方支付合同总价的60%；
5.2.4 验收付款，付款额为合同价的17%，政府有关部门验收合格之日起十五日内支付；
5.2.5 最终付款，合同价的3%为质保金(无息)。在保修期开始一年后的十五天内，甲方支付供货总价的1.5%，在保修期满后的十五天内，甲方支付供货总价的1.5%。""",
        """第六条 违约责任
甲方逾期付款的，应按应付未付款的每日万分之三向乙方支付违约金。

第七条 争议解决
因本合同发生的争议，双方协商不成的，向交货地点所在地人民法院提起诉讼。""",
        """（以下无正文）
甲方（盖章）：泰州虚构置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
2024-08-03""",
    ])
    for i, code in enumerate(["31103212202500000191", "31103212202500000192"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2025-91{i:02d}", "user": "泰州虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2025年3月13日", "approve_date": "2025年3月20日",
            "site": "泰州市海陵区虚构路19号虚构湾", "model": "HGP",
        })


def case_concatenated_item_no() -> None:
    """付款条款父编号直接接项号（新案件核对，确认单（五）第 17 题）：「3.1 设备合同付款方式」下各项印成 3.11、3.12、
    3.13、3.14，再接「3.2 账号确认」；已付 90%、欠款对上 3.14 结算款 → 引用按律师写法写「第3.1.4条」，引用原文照抄。"""
    case = "虚构项号连写案T"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000020杭州虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000120", "title": "AH9000020杭州虚构置业有限公司虚构庭项目",
        "contract_no": "AH9000020", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "杭州虚构置业有限公司", "contact": "虚构寅", "contact_phone": "13800000020",
        "buyer_address": "杭州市拱墅区虚构路20号", "site": "杭州市拱墅区虚构路20号虚构庭",
        "contract_type": "买卖合同", "amount_label": "买卖", "sign_date": "2024-05-06", "qty": "2", "qty_actual": "2",
        "total": "200,000.00", "paid": "180,000.00", "unpaid": "20,000.00",
        "gov_accept": "2024-11-22", "last_pay_date": "2024-12-10", "reason": "电梯已验收并结算，买方未付结算款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "杭州虚构庭项目电梯设备买卖合同.pdf"), [
        """电梯设备买卖合同

合同编号：AH9000020
甲方：杭州虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 合同标的
乙方向甲方供应电梯2台，交货地点：杭州市拱墅区虚构路20号。设备合同总金额为人民币200,000元（大写：贰拾万元整）。

第三条 付款方式
3.1 设备合同付款方式：
3.11 排产款：排产前15个工作日内，甲方向乙方支付本次排产设备总金额的20%的排产款；
3.12 发货款：产品交货前15个工作日内，甲方向乙方支付本批次设备总金额的50%的发货款；
3.13 验收款：经甲方及政府相关部门验收合格后25个工作日内，甲方向乙方支付本批次设备总金额的20%的验收款；
3.14 结算款：办理结算完成后25个工作日内，甲方向乙方支付至设备结算金额的100%。
3.2 账号确认：甲方按本合同所列乙方账户付款。

第六条 违约责任
甲方逾期付款的，应按应付未付款的每日万分之五向乙方支付违约金。

第八条 争议解决
因本合同发生的争议，双方协商不成的，向交货地点所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：杭州虚构置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年5月6日""",
    ])
    for i, code in enumerate(["31103301202400000201", "31103301202400000202"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-93{i:02d}", "user": "杭州虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年11月15日", "approve_date": "2024年11月22日",
            "site": "杭州市拱墅区虚构路20号虚构庭", "model": "HGP",
        })


def case_strategic_original_and_supplement() -> None:
    """战略合作合同原文与补充协议都上传（#141，确认单（六）第 5 题）：主合同用「1 …」「2 …」这样的阿拉伯数字编条款，
    第 2 条写争议的解决按「战略合同」执行（三份合同都是扫描件，走按需 OCR，与真实案件一致）；补充协议第三条与原文第 10 条（「10 争议」）都约定仲裁 → 以原文为准，
    位置写「第2条及战略合同第10条」（律师文书写阿拉伯数字），仲裁申请书、致虚构仲裁委员会。"""
    case = "虚构战略原文案U"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000021南京虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000121", "title": "AH9000021南京虚构置业有限公司虚构苑项目",
        "contract_no": "AH9000021", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "南京虚构置业有限公司", "contact": "虚构卯", "contact_phone": "13800000021",
        "buyer_address": "南京市鼓楼区虚构路21号", "site": "南京市鼓楼区虚构路21号虚构苑",
        "contract_type": "买卖合同", "amount_label": "买卖", "sign_date": "2024-06-12", "qty": "2", "qty_actual": "2",
        "total": "300,000.00", "paid": "270,000.00", "unpaid": "30,000.00",
        "gov_accept": "2024-12-16", "last_pay_date": "2025-01-10", "reason": "电梯已验收并移交，买方未付验收款。",
    })
    _scanned_pdf(os.path.join(ROOT, case, "materials", "南京虚构苑项目电梯设计及供货合同.pdf"), [
        """南京虚构苑项目电梯设计及供货合同

合同编号：AH9000021
购货方：南京虚构置业有限公司
供货方：日立电梯（中国）有限公司梧桐分公司

就题述项目物料供应采购事宜，通过友好协商后按下列条款签订：

1 以下文件为本合同的组成部分：
(1) 本合同书；
(2) 虚构集团与供货方签署的虚构集团电梯战略合作合同文件以及其后的补充协议（以下简称“战略合同”）。

2 本合同的供货范围、货款结算和支付、保修期、违约责任、争议的解决与其他约定按“战略合同”内相关条款执行，其中：
(1) 本合同电梯2台，合同总价为人民币300,000元；
(2) 电梯到货后15日内，购货方支付合同总价的60%；电梯经政府验收合格后15日内，购货方支付至合同总价的100%。

3 购货方逾期付款的，应按应付未付款的每日万分之三向供货方支付违约金。

（以下无正文）
购货方（盖章）：南京虚构置业有限公司
供货方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年6月12日""",
    ])
    _scanned_pdf(os.path.join(ROOT, case, "materials", "虚构集团电梯战略合作合同.pdf"), [
        """虚构集团电梯战略合作合同

甲方：虚构集团有限公司
乙方：日立电梯（中国）有限公司

1 合作范围
甲方下属各项目公司向乙方采购电梯设备，具体以各项目采购合同为准。

9 文件解释顺序
本合同及其附件均为合同的组成部分，内容不一致时以本合同条款为准。

10 争议
凡因执行本合同所发生的或与本合同有关的一切争议，双方应尝试通过友好协商解决；若协商不能达成一致意见的，应把争议事项提交虚构国际仲裁委员会仲裁处理。仲裁裁决是终局的，对双方均有约束力。

11 其他
本合同自双方盖章之日起生效。""",
    ])
    _scanned_pdf(os.path.join(ROOT, case, "materials", "虚构集团战略合作协议补充协议三.pdf"), [
        """虚构集团电梯战略合作协议补充协议（三）

甲方：虚构集团有限公司
乙方：日立电梯（中国）有限公司

第一条 合作期限
原战略合作合同有效期延长至2026年12月31日。

第三条 争议解决
任何因本协议或履行本协议所产生的分歧或争议应由双方友好协商解决。若协商不能达成一致意见的，应把争议事项提交虚构国际仲裁委员会仲裁处理。

第四条 其他
本补充协议未约定事项，仍按原战略合作合同执行。""",
    ])
    for i, code in enumerate(["31103201202400000211", "31103201202400000212"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-94{i:02d}", "user": "南京虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年12月9日", "approve_date": "2024年12月16日",
            "site": "南京市鼓楼区虚构路21号虚构苑", "model": "HGP",
        })


def case_unrecognized_rate() -> None:
    """违约条款写了具体计付标准、系统没识别出费率（确认单（九）第 4 题）+ 约定被告住所地法院、工商住址未填
    （确认单（九）第 2 题）：文字版安装合同第 3.2 条「每逾期一日按应付未付款项的万分之五支付逾期付款利息」，
    **LLM 缓存是人为改过的**——利率字段改成未识别（模拟抽取漏抽费率），条款原文照录 → 先按一年期 LPR 写、标待核实，
    出处提醒按原文核对；争议条款约定甲方住所地法院，审批表买方地址在无锡市梁溪区 → 不据此推断，法院留空。"""
    case = "虚构未识别费率案V"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000022无锡虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000122", "title": "AH9000022无锡虚构置业有限公司虚构园项目",
        "contract_no": "AH9000022", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "无锡虚构置业有限公司", "contact": "虚构卯", "contact_phone": "13800000022",
        "buyer_address": "无锡市梁溪区虚构路22号", "site": "无锡市滨湖区虚构路22号虚构园",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-05-16", "qty": "2", "qty_actual": "2",
        "total": "80,000.00", "paid": "40,000.00", "unpaid": "40,000.00",
        "gov_accept": "2024-11-20", "last_pay_date": "2024-09-01", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "无锡虚构园项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000022
甲方：无锡虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

一、总则
工程地点：无锡市滨湖区虚构路22号虚构园。乙方负责安装电梯2台。

二、合同价格及付款方式
2.1 本合同安装总价为人民币80,000元（大写：捌万元整）。
2.2 电梯进场后10日内，甲方支付合同价款的50%；电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

三、违约责任
3.1 乙方未按约定期限竣工的，应承担甲方因此造成的直接损失。
3.2 甲方未按本合同约定付款的，每逾期一日，按应付未付款项的万分之五向乙方支付逾期付款利息。

四、争议解决
4.1 因本合同发生的争议，双方协商解决；协商不成的，任何一方可向甲方住所地人民法院提起诉讼。

五、其他
5.1 本合同一式肆份，甲乙双方各执贰份。

（以下无正文）
甲方（盖章）：无锡虚构置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年5月16日""",
    ])
    for i, code in enumerate(["31103202202400000221", "31103202202400000222"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-95{i:02d}", "user": "无锡虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年11月13日", "approve_date": "2024年11月20日",
            "site": "无锡市滨湖区虚构路22号虚构园", "model": "HGP",
        })


def case_unpicked_litigation_or_arbitration() -> None:
    """争议条款列了诉讼和仲裁两种方式、却没写选哪一种（确认单（八）第 1 题）：先按诉讼（工程所在地法院），
    文书类型与管辖的出处提示律师核对原件；起诉状引用的条款原文照抄全文。"""
    case = "虚构诉讼仲裁未选案W"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000022成都虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000122", "title": "AH9000022成都虚构置业有限公司虚构府项目",
        "contract_no": "AH9000022", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "成都虚构置业有限公司", "contact": "虚构辰", "contact_phone": "13800000022",
        "buyer_address": "成都市锦江区虚构路22号", "site": "成都市武侯区虚构路22号虚构府",
        "contract_type": "买卖合同", "amount_label": "买卖", "sign_date": "2024-07-08", "qty": "2", "qty_actual": "2",
        "total": "260,000.00", "paid": "234,000.00", "unpaid": "26,000.00",
        "gov_accept": "2025-01-14", "last_pay_date": "2025-02-10", "reason": "电梯已验收，买方未付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "成都虚构府项目电梯采购合同.pdf"), [
        """电梯采购合同

合同编号：AH9000022
甲方：成都虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 标的
乙方向甲方供应电梯2台，工程地点：成都市武侯区虚构路22号虚构府。合同总价为人民币260,000元。

第五条 付款方式
5.1 电梯到货后15日内，甲方支付合同总价的90%。
5.2 电梯经政府验收合格后15日内，甲方支付至合同总价的100%。

第十六条 违约责任
甲方逾期付款的，应按应付未付款的每日万分之三向乙方支付违约金。

第十七条 争议解决
凡与合同履行有关而引起的一切争议，双方应首先通过友好协商解决，如经协商后仍不能达成协议时，任何一方可以按以下方式____解决（具体项目签约时由甲方选择）：(1)向工程所在地法院提起诉讼；(2)向工程所在地仲裁委员会提请仲裁。

（以下无正文）
甲方（盖章）：成都虚构置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年7月8日""",
    ])
    for i, code in enumerate(["31105101202500000221", "31105101202500000222"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2025-95{i:02d}", "user": "成都虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2025年1月7日", "approve_date": "2025年1月14日",
            "site": "成都市武侯区虚构路22号虚构府", "model": "HGP",
        })


def case_mixed_interest_penalty_cap() -> None:
    """同一条违约条款里利息、违约金用逗号连写（确认单（八）第 4 题）+ 写了计付标准、费率没识别出而先按 LPR 写时，
    合同约定的上限照写（确认单（九）第 4 题、（八）第 3 题）：文字版安装合同第 3.2 条「每逾期一日按……万分之三
    支付逾期付款利息，逾期超过90日的，另应按合同总价的5%支付违约金，逾期付款利息累计最高不超过合同总价的10%」，
    **LLM 缓存是人为改过的**——利率字段改成未识别（同虚构未识别费率案V）→ 诉请写逾期付款利息（费率所在分句叫「利息」），
    利率先按一年期 LPR 写、标待核实，括号末尾照写「累计最高不超过合同总价的10%」，
    不取第 3.1 条乙方逾期竣工的上限（「最高不超过合同总价的5%」），也不按 3.1 条的「违约金」定叫法（费率数字与甲方的相同，#443）。"""
    case = "虚构利息违约金连写案X"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000024常州虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000124", "title": "AH9000024常州虚构置业有限公司虚构湾项目",
        "contract_no": "AH9000024", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "常州虚构置业有限公司", "contact": "虚构巳", "contact_phone": "13800000024",
        "buyer_address": "常州市天宁区虚构路24号", "site": "常州市新北区虚构路24号虚构湾",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-04-09", "qty": "2", "qty_actual": "2",
        "total": "90,000.00", "paid": "45,000.00", "unpaid": "45,000.00",
        "gov_accept": "2024-10-15", "last_pay_date": "2024-08-20", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "常州虚构湾项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000024
甲方：常州虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

一、总则
工程地点：常州市新北区虚构路24号虚构湾。乙方负责安装电梯2台。

二、合同价格及付款方式
2.1 本合同安装总价为人民币90,000元（大写：玖万元整）。
2.2 电梯进场后10日内，甲方支付合同价款的50%；电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

三、违约责任
3.1 乙方未按约定期限竣工的，每逾期一日按合同总价的万分之三向甲方支付违约金，最高不超过合同总价的5%。
3.2 甲方未按本合同约定付款的，每逾期一日按应付未付款项的万分之三向乙方支付逾期付款利息，逾期超过90日的，甲方另应按合同总价的5%向乙方支付违约金，逾期付款利息累计最高不超过合同总价的10%。

四、争议解决
4.1 因本合同发生的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。

五、其他
5.1 本合同一式肆份，甲乙双方各执贰份。

（以下无正文）
甲方（盖章）：常州虚构置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年4月9日""",
    ])
    for i, code in enumerate(["31103204202400000241", "31103204202400000242"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-96{i:02d}", "user": "常州虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年10月8日", "approve_date": "2024年10月15日",
            "site": "常州市新北区虚构路24号虚构湾", "model": "HGP",
        })


def case_dispute_pick_after_list() -> None:
    """争议条款的选择写在选项列表之后、选项用「1、2、」编号（确认单（八）第 1 题的反面：合同已选，不套「先按诉讼」，
    #183 评审）：文字版买卖合同第十五条「按以下方式解决：1、向工程所在地人民法院提起诉讼；2、向工程所在地仲裁委员会
    提请仲裁。双方选定第1项。」→ 按选中的诉讼项，民事起诉状、工程所在地（南通市崇川区）人民法院，出处不带核对提示。"""
    case = "虚构列表后选定案Y"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000025南通虚构置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000125", "title": "AH9000025南通虚构置业有限公司虚构庭项目",
        "contract_no": "AH9000025", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "南通虚构置业有限公司", "contact": "虚构午", "contact_phone": "13800000025",
        "buyer_address": "南通市港闸区虚构路25号", "site": "南通市崇川区虚构路25号虚构庭",
        "contract_type": "买卖合同", "amount_label": "买卖", "sign_date": "2024-03-12", "qty": "2", "qty_actual": "2",
        "total": "240,000.00", "paid": "216,000.00", "unpaid": "24,000.00",
        "gov_accept": "2024-09-10", "last_pay_date": "2024-10-08", "reason": "电梯已验收，买方未付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "南通虚构庭项目电梯采购合同.pdf"), [
        """电梯采购合同

合同编号：AH9000025
甲方：南通虚构置业有限公司
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 标的
乙方向甲方供应电梯2台，工程地点：南通市崇川区虚构路25号虚构庭。合同总价为人民币240,000元。

第五条 付款方式
5.1 电梯到货后15日内，甲方支付合同总价的90%。
5.2 电梯经政府验收合格后15日内，甲方支付至合同总价的100%。

第十四条 违约责任
甲方逾期付款的，应按应付未付款的每日万分之三向乙方支付违约金。

第十五条 争议解决
因本合同引起的争议，双方协商解决；协商不成的，任何一方可以按以下方式解决：1、向工程所在地人民法院提起诉讼；2、向工程所在地仲裁委员会提请仲裁。双方选定第1项。

（以下无正文）
甲方（盖章）：南通虚构置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年3月12日""",
    ])
    for i, code in enumerate(["31103206202400000251", "31103206202400000252"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-97{i:02d}", "user": "南通虚构置业有限公司",
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年9月3日", "approve_date": "2024年9月10日",
            "site": "南通市崇川区虚构路25号虚构庭", "model": "HGP",
        })


def _sales_case(
    case: str, n: str, buyer: str, district: str, city: str, proj: str, contact: str, dates: dict, money: dict,
    breach: str, dispute: str, extra_pages: list[str] | None = None,
    contract_name: str | None = None, watermark: list[str] | None = None, seal_page: bool = False,
    approve_dates: tuple[str, str] | None = None, report_remark: str | None = None,
    approval_no: str | None = None, contract_no: str | None = None,
) -> None:
    """
    文字版买卖合同 + 审批表 + 两份验收报告；违约条款、争议条款由调用方给（#183 评审的几件争议 / 叫法案件共用）。
    extra_pages：合同正文之后的附录页（虚构附录分会案AF）。
    contract_name、watermark：合同文件名（默认「XX项目电梯采购合同.pdf」）与每页水印行（虚构签章水印案AW）。
    seal_page：合同分成三页——封面（标题、编号、甲方 / 乙方、第一条）、条款页、签章页（虚构签章页案BC）；
    默认整份合同一页。
    approve_dates：两份验收报告各自的批准日期（默认都用 dates["accept_cn"]；虚构断行日期案BB）。
    report_remark：两份验收报告首页表格末尾的一行（虚构代码末位案BL）。
    approval_no、contract_no：审批表合同号栏、合同封面各自写的合同编号（默认都是「AH90000{n}」；虚构代码末位案BL）。
    """
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    site = f"{city}{district}虚构路{n}号{proj}"
    _approval(case, f"AH90000{n}{buyer}诉讼审批表.pdf", {
        "serial": f"SS2099-0001{n}", "title": f"AH90000{n}{buyer}{proj}项目",
        "contract_no": approval_no or f"AH90000{n}", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": contact, "contact_phone": f"138000000{n}",
        "buyer_address": dates["buyer_address"], "site": site,
        "contract_type": "买卖合同", "amount_label": "买卖", "sign_date": dates["sign_iso"], "qty": "2", "qty_actual": "2",
        "total": money["total"], "paid": money["paid"], "unpaid": money["unpaid"],
        "gov_accept": dates["accept_iso"], "last_pay_date": dates["last_pay"], "reason": "电梯已验收，买方未付验收款。",
    })
    contract_name = contract_name or f"{city[:2]}{proj}项目电梯采购合同.pdf"
    cover = f"""电梯采购合同

合同编号：{contract_no or f"AH90000{n}"}
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 标的
乙方向甲方供应电梯2台，工程地点：{site}。合同总价为人民币{money["total"][:-3]}元。"""
    clauses = f"""第五条 付款方式
5.1 电梯到货后15日内，甲方支付合同总价的90%。
5.2 电梯经政府验收合格后15日内，甲方支付至合同总价的100%。

第十四条 违约责任
{breach}

第十五条 争议解决
{dispute}"""
    sign = f"""（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：{dates["sign_cn"]}"""
    body = [cover, clauses, sign] if seal_page else ["\n\n".join([cover, clauses, sign])]
    _text_pdf(os.path.join(ROOT, case, "materials", contract_name), [*body, *(extra_pages or [])], watermark)
    approve_dates = approve_dates or (dates["accept_cn"], dates["accept_cn"])
    for i, code in enumerate([f"311032{n}202400000{n}1", f"311032{n}202400000{n}2"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-9{n}{i}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": dates["inspect_cn"], "approve_date": approve_dates[i - 1],
            "site": site, "model": "HGP", "remark": report_remark,
        })


_BREACH_PENALTY = "甲方逾期付款的，应按应付未付款的每日万分之三向乙方支付违约金。"
_LIT_ARB = "(1)向工程所在地人民法院提起诉讼；(2)向工程所在地仲裁委员会提请仲裁。"


def case_penalty_named_with_interest_basis() -> None:
    """违约条款叫「违约金」、计算方式里写了「利息」（确认单（八）第 4 题，#183 第四轮评审）+ 争议条款「方式____解决」
    留了空格，列表后却写「双方选第二种方式」（系统认不出的选择写法；#183 第四、五轮评审 P1：列表后有可能是选择的文字时
    不当成没选、不改判诉讼）：
    第十四条「甲方逾期付款的，应支付违约金，违约金按应付未付款每日万分之三的利息计算」→ 叫法看主语，写违约金；
    第十五条 → 不先按诉讼，按原规则判仲裁申请书，出处提示「系统无法判断是否已选」、标待核实。"""
    _sales_case(
        "虚构违约金利息计算案Z", "26", "扬州虚构置业有限公司", "邗江区", "扬州市", "虚构苑", "虚构未",
        {"buyer_address": "扬州市广陵区虚构路26号", "sign_iso": "2024-02-20", "sign_cn": "2024年2月20日",
         "accept_iso": "2024-08-16", "accept_cn": "2024年8月16日", "inspect_cn": "2024年8月9日", "last_pay": "2024-09-05"},
        {"total": "300,000.00", "paid": "270,000.00", "unpaid": "30,000.00"},
        "甲方逾期付款的，应支付违约金，违约金按应付未付款每日万分之三的利息计算。",
        f"因本合同引起的争议，双方协商解决；协商不成的，双方同意按以下方式____解决：{_LIT_ARB}双方选第二种方式。",
    )


def case_dispute_checked_option() -> None:
    """争议条款在选项前打勾「√」（#183 第三轮评审）：第十五条「按以下方式解决：(1)√向工程所在地人民法院提起诉讼；
    (2)向苏州仲裁委员会提请仲裁」→ 按打勾的诉讼项，民事起诉状、工程所在地（镇江市京口区）人民法院。"""
    _sales_case(
        "虚构勾选方式案AA", "27", "镇江虚构置业有限公司", "京口区", "镇江市", "虚构城", "虚构申",
        {"buyer_address": "镇江市润州区虚构路27号", "sign_iso": "2024-01-15", "sign_cn": "2024年1月15日",
         "accept_iso": "2024-07-12", "accept_cn": "2024年7月12日", "inspect_cn": "2024年7月5日", "last_pay": "2024-08-01"},
        {"total": "220,000.00", "paid": "198,000.00", "unpaid": "22,000.00"},
        _BREACH_PENALTY,
        "因本合同引起的争议，双方协商解决；协商不成的，任何一方可以按以下方式解决：(1)√向工程所在地人民法院提起诉讼；"
        "(2)向苏州仲裁委员会提请仲裁。",
    )


def case_dispute_colon_only() -> None:
    """争议条款列了诉讼、仲裁两项，引导语后只有冒号、没有空格，列表后也没有别的话（#183 第五轮评审）：
    「双方同意按以下方式：(1)……法院……；(2)……仲裁委员会……」——没看到空格，系统确认不了「合同未选择」，
    往保守方向按原规则判仲裁申请书，出处提示「系统无法判断是否已选（若合同确未选择，应先按诉讼）」、标待核实。"""
    _sales_case(
        "虚构只有冒号案AB", "28", "泰州虚构置业有限公司", "海陵区", "泰州市", "虚构里", "虚构酉",
        {"buyer_address": "泰州市高港区虚构路28号", "sign_iso": "2024-03-05", "sign_cn": "2024年3月5日",
         "accept_iso": "2024-09-03", "accept_cn": "2024年9月3日", "inspect_cn": "2024年8月27日", "last_pay": "2024-09-25"},
        {"total": "260,000.00", "paid": "234,000.00", "unpaid": "26,000.00"},
        _BREACH_PENALTY,
        f"因本合同引起的争议，双方协商解决；协商不成的，双方同意按以下方式：{_LIT_ARB}",
    )


def case_dispute_either_unlisted() -> None:
    """争议条款不分项写「可向……法院起诉，也可向……仲裁委员会申请仲裁」（确认单（八）第 1 题字面范围内，是否先按诉讼
    待确认单（十）第 1 题）：按原规则判仲裁申请书，出处提示「系统无法判断是否已选」、标待核实。"""
    _sales_case(
        "虚构可诉可裁案AC", "29", "宿迁虚构置业有限公司", "宿城区", "宿迁市", "虚构湖", "虚构戌",
        {"buyer_address": "宿迁市宿豫区虚构路29号", "sign_iso": "2024-04-18", "sign_cn": "2024年4月18日",
         "accept_iso": "2024-10-22", "accept_cn": "2024年10月22日", "inspect_cn": "2024年10月15日", "last_pay": "2024-11-12"},
        {"total": "280,000.00", "paid": "252,000.00", "unpaid": "28,000.00"},
        _BREACH_PENALTY,
        "因本合同引起的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院起诉，也可向工程所在地仲裁委员会申请仲裁。",
    )


def case_dispute_letter_options() -> None:
    """争议条款选项用字母编号、选的是 B（仲裁）（#183 第四轮评审 P3）：「按以下方式B解决：(A)向……法院提起诉讼；
    (B)向苏州仲裁委员会提请仲裁」→ 字母编号认不出，按原规则判仲裁申请书、提示「系统无法判断是否已选」；
    不能当成没选改判诉讼。"""
    _sales_case(
        "虚构字母选项案AD", "30", "淮安虚构置业有限公司", "清江浦区", "淮安市", "虚构岸", "虚构亥",
        {"buyer_address": "淮安市淮阴区虚构路30号", "sign_iso": "2024-05-09", "sign_cn": "2024年5月9日",
         "accept_iso": "2024-11-12", "accept_cn": "2024年11月12日", "inspect_cn": "2024年11月5日", "last_pay": "2024-12-03"},
        {"total": "240,000.00", "paid": "216,000.00", "unpaid": "24,000.00"},
        _BREACH_PENALTY,
        "因本合同引起的争议，双方协商解决；协商不成的，任何一方可以按以下方式B解决：(A)向工程所在地人民法院提起诉讼；"
        "(B)向苏州仲裁委员会提请仲裁。",
    )


def case_dispute_space_blank() -> None:
    """争议条款引导语处用一串空格留空（PDF 画线留空，抽出来只剩空格，#183 第五、六轮评审）：
    「任何一方可以按以下方式      解决：(1)……法院……；(2)……仲裁委员会……」→ 算「那一格空着」，先按诉讼（确认单（八）
    第 1 题），民事起诉状、工程所在地（盐城市亭湖区）人民法院，出处提示核对、标待核实。"""
    _sales_case(
        "虚构空格留空案AE", "31", "盐城虚构置业有限公司", "亭湖区", "盐城市", "虚构坊", "虚构子",
        {"buyer_address": "盐城市盐都区虚构路31号", "sign_iso": "2024-06-11", "sign_cn": "2024年6月11日",
         "accept_iso": "2024-12-10", "accept_cn": "2024年12月10日", "inspect_cn": "2024年12月3日", "last_pay": "2025-01-06"},
        {"total": "250,000.00", "paid": "225,000.00", "unpaid": "25,000.00"},
        _BREACH_PENALTY,
        f"协商不成的，按以下方式\u3000\u3000\u3000\u3000解决：{_LIT_ARB}",
    )


def case_appendix_branch_arbitration() -> None:
    """争议条款按合同附录约定、附录写的是仲裁委员会的分会（待确认单（十一）第 3 题）：第十五条「因本合同发生的争议，
    按本合同附录约定的争议解决方式处理」，合同末页附录「仲裁机构：虚构国际经济贸易仲裁委员会苏州分会」→ 仲裁申请书、
    致送分会全称。分会不认作仲裁机构时会按未约定地点写成民事起诉状，门槛失败。"""
    _sales_case(
        "虚构附录分会案AF", "32", "苏州虚构置业有限公司", "姑苏区", "苏州市", "虚构苑", "虚构丑",
        {"buyer_address": "苏州市吴中区虚构路32号", "sign_iso": "2024-05-14", "sign_cn": "2024年5月14日",
         "accept_iso": "2024-11-19", "accept_cn": "2024年11月19日", "inspect_cn": "2024年11月12日", "last_pay": "2024-12-16"},
        {"total": "240,000.00", "paid": "216,000.00", "unpaid": "24,000.00"},
        _BREACH_PENALTY,
        "因本合同发生的争议，按本合同附录约定的争议解决方式处理。",
        extra_pages=["""附录 争议解决

因本合同发生的争议，双方协商不成的，提交下列仲裁机构仲裁：
仲裁机构：虚构国际经济贸易仲裁委员会苏州分会"""],
    )


def case_appendix_not_uploaded() -> None:
    """争议条款写「争议的解决方式详见附件二」、附件二没有上传（附录没读到）：看不出约定诉讼还是仲裁，文书类型暂按
    民事起诉状并标待核实（不写「争议条款约定诉讼」），管辖法院、致送留给律师（宁缺勿造）。照原规则按「未约定地点」
    写成「争议条款约定诉讼」、不标待核实时，文书类型成静默错误，门槛失败。"""
    _sales_case(
        "虚构附录未读案AG", "33", "无锡虚构置业有限公司", "梁溪区", "无锡市", "虚构里", "虚构寅",
        {"buyer_address": "无锡市新吴区虚构路33号", "sign_iso": "2024-06-18", "sign_cn": "2024年6月18日",
         "accept_iso": "2024-12-17", "accept_cn": "2024年12月17日", "inspect_cn": "2024年12月10日", "last_pay": "2025-01-13"},
        {"total": "230,000.00", "paid": "207,000.00", "unpaid": "23,000.00"},
        _BREACH_PENALTY,
        "因本合同发生的争议，双方协商解决；协商不成的，本合同争议的解决方式详见附件二。",
    )


def case_dispute_as_main_contract() -> None:
    """争议条款只写「相类于主合同」（虚构目录案P 第 19 条的写法）、主合同和附录都没有上传（#311）：没写诉讼还是仲裁，文书类型
    暂按民事起诉状并标待核实，管辖法院、致送留给律师。写成「争议条款约定诉讼」、按第二十四条推被告住所地法院时，门槛失败。"""
    _sales_case(
        "虚构转引主合同案BK", "62", "泰州虚构置业有限公司", "海陵区", "泰州市", "虚构洲", "虚构子",
        {"buyer_address": "泰州市高港区虚构路62号", "sign_iso": "2024-06-18", "sign_cn": "2024年6月18日",
         "accept_iso": "2024-12-17", "accept_cn": "2024年12月17日", "inspect_cn": "2024年12月10日", "last_pay": "2025-01-13"},
        {"total": "230,000.00", "paid": "207,000.00", "unpaid": "23,000.00"},
        _BREACH_PENALTY,
        "无论是工程施工期间或竣工之后，双方之间产生的任何争端，均应采用相类于主合同解决争议方式处理。",
    )


def case_credit_code_last_digits() -> None:
    """信用代码末两位读错、读错的那个校验位也正确（#474）：验收报告写「919901061062455382」，**LLM 缓存是手工构造的**，
    抽成「919901061062455395」→ 格式校验通过，只有回原文核对能发现，应标「原文未找到，待核实」。两个数转成浮点数
    相等，当成金额比时算命中、显示正常（静默错误），门槛失败。代码是编的（登记机关区划 990106 不存在）。
    合同编号：审批表写「0020240063」、合同写「20240063」，缓存抽成「20240063」、出处写审批表 → 出处改成合同，
    「不是『字母 + 数字』格式，待核实」照样留着。当成金额比时在审批表命中（来源错误），换出处时丢了标记则是静默错误。"""
    _sales_case(
        "虚构代码末位案BL", "63", "南京虚构青桐实业有限公司", "雨花台区", "南京市", "虚构塘", "虚构丑",
        {"buyer_address": "南京市秦淮区虚构路63号", "sign_iso": "2024-03-01", "sign_cn": "2024年3月1日",
         "accept_iso": "2024-09-10", "accept_cn": "2024年9月10日", "inspect_cn": "2024年9月3日", "last_pay": "2024-09-25"},
        {"total": "260,000.00", "paid": "234,000.00", "unpaid": "26,000.00"},
        _BREACH_PENALTY,
        "因本合同引起的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。",
        report_remark="使用单位统一社会信用代码\n919901061062455382",
        approval_no="0020240063", contract_no="20240063",
    )


def case_strategic_no_clause_numbers() -> None:
    """争议条款转引战略合同，两边都没有条款号（#189，#201 评审第 5 项）：文字版主合同各段不编号，转引句「本合同争议的
    解决按“战略合同”执行」；文字版战略合同的争议条款也只有小标题「关于本战略合同争议的解决：」、不编号，约定仲裁 →
    仲裁申请书、致虚构的常州虚构仲裁委员会。争议条款位置只剩「战略合同」字样、没有条款号（如「战略合同争议的解决」），
    这几个字就在战略合同小标题里，回原文能命中、不会标「原文未找到」：须另标待核实。只认恰好「战略合同」或去掉这条
    把关时位置显示正常（静默错误），门槛失败。"""
    case = "虚构战略无条款号案AH"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "常州虚构置业有限公司", "常州市新北区虚构路34号虚构府"
    _approval(case, f"AH9000034{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000134", "title": f"AH9000034{buyer}虚构府项目",
        "contract_no": "AH9000034", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构卯", "contact_phone": "13800000034",
        "buyer_address": "常州市天宁区虚构路34号", "site": site,
        "contract_type": "买卖合同", "amount_label": "买卖", "sign_date": "2024-03-12", "qty": "2", "qty_actual": "2",
        "total": "260,000.00", "paid": "234,000.00", "unpaid": "26,000.00",
        "gov_accept": "2024-09-20", "last_pay_date": "2024-10-15", "reason": "电梯已验收，买方未付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "常州虚构府项目电梯买卖合同.pdf"), [
        f"""电梯买卖合同

合同编号：AH9000034
买方（甲方）：{buyer}
卖方（乙方）：日立电梯（中国）有限公司

经双方协商一致，就常州虚构府项目电梯供货事宜约定如下：
乙方向甲方供应电梯2台，工程地点：{site}。合同总价为人民币260,000元（大写：贰拾陆万元整）。
付款方式：电梯到货后15日内，甲方支付合同总价的90%；电梯经政府验收合格后15日内，甲方支付至合同总价的100%。
乙方逾期交货的，按迟交部分货款的万分之三按日向甲方支付违约金。
本合同争议的解决按“战略合同”执行。
本合同自双方盖章之日起生效。
（以下无正文）

买方（盖章）：{buyer}
卖方（盖章）：日立电梯（中国）有限公司
签订日期：2024年3月12日""",
    ])
    _text_pdf(os.path.join(ROOT, case, "materials", "常州虚构集团电梯采购战略合同.pdf"), [
        """电梯采购战略合同

甲方：常州虚构集团有限公司（含其下属项目公司）
乙方：日立电梯（中国）有限公司

合作范围：甲方及其下属项目公司在合作期内采购电梯，按本合同约定的条件与乙方签订具体合同。
关于本战略合同争议的解决：因本合同及各项目具体合同引起的争议，提交常州虚构仲裁委员会仲裁。仲裁裁决是终局的。
其他：本合同有效期三年，自双方盖章之日起生效。""",
    ])
    for i, code in enumerate(["31103204202400000341", "31103204202400000342"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-934{i}", "user": buyer,
            "installer": "虚构电梯工程有限公司", "device_code": code,
            "inspect_date": "2024年9月13日", "approve_date": "2024年9月20日",
            "site": site, "model": "HGP",
        })


def case_scan_layer_misread() -> None:
    """扫描仪 OCR 过的合同（#202）：合同是扫描图，叠着扫描仪识别出的隐形文字层，文字层里认错两处——付款条款号
    「4.3」认成「4.8」、签章页日期「2024年6月16日」认成「2024年6月18日」（图片上都是对的）。系统认出扫描文字层、
    按扫描件重新识别 → 欠款对应的付款节点引用「第4.3条」、签约日期 2024年6月16日（待核实）。认不出时按文字版用
    这层文字：引用写成「第4.8条」、签约日期错成 18 日且审核页显示正常，门槛失败。"""
    case = "虚构扫描文字层案AI"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "淮安虚构置业有限公司", "淮安市清江浦区虚构路35号虚构苑"
    _approval(case, f"AH9000035{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000135", "title": f"AH9000035{buyer}虚构苑项目",
        "contract_no": "AH9000035", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构辰", "contact_phone": "13800000035",
        "buyer_address": "淮安市清江浦区虚构路35号", "site": site,
        "contract_type": "买卖合同", "amount_label": "买卖", "sign_date": "2024-06-16", "qty": "2", "qty_actual": "2",
        "total": "180,000.00", "paid": "108,000.00", "unpaid": "72,000.00",
        "gov_accept": "2025-01-15", "last_pay_date": "2024-09-30", "reason": "电梯已验收，买方未付验收款。",
    })
    pages = [
        f"""电梯买卖合同

合同编号：AH9000035
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 标的
乙方向甲方供应电梯2台，交货地点：{site}。合同总价为人民币180,000元。""",
        """第四条 付款方式
4.1 合同签订后十五日内，甲方支付合同总价的30%；
4.2 电梯运达现场后十五日内，甲方支付合同总价的30%；
4.3 电梯经政府验收合格后十五日内，甲方支付至合同总价的100%。""",
        """第五条 违约责任
甲方逾期付款的，应按应付未付款的每日万分之三向乙方支付违约金。

第六条 争议解决
因本合同发生的争议，双方协商不成的，向交货地点所在地人民法院提起诉讼。""",
        f"""（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年6月16日""",
    ]
    # 扫描仪认错的两处：条款号 3 → 8、日期 16 → 18
    layer = [pages[0], pages[1].replace("4.3 电梯经政府验收", "4.8 电梯经政府验收"), pages[2],
             pages[3].replace("2024年6月16日", "2024年6月18日")]
    _scan_layer_pdf(os.path.join(ROOT, case, "materials", "淮安虚构苑项目电梯买卖合同.pdf"), pages, layer)
    for i, code in enumerate(["31103208202500000351", "31103208202500000352"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2025-935{i}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2025年1月8日", "approve_date": "2025年1月15日",
            "site": site, "model": "HGP",
        })


def case_filename_scan_words() -> None:
    """文件名含「扫描件」「(OCR)」的文字版材料（#205）：合同《宿迁虚构园项目电梯安装合同扫描件.pdf》、两份验收报告
    《电梯监督检验报告N(OCR).pdf》都是有文字层的文字版 PDF，审批表也是文字版。系统判断 OCR / 扫描来源时去掉出处里的
    《文件名》，这些文件上读出的签约日期、被告名称、付款条款引用、验收台数与日期等在审核页显示「正常」。改回按整段出处
    查「OCR」「扫描」时这些字段都被标成待核实（多余提醒），门槛失败。"""
    case = "虚构文件名扫描字样案AJ"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "宿迁虚构置业有限公司", "宿迁市宿城区虚构路36号虚构园"
    _approval(case, f"AH9000036{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000136", "title": f"AH9000036{buyer}虚构园项目",
        "contract_no": "AH9000036", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构巳", "contact_phone": "13800000036",
        "buyer_address": "宿迁市宿城区虚构路36号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-07-10", "qty": "2", "qty_actual": "2",
        "total": "90,000.00", "paid": "45,000.00", "unpaid": "45,000.00",
        "gov_accept": "2025-02-20", "last_pay_date": "2024-09-30", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "宿迁虚构园项目电梯安装合同扫描件.pdf"), [
        f"""电梯安装合同

合同编号：AH9000036
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：{site}。乙方负责安装电梯2台。

第二条 合同价款
本合同安装总价为人民币90,000元（大写：玖万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方逾期付款的，应按应付未付款的每日万分之三向乙方支付违约金。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年7月12日""",
    ])
    for i, code in enumerate(["31103213202500000361", "31103213202500000362"], start=1):
        _report(case, f"电梯监督检验报告{i}(OCR).pdf", {
            "report_no": f"XG-DTJ-2025-936{i}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2025年2月13日", "approve_date": "2025年2月20日",
            "site": site, "model": "HGP",
        })


def case_uncoded_acceptance_report() -> None:
    """有报告没认出设备代码（#209）：三份文字版验收报告各一台，第三份的设备代码印成分组的「3110 3207 …」、
    按设备代码认不出，报告编号认得出；合同只写「安装本项目电梯」不写台数，qty_check 不暂停。验收台数仍按设备代码
    数成 2 台（台数不变），出处点名第三份「台数可能不全，待核实」，审核页标待核实、起诉状台数「⚠️ 待核实」。
    标准答案按三份报告写 3 台，基线里台数「错误」但不是静默错误；去掉这条提示即成静默错误，门槛失败。"""
    case = "虚构设备代码未识别案AK"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "连云港虚构置业有限公司", "连云港市海州区虚构路37号虚构澜庭"
    _approval(case, f"AH9000037{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000137", "title": f"AH9000037{buyer}虚构澜庭项目",
        "contract_no": "AH9000037", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构亢", "contact_phone": "13800000037",
        "buyer_address": "连云港市海州区虚构路37号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-04-12", "qty": "3", "qty_actual": "3",
        "total": "90,000.00", "paid": "45,000.00", "unpaid": "45,000.00",
        "gov_accept": "2024-11-20", "last_pay_date": "2024-07-01", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "连云港虚构澜庭项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000037
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：{site}。乙方负责本项目电梯的安装。

第二条 合同价款
本合同安装总价为人民币90,000元（大写：玖万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方未按约定付款的，应向乙方支付合同总价5%的违约金。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年4月15日""",
    ])
    # 第三份的设备代码分组印刷、中间有空格：按设备代码认不出，报告编号照常认得出
    codes = ["31103207202400000371", "31103207202400000372", "3110 3207 2024 0000 0373"]
    for i, code in enumerate(codes, start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-937{i}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年11月12日", "approve_date": f"2024年11月{18 + i}日",
            "site": site, "model": "HGP",
        })


def case_lawyer_confirmed_qty_no_report() -> None:
    """没有验收报告、审批表与合同台数不一致（#213）：审批表签约台数 6 台，合同写安装 5 台，没有上传验收报告 →
    台数断点请律师选，律师按合同选 5 台。律师确认即不算冲突（维护者决定；律师未明确，待确认单（十一）第 15 题）：validate 不再因台数冲突再停一次，
    审核页台数显示正常、起诉状不标高亮冲突；改回「律师选定后照样判冲突」时台数显示冲突（多余提醒），门槛失败。"""
    case = "虚构律师定台数案AL"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "淮安虚构置业有限公司", "淮安市清江浦区虚构路38号虚构雅苑"
    _approval(case, f"AH9000038{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000138", "title": f"AH9000038{buyer}虚构雅苑项目",
        "contract_no": "AH9000038", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构艾", "contact_phone": "13800000038",
        "buyer_address": "淮安市清江浦区虚构路38号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-05-06", "qty": "6", "qty_actual": "6",
        "total": "150,000.00", "paid": "75,000.00", "unpaid": "75,000.00",
        "gov_accept": "2024-12-02", "last_pay_date": "2024-08-01", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "淮安虚构雅苑项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000038
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：{site}。乙方负责安装电梯5台。

第二条 合同价款
本合同安装总价为人民币150,000元（大写：壹拾伍万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方未按约定付款的，每逾期一日，按应付未付款项的万分之五向乙方支付逾期付款利息。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年5月8日""",
    ])



def case_contract_address_not_registry() -> None:
    """被告住址只用工商登记信息（确认单第 5 题）：合同首部与盖章页写了甲方「注册地址」和法定代表人，材料里没有
    企查查等工商查询结果，审批表买方单位地址空着。合同上的地址不写进起诉状、不推断法院，挪到参考地址给律师看
    （确认单（九）第 2 题选 C）；争议条款约定甲方住所地法院 → 法院与致送留空。照旧只清审批表来源时，
    合同地址会写成被告住址并推出泰州市姜堰区人民法院，门槛失败。"""
    case = "虚构合同地址案AM"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "泰州虚构建设有限公司", "泰州市海陵区虚构路39号虚构花园"
    seat = "泰州市姜堰区虚构大道39号"
    _approval(case, f"AH9000039{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000139", "title": f"AH9000039{buyer}虚构花园项目",
        "contract_no": "AH9000039", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构杰", "contact_phone": "13800000039",
        "buyer_address": "", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-06-12", "qty": "2", "qty_actual": "2",
        "total": "90,000.00", "paid": "45,000.00", "unpaid": "45,000.00",
        "gov_accept": "2024-12-09", "last_pay_date": "2024-08-01", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "泰州虚构花园项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000039
甲方：{buyer}
注册地址：{seat}
法定代表人：虚构甲
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：{site}。乙方负责安装电梯2台。

第二条 合同价款
本合同安装总价为人民币90,000元（大写：玖万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方未按约定付款的，每逾期一日，按应付未付款项的万分之五向乙方支付逾期付款利息。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向甲方住所地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
法定代表人：虚构甲
地址：{seat}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年6月12日""",
    ])
    for i, code in enumerate(["31103101202400000391", "31103101202400000392"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-39{i:02d}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年12月2日", "approve_date": "2024年12月9日",
            "site": site, "model": "HGP",
        })

def case_uncountable_text_reports() -> None:
    """文字版报告数不出台数：两份文字版验收报告各一台，设备代码都印成分组的「3110 3210 …」、按设备代码认不出，
    编号栏写「检验报告号」、按报告编号也认不出 → 代码数不出台数；报告备注写「本项目验收合格电梯共2台」，
    抽取模型据此给出 2 台（没有这句时模型把台数留给系统计数、填 null），保留这 2 台，出处注明
    「有报告数不出台数，可能不全，待核实」，审核页标待核实、起诉状台数「⚠️ 待核实」。合同、审批表都写 2 台，
    三处一致、台数断点不暂停（开发口径，是否改为清空并暂停待定）。去掉这条提示即成静默错误，门槛失败。"""
    case = "虚构报告台数未数出案AN"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "扬州虚构置业有限公司", "扬州市邗江区虚构路40号虚构锦苑"
    _approval(case, f"AH9000040{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000140", "title": f"AH9000040{buyer}虚构锦苑项目",
        "contract_no": "AH9000040", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构钱", "contact_phone": "13800000040",
        "buyer_address": "扬州市邗江区虚构路40号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-05-20", "qty": "2", "qty_actual": "2",
        "total": "80,000.00", "paid": "40,000.00", "unpaid": "40,000.00",
        "gov_accept": "2024-11-25", "last_pay_date": "2024-07-01", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "扬州虚构锦苑项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000040
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：{site}。乙方负责安装电梯2台。

第二条 合同价款
本合同安装总价为人民币80,000元（大写：捌万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方未按约定付款的，应向乙方支付合同总价5%的违约金。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年5月22日""",
    ])
    # 设备代码分组印刷、编号栏不叫「报告编号」：按设备代码、报告编号都数不出
    for i in (1, 2):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-940{i}", "report_label": "检验报告号", "remark": f"备注\n本项目验收合格电梯共2台，本报告为其中第{i}台", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": f"3110 3210 2024 0000 040{i}",
            "inspect_date": "2024年11月18日", "approve_date": f"2024年11月{21 + i}日",
            "site": site, "model": "HGP",
        })


def case_digits_not_anchored() -> None:
    """回原文核对不把地址、台数里的数字按金额等价算命中（#231）：文字版合同第一条只写工程地点「虚构路18号」、
    不写台数，审批表签约台数、实际履行台数空着，日期、条款号里有「2」「8」。**LLM 缓存是人为改过的**——工程地点
    改成「虚构路8号」（模拟抽错门牌号），合同台数改成出处写合同第一条的 2 台（模拟按报告份数补了合同台数）→
    两项回原文都找不到（台数要挨着「台 / 部 / 数量」），标「原文未找到，待核实」。改回按金额等价核对时，
    「8」「2」在日期、条款号里就算命中，两项显示正常（静默错误），门槛失败。地名、名称都是虚构的。"""
    case = "虚构门牌台数核对案AO"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "青禾虚构置业有限公司", "虚构省松溪市青禾区虚构路18号虚构苑"
    _approval(case, f"AH9000041{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000141", "title": f"AH9000041{buyer}虚构苑项目",
        "contract_no": "AH9000041", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构孙", "contact_phone": "13800000041",
        "buyer_address": "", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-08-06", "qty": "", "qty_actual": "",
        "total": "70,000.00", "paid": "35,000.00", "unpaid": "35,000.00",
        "gov_accept": "2025-01-08", "last_pay_date": "2024-09-02", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "虚构苑项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000041
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：{site}。乙方按甲方提供的设备清单负责电梯安装。

第二条 合同价款
本合同安装总价为人民币70,000元（大写：柒万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方未按约定付款的，每逾期一日，按应付未付款项的万分之五向乙方支付逾期付款利息。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向甲方住所地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年8月6日""",
    ])
    for i, code in enumerate(["31103101202400000411", "31103101202400000412"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-41{i:02d}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2025年1月2日", "approve_date": "2025年1月8日",
            "site": site, "model": "HGP",
        })


def case_registry_prefix_and_other_company() -> None:
    """被告住址 / 法定代表人的工商材料判定（#232）：《被告企查查信息.pdf》写着被告名称与住所「虚构大道66号3幢501室」，
    没有法定代表人；律师还上传了总包单位的企查查《虚构总包企查查信息.pdf》（另一家公司，有法定代表人与住所）。
    合同首部只写「虚构大道66号」。**LLM 缓存是人为改过的**——被告住址改成合同上的「虚构大道66号」、出处写被告企查查，
    法定代表人改成总包企查查上的「虚构丁」（模拟模型把前半截地址、他人工商材料当成被告登记信息）→ 住址保留但标待核实、
    出处注明工商登记材料里地址后面还有内容；法定代表人所在那页没有被告名称，清空、起诉状留【待补充】。
    照旧按字面命中判时住址显示正常、法定代表人写成总包的法代（两处静默错误），门槛失败。地名、名称都是虚构的。"""
    case = "虚构工商材料案AP"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "松溪虚构商业管理有限公司", "虚构省松溪市青禾区虚构街8号虚构广场"
    seat = "虚构省松溪市青禾区虚构大道66号"
    _approval(case, f"AH9000042{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000142", "title": f"AH9000042{buyer}虚构广场项目",
        "contract_no": "AH9000042", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构周", "contact_phone": "13800000042",
        "buyer_address": "", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-07-15", "qty": "2", "qty_actual": "2",
        "total": "60,000.00", "paid": "30,000.00", "unpaid": "30,000.00",
        "gov_accept": "2024-12-20", "last_pay_date": "2024-08-15", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "虚构广场项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000042
甲方：{buyer}
住所：{seat}
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：{site}。乙方负责安装电梯2台。

第二条 合同价款
本合同安装总价为人民币60,000元（大写：陆万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方未按约定付款的，每逾期一日，按应付未付款项的万分之五向乙方支付逾期付款利息。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年7月15日""",
    ])
    _text_pdf(os.path.join(ROOT, case, "materials", "被告企查查信息.pdf"), [
        f"""企查查 企业信息
{buyer}
登记状态
存续
统一社会信用代码
91990000MA0000042J
住所
{seat}3幢501室
经营范围
商业管理；物业管理""",
    ])
    _text_pdf(os.path.join(ROOT, case, "materials", "虚构总包企查查信息.pdf"), [
        """企查查 企业信息
虚构总包工程有限公司
登记状态
存续
法定代表人
虚构丁
统一社会信用代码
91990000MA0000043M
住所
虚构省松溪市青禾区虚构街9号
经营范围
建筑工程施工总承包""",
    ])
    for i, code in enumerate(["31103101202400000421", "31103101202400000422"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-42{i:02d}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年12月13日", "approve_date": "2024年12月20日",
            "site": site, "model": "HGP",
        })


def case_amount_inside_account() -> None:
    """数字值不在更长的数字串里按字面命中（#278）：文字版合同首部先写乙方开户账号「6222021900001234」，
    第二条写安装总价「人民币90000元」，签订日期写「2024-8-15」。合同总价 90000 回原文应命中第二条那一处
    （账号里的「90000」不算），审核页显示正常。**LLM 缓存是人为改过的**——签约日期改成「2024-8-1」（模拟抽漏一位），
    「2024-8-1」是「2024-8-15」的前半截、后面紧连数字 → 原文未找到，标待核实。改回不看数字边界时按字面就算命中，
    签约日期显示正常（静默错误），门槛失败。账号、名称都是虚构的。"""
    case = "虚构账号金额案AQ"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "桐林虚构置业有限公司", "虚构省松溪市桐林区虚构路28号虚构湾"
    _approval(case, f"AH9000044{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000144", "title": f"AH9000044{buyer}虚构湾项目",
        "contract_no": "AH9000044", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构吴", "contact_phone": "13800000044",
        "buyer_address": "", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-08-15", "qty": "2", "qty_actual": "2",
        "total": "90,000.00", "paid": "45,000.00", "unpaid": "45,000.00",
        "gov_accept": "2025-01-10", "last_pay_date": "2024-09-05", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "虚构湾项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000044
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司
乙方开户行：虚构银行松溪支行
乙方开户账号：6222021900001234

第一条 工程概况
工程地点：{site}。乙方负责安装电梯2台。

第二条 合同价款
本合同安装总价为人民币90000元（大写：玖万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方未按约定付款的，每逾期一日，按应付未付款项的万分之五向乙方支付逾期付款利息。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024-8-15""",
    ])
    for i, code in enumerate(["31103101202400000441", "31103101202400000442"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-44{i:02d}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2025年1月3日", "approve_date": "2025年1月10日",
            "site": site, "model": "HGP",
        })


def case_amount_with_decimals() -> None:
    """数字值不按字面命中在带小数的金额里（#289）：文字版合同第二条写安装总价「人民币90000.50元」，审批表同为
    90,000.50。**LLM 缓存是人为改过的**——合同总价改成「90000」（模拟模型丢了小数部分），出处写合同第二条 → 「90000」后面
    紧跟「.50」，整数部分不算命中；金额等价也对不上（90000 ≠ 90000.50）→ 原文未找到，标待核实。改回不看小数部分时按字面就算命中，
    合同总价显示正常（静默错误），门槛失败。账号、名称都是虚构的。"""
    case = "虚构小数金额案AS"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "榆林虚构置业有限公司", "虚构省松溪市榆林区虚构路29号虚构苑"
    _approval(case, f"AH9000045{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000145", "title": f"AH9000045{buyer}虚构苑项目",
        "contract_no": "AH9000045", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构韩", "contact_phone": "13800000045",
        "buyer_address": "", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-08-15", "qty": "2", "qty_actual": "2",
        "total": "90,000.50", "paid": "40,000.00", "unpaid": "50,000.50",
        "gov_accept": "2025-01-10", "last_pay_date": "2024-09-05", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "虚构苑项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000045
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司
乙方开户行：虚构银行松溪支行
乙方开户账号：6222021900001256

第一条 工程概况
工程地点：{site}。乙方负责安装电梯2台。

第二条 合同价款
本合同安装总价为人民币90000.50元（大写：玖万元伍角整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方未按约定付款的，每逾期一日，按应付未付款项的万分之五向乙方支付逾期付款利息。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024-8-15""",
    ])
    for i, code in enumerate(["31103101202400000451", "31103101202400000452"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-45{i:02d}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2025年1月3日", "approve_date": "2025年1月10日",
            "site": site, "model": "HGP",
        })


def case_weekly_penalty_rate() -> None:
    """违约金按周计（确认单（七）第 2 题选 C）+ 审批表未付款只记到期部分（#283）：文字版安装合同第 9.2 条「每延误一（1）周
    （不足一周的按一周计），违约金为延误部分合同金额的万分之二。此违约金最高不得超过延误部分合同金额的万分之二」→ 与按日计的
    一样按合同费率写、上限照写在括号末尾，标待核实；违约条款引用不重复条号「9.2」。审批表总价 100000、已付 50000、未付 45000，
    付款条款验收后付至 95%、剩 5% 质保金未到期 → 差额 5000 正好是未到期部分，金额勾稽通过、不进冲突断点。"""
    case = "虚构按周违约金案AR"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "扬州虚构置业有限公司", "扬州市邗江区虚构路43号虚构庭"
    _approval(case, f"AH9000043{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000143", "title": f"AH9000043{buyer}虚构庭项目",
        "contract_no": "AH9000043", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构未", "contact_phone": "13800000043",
        "buyer_address": "扬州市广陵区虚构路43号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-06-12", "qty": "2", "qty_actual": "2",
        "total": "100,000.00", "paid": "50,000.00", "unpaid": "45,000.00",
        "gov_accept": "2024-12-18", "last_pay_date": "2024-08-01",
        "reason": "电梯已验收，已开票95,000.00元，买方未支付验收款；剩余5%质保金未到期。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "扬州虚构庭项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000043
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

一、总则
工程地点：{site}。乙方负责安装电梯2台。

二、合同价格
2.1 本合同安装总价为人民币100,000元（大写：壹拾万元整）。

三、付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%；
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的95%；
3.3 剩余合同价款的5%作为质保金，质保期满后15日内无息付清。

四、质量保证
4.1 质保期为电梯验收合格之日起24个月。

九、违约责任
9.1 乙方未按约定期限竣工的，应承担甲方因此造成的直接损失。
9.2 除不可抗力原因外，甲方未能按本合同规定支付款项，甲方应向乙方支付逾期违约金，其支付方法是：每延误一（1）周（不足一周的按一周计），违约金为延误部分合同金额的万分之二。此违约金最高不得超过延误部分合同金额的万分之二。

十、争议解决
10.1 因本合同发生的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。

十一、其他
11.1 本合同一式肆份，甲乙双方各执贰份。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年6月12日""",
    ])
    for i, code in enumerate(["31103210202400000431", "31103210202400000432"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-43{i:02d}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年12月11日", "approve_date": "2024年12月18日",
            "site": site, "model": "HGP",
        })


def case_biweekly_penalty_rate() -> None:
    """违约金「每逾期两周」计（#293）：文字版安装合同第 9.2 条「甲方未按约定付款的，每逾期两周，按应付未付款项的1%向乙方
    支付违约金」→ 周期与费率隔着逗号、周期写「两周」，仍按期计付：不当一次性违约金算出 45000 × 1% = 450 元（`penalty_amount`
    应留空），按合同费率写、标待核实（确认单（七）第 2 题选 C 的按周计同理）。"""
    case = "虚构两周违约金案AT"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "泰州虚构置业有限公司", "泰州市海陵区虚构路47号虚构湾"
    _approval(case, f"AH9000047{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000147", "title": f"AH9000047{buyer}虚构湾项目",
        "contract_no": "AH9000047", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构柏", "contact_phone": "13800000047",
        "buyer_address": "泰州市海陵区虚构路47号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-07-08", "qty": "2", "qty_actual": "2",
        "total": "100,000.00", "paid": "55,000.00", "unpaid": "45,000.00",
        "gov_accept": "2024-12-20", "last_pay_date": "2024-08-05", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "泰州虚构湾项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000047
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

一、总则
工程地点：{site}。乙方负责安装电梯2台。

二、合同价格
2.1 本合同安装总价为人民币100,000元（大写：壹拾万元整）。

三、付款方式
3.1 电梯进场后10日内，甲方支付合同价款的55%；
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

九、违约责任
9.1 乙方未按约定期限竣工的，应承担甲方因此造成的直接损失。
9.2 甲方未按约定付款的，每逾期两周，按应付未付款项的1%向乙方支付违约金。

十、争议解决
10.1 因本合同发生的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年7月8日""",
    ])
    for i, code in enumerate(["31103210202400000471", "31103210202400000472"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-47{i:02d}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年12月13日", "approve_date": "2024年12月20日",
            "site": site, "model": "HGP",
        })


def case_daily_accrual_penalty_rate() -> None:
    """违约金「逐日计付」、不写「每」（#317）：文字版安装合同第 9.2 条「甲方未按约定付款的，按应付未付款项的0.05%逐日计付
    违约金」→ 「逐日」是计算周期，按期计付：按合同费率写、标待核实，不派生一次性金额。改动前认不出周期，当成一次性违约金
    算出 45000 × 0.05% = 22.5 元（静默错误）。"""
    case = "虚构逐日违约金案AU"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "淮安虚构置业有限公司", "淮安市清江浦区虚构路48号虚构苑"
    _approval(case, f"AH9000048{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000148", "title": f"AH9000048{buyer}虚构苑项目",
        "contract_no": "AH9000048", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构桐", "contact_phone": "13800000048",
        "buyer_address": "淮安市清江浦区虚构路48号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-07-15", "qty": "2", "qty_actual": "2",
        "total": "100,000.00", "paid": "55,000.00", "unpaid": "45,000.00",
        "gov_accept": "2024-12-23", "last_pay_date": "2024-08-08", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "淮安虚构苑项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000048
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

一、总则
工程地点：{site}。乙方负责安装电梯2台。

二、合同价格
2.1 本合同安装总价为人民币100,000元（大写：壹拾万元整）。

三、付款方式
3.1 电梯进场后10日内，甲方支付合同价款的55%；
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

九、违约责任
9.1 乙方未按约定期限竣工的，应承担甲方因此造成的直接损失。
9.2 甲方未按约定付款的，按应付未付款项的0.05%逐日计付违约金。

十、争议解决
10.1 因本合同发生的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年7月15日""",
    ])
    for i, code in enumerate(["31103210202400000481", "31103210202400000482"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-48{i:02d}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年12月16日", "approve_date": "2024年12月23日",
            "site": site, "model": "HGP",
        })


def case_scanned_no_dispute_clause() -> None:
    """扫描合同没有争议解决条款（PR #340 评审）：同虚构未约定管辖案R，只是合同是扫描件。按需 OCR 读完全部 3 页（每页都识别出
    正文）仍没有争议条款 → 争议条款出处写「合同已全文读完，未见争议解决条款」，按未约定、依民诉法第二十四条向被告住所地法院
    起诉；被告工商登记住址未填，法院与致送留空（确认单（九）第 2 题）。有一页没读到（只识别出页码、页数上限）时不能认定未约定，
    管辖句留给律师，门槛失败。"""
    case = "虚构扫描未约定管辖案AV"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "镇江虚构建设有限公司", "无锡市梁溪区虚构路49号虚构广场"
    _approval(case, f"AH9000049{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000152", "title": f"AH9000049{buyer}虚构广场项目",
        "contract_no": "AH9000049", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构梧", "contact_phone": "13800000049",
        "buyer_address": "镇江市京口区虚构路49号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-05-20", "qty": "2", "qty_actual": "2",
        "total": "80,000.00", "paid": "40,000.00", "unpaid": "40,000.00",
        "gov_accept": "2024-11-22", "last_pay_date": "2024-06-05", "reason": "电梯已验收，买方未支付验收款。",
    })
    _scanned_pdf(os.path.join(ROOT, case, "materials", "无锡虚构广场项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000049
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

一、总则
工程地点：{site}。乙方负责安装电梯2台。

二、合同价格
2.1 本合同安装总价为人民币80,000元（大写：捌万元整）。""",
        """三、付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%；
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

四、双方责任
4.1 乙方未按约定期限竣工的，应承担甲方因此造成的直接损失。
4.2 甲方应按时提供符合安装条件的井道与施工用电。""",
        f"""五、其他
5.1 本合同未尽事宜，双方另行协商。
5.2 本合同一式肆份，甲乙双方各执贰份。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年5月20日""",
    ])
    for i, code in enumerate(["31103202202400000491", "31103202202400000492"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-49{i:02d}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": code,
            "inspect_date": "2024年11月15日", "approve_date": "2024年11月22日",
            "site": site, "model": "HGP",
        })


def case_signature_watermark() -> None:
    """文字版合同每页文字层开头是电子签章平台水印行（#343）：17 行「万象签」各重复 6 次，去空白后 306 字排在标题
    「电梯采购合同」前，合同文件名是「XX9000050-A_20240301093000.pdf」这类编号加时间戳、没有类型关键词 →
    认类型时先去掉标题前的水印行（`material_type.without_watermark_lines`），按标题认出「合同」，合同条款照常抽取。改动前标题区和正文开头
    300 字全是水印，认成「未知」，合同不进抽取（严格回放缓存未命中，门槛失败）。"""
    _sales_case(
        "虚构签章水印案AW", "50", "南京虚构实业有限公司", "建邺区", "南京市", "虚构汇", "虚构卯",
        {"buyer_address": "南京市秦淮区虚构路50号", "sign_iso": "2024-03-01", "sign_cn": "2024年3月1日",
         "accept_iso": "2024-09-10", "accept_cn": "2024年9月10日", "inspect_cn": "2024年9月3日", "last_pay": "2024-09-25"},
        {"total": "260,000.00", "paid": "234,000.00", "unpaid": "26,000.00"},
        _BREACH_PENALTY,
        "因本合同引起的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。",
        contract_name="XX9000050-A_20240301093000.pdf",
        watermark=["   ".join(["万象签"] * 6)] * 17,
    )


def case_clause_quoted_in_approval() -> None:
    """审批表的申请原因引述了合同的最后一期付款（#366）：扫描合同的付款条款仍要从合同里取全，起诉状引用合同原文。"""
    case = "虚构审批表引述案AX"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, "AH9000051南京虚构云杉置业有限公司诉讼审批表.pdf", {
        "serial": "SS2099-000151", "title": "AH9000051南京虚构云杉置业有限公司虚构云杉项目",
        "contract_no": "AH9000051", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": "南京虚构云杉置业有限公司", "contact": "虚构丁", "contact_phone": "13800000051",
        "buyer_address": "南京市秦淮区虚构路51号", "site": "南京市江宁区虚构云杉路8号",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-04-08", "qty": "1", "qty_actual": "1",
        "total": "200,000.00", "paid": "160,000.00", "unpaid": "40,000.00",
        "gov_accept": "2024-10-21", "last_pay_date": "2024-09-02",
        "reason": "与甲方联系人沟通情况说明：根据合同条款3.4：“电梯安装调试完毕，并经特种设备检验机构检验合格后15个日历日内，"
                  "甲方支付合同总价的20%。”电梯已于2024年10月检验合格，付款条件已成就，甲方至今未支付该笔款项，多次催收未果。",
    })
    _scanned_pdf(os.path.join(ROOT, case, "materials", "虚构云杉项目电梯安装合同.pdf"), [
        """电梯安装合同

合同编号：AH9000051
项目名称：虚构云杉项目
甲方（发包方）：南京虚构云杉置业有限公司
乙方（安装方）：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
1.1 工程地点：南京市江宁区虚构云杉路8号。
1.2 乙方负责安装电梯共1台。

第二条 合同价款
2.1 本合同安装总价为人民币200,000元（大写：贰拾万元整），含税。""",
        """第三条 付款方式
3.1 本合同签订后15个日历日内，甲方支付合同总价的20%作为预付款。
3.2 电梯设备进场后15个日历日内，甲方支付合同总价的40%。
3.3 电梯安装完毕后15个日历日内，甲方支付合同总价的20%。
3.4 电梯安装调试完毕，并经特种设备检验机构检验合格后15个日历日内，甲方支付合同总价的20%。

第四条 违约责任
4.1 甲方逾期付款的，每逾期一日，按应付未付款的万分之三向乙方支付违约金。

第五条 争议解决
因本合同引起的争议，双方应协商解决；协商不成的，任何一方均可向工程所在地人民法院提起诉讼。""",
        """第六条 其他
6.1 本合同一式四份，甲乙双方各执两份，自双方盖章之日起生效。
（以下无正文）

甲方（盖章）：南京虚构云杉置业有限公司
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年4月8日""",
    ])
    _report(case, "电梯监督检验报告.pdf", {
        "report_no": "XG-DTJ-2024-9051", "user": "南京虚构云杉置业有限公司",
        "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": "31103201202400000051",
        "inspect_date": "2024年10月14日", "approve_date": "2024年10月21日",
        "site": "南京市江宁区虚构云杉路8号1栋", "model": "HGP",
    })


def case_site_in_function_zone() -> None:
    """工程所在地在开发区、园区等功能区（#364）：约定工程所在地法院，工程地点、安装地点都写「苏州市工业园区……」→
    功能区不是行政区，管辖法院、管辖句、致送留【待补充】交律师。改动前拼成「苏州市工业园区人民法院」，门槛失败。"""
    _sales_case(
        "虚构园区案AY", "52", "苏州虚构实业有限公司", "工业园区", "苏州市", "虚构庭", "虚构辰",
        {"buyer_address": "苏州市姑苏区虚构路52号", "sign_iso": "2024-03-01", "sign_cn": "2024年3月1日",
         "accept_iso": "2024-09-10", "accept_cn": "2024年9月10日", "inspect_cn": "2024年9月3日", "last_pay": "2024-09-25"},
        {"total": "260,000.00", "paid": "234,000.00", "unpaid": "26,000.00"},
        _BREACH_PENALTY,
        "因本合同引起的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。",
    )


def case_province_without_sheng() -> None:
    """工程所在地省名漏写「省」字（#371）：约定工程所在地法院，工程地点、安装地点都写「江苏南京市雨花台区……」→
    去掉省名推「南京市雨花台区」。改动前写成「江苏南京市雨花台区人民法院」，门槛失败。"""
    _sales_case(
        "虚构漏写省字案AZ", "53", "南京虚构云港实业有限公司", "雨花台区", "江苏南京市", "虚构坊", "虚构巳",
        {"buyer_address": "南京市秦淮区虚构路53号", "sign_iso": "2024-03-01", "sign_cn": "2024年3月1日",
         "accept_iso": "2024-09-10", "accept_cn": "2024年9月10日", "inspect_cn": "2024年9月3日", "last_pay": "2024-09-25"},
        {"total": "260,000.00", "paid": "234,000.00", "unpaid": "26,000.00"},
        _BREACH_PENALTY,
        "因本合同引起的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。",
        contract_name="南京虚构坊项目电梯采购合同.pdf",
    )


def case_wrapped_party_name() -> None:
    """合同甲方名称在文字版合同里断成两行、审批表里是多写了括号备注的完整名称，又上传了战略合同（#374）→ 被告名称照合同
    写、不带「（一期）」，出处是合同，审核页显示「正常」。回原文时合同那处只算宽松命中、输给审批表的完整命中，主合同
    没有违约条款、去战略合同里找过之后再把关，就把合同甲方清空，被告名称悄悄换成审批表的写法，门槛失败。"""
    case = "虚构断行甲方案BA"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "芜湖虚构江畔置业发展有限公司", "芜湖市镜湖区虚构路53号虚构湾"
    wrapped = "芜湖虚构江畔置业发展有\n限公司"
    _approval(case, f"AH9000053{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000153", "title": f"AH9000053{buyer}虚构湾项目",
        "contract_no": "AH9000053", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": f"{buyer}（一期）", "contact": "虚构巳", "contact_phone": "13800000053",
        "buyer_address": "芜湖市弋江区虚构路53号", "site": site,
        "contract_type": "买卖合同", "amount_label": "买卖", "sign_date": "2024-04-08", "qty": "2", "qty_actual": "2",
        "total": "260,000.00", "paid": "234,000.00", "unpaid": "26,000.00",
        "gov_accept": "2024-10-18", "last_pay_date": "2024-11-05", "reason": "电梯已验收，买方未付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "芜湖虚构湾项目电梯买卖合同.pdf"), [
        f"""电梯买卖合同

合同编号：AH9000053
买方（甲方）：{wrapped}
卖方（乙方）：日立电梯（中国）有限公司

第一条 乙方向甲方供应电梯2台，工程地点：{site}。
第二条 合同总价为人民币260,000元（大写：贰拾陆万元整）。
第三条 付款方式：
3.1 电梯到货后15日内，甲方支付合同总价的90%；
3.2 电梯经政府验收合格后15日内，甲方支付至合同总价的100%。
第四条 因本合同引起的争议，任何一方可向工程所在地人民法院提起诉讼。

买方（盖章）：{wrapped}
卖方（盖章）：日立电梯（中国）有限公司
签订日期：2024年4月8日""",
    ])
    _text_pdf(os.path.join(ROOT, case, "materials", "芜湖虚构集团电梯采购战略合同.pdf"), [
        """电梯采购战略合同

甲方：芜湖虚构集团有限公司（含其下属项目公司）
乙方：日立电梯（中国）有限公司

第一条 合作范围：甲方及其下属项目公司在合作期内采购电梯，按本合同约定的条件与乙方签订具体合同。
第二条 价格：各型号电梯按双方确认的价格表执行，合作期内不作调整。
第三条 本合同有效期三年，自双方盖章之日起生效。""",
    ])
    for i, code in enumerate(["31103402202400000531", "31103402202400000532"], start=1):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-953{i}", "user": buyer,
            "installer": "虚构电梯工程有限公司", "device_code": code,
            "inspect_date": "2024年10月11日", "approve_date": "2024年10月18日",
            "site": site, "model": "HGP",
        })


def case_seal_page_after_cover() -> None:
    """出处写「盖章页」没写页码时取盖章所在的页（#353）：文字版买卖合同分三页，甲方、乙方名称在封面（第 1 页）和签章页
    （第 3 页「甲方（盖章）：……」）都出现，模型给合同甲方 / 乙方写的出处是「《合同》盖章页甲方 / 乙方」→ 两个字段与沿用
    合同甲方的被告名称都是「材料第 3 页」。改动前取名称第一次出现的封面（第 1 页），页码错误，门槛失败。"""
    _sales_case(
        "虚构签章页案BC", "57", "常州虚构实业有限公司", "新北区", "常州市", "虚构湾", "虚构巳",
        {"buyer_address": "常州市天宁区虚构路57号", "sign_iso": "2024-03-01", "sign_cn": "2024年3月1日",
         "accept_iso": "2024-09-10", "accept_cn": "2024年9月10日", "inspect_cn": "2024年9月3日", "last_pay": "2024-09-25"},
        {"total": "260,000.00", "paid": "234,000.00", "unpaid": "26,000.00"},
        _BREACH_PENALTY,
        "因本合同引起的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。",
        seal_page=True,
    )


def case_split_day_date() -> None:
    """验收报告批准日期的「日」断在两行（#394）：一份写「2024年9月2⏎6日」→ 接成 9 月 26 日；另一份写
    「2024年9月3⏎1日」→ 9 月没有 31 日，读不出。验收日期取 9 月 26 日，出处提醒有一份没读出、可能不是最晚，标待核实。
    断行只读第一位时取成 9 月 3 日、审核页显示正常；不提醒时显示正常：门槛都失败。"""
    _sales_case(
        "虚构断行日期案BB", "54", "徐州虚构云台实业有限公司", "云龙区", "徐州市", "虚构台", "虚构午",
        {"buyer_address": "徐州市泉山区虚构路54号", "sign_iso": "2024-03-01", "sign_cn": "2024年3月1日",
         "accept_iso": "2024-09-26", "accept_cn": "2024年9月26日", "inspect_cn": "2024年9月13日", "last_pay": "2024-10-15"},
        {"total": "260,000.00", "paid": "234,000.00", "unpaid": "26,000.00"},
        _BREACH_PENALTY,
        "因本合同引起的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。",
        approve_dates=("2024年9月2\n6日", "2024年9月3\n1日"),
    )


def case_two_scanned_contracts() -> None:
    """买卖、安装两份扫描合同一起上传，审批表只写安装合同的编号（#369）→ 付款 / 违约 / 争议条款、签约日期、甲方、台数都取自
    安装合同。两份正文互相引用对方的编号；买卖合同排在前面，改动前先读它、各项都取自买卖合同，门槛失败。买卖合同只识别
    开头几页，缓存里没有后面的页：以后改动若让它多读，严格回放缓存未命中。"""
    case = "虚构两份合同案BD"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, seller = "南京虚构澜湾置业有限公司", "日立电梯（中国）有限公司梧桐分公司"
    site = "南京市浦口区虚构澜湾路54号"
    _approval(case, f"AH9000054{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000154", "title": f"AH9000054{buyer}虚构澜湾项目",
        "contract_no": "AH9000054", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构午", "contact_phone": "13800000054",
        "buyer_address": "南京市秦淮区虚构路54号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-04-18", "qty": "2", "qty_actual": "2",
        "total": "300,000.00", "paid": "240,000.00", "unpaid": "60,000.00",
        "gov_accept": "2024-11-21", "last_pay_date": "2024-09-12",
        "reason": "电梯已于2024年11月检验合格，付款条件已成就，甲方至今未支付剩余款项，多次催收未果。",
    })
    _scanned_pdf(os.path.join(ROOT, case, "materials", "虚构澜湾项目电梯买卖合同.pdf"), [
        """电梯买卖合同

合同编号：AH9000055
项目名称：虚构澜湾项目
买方（甲方）：南京虚构澜湾物资有限公司
卖方（乙方）：日立电梯（中国）有限公司

本合同与合同编号：AH9000054的安装合同配套执行。""",
        """第一条 标的
1.1 甲方向乙方购买电梯共3台，交货地点为虚构澜湾项目工地。

第二条 合同价款
2.1 本合同设备总价为人民币900,000元（大写：玖拾万元整），含税。""",
        """第三条 付款方式
3.1 本合同签订后10个日历日内，甲方支付设备总价的30%作为定金。
3.2 发货前10个日历日内，甲方支付设备总价的70%。

第四条 违约责任
4.1 甲方逾期付款的，每逾期一日，按应付未付款的万分之五向乙方支付违约金。""",
        """第五条 争议解决
因本合同引起的争议，双方应协商解决；协商不成的，提交南京仲裁委员会仲裁。
（以下无正文）

甲方（盖章）：南京虚构澜湾物资有限公司
乙方（盖章）：日立电梯（中国）有限公司
签订日期：2024年3月8日""",
    ])
    _scanned_pdf(os.path.join(ROOT, case, "materials", "虚构澜湾项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000054
项目名称：虚构澜湾项目
甲方（发包方）：{buyer}
乙方（安装方）：{seller}

本合同与合同编号：AH9000055的买卖合同配套执行。""",
        f"""第一条 工程概况
1.1 工程地点：{site}。
1.2 乙方负责安装电梯共2台。

第二条 合同价款
2.1 本合同安装总价为人民币300,000元（大写：叁拾万元整），含税。""",
        """第三条 付款方式
3.1 本合同签订后15个日历日内，甲方支付合同总价的40%作为预付款。
3.2 电梯安装完毕后15个日历日内，甲方支付合同总价的40%。
3.3 电梯经特种设备检验机构检验合格后15个日历日内，甲方支付合同总价的20%。

第四条 违约责任
4.1 甲方逾期付款的，每逾期一日，按应付未付款的万分之三向乙方支付违约金。""",
        f"""第五条 争议解决
因本合同引起的争议，双方应协商解决；协商不成的，任何一方均可向工程所在地人民法院提起诉讼。
（以下无正文）

甲方（盖章）：{buyer}
乙方（盖章）：{seller}
签订日期：2024年4月18日""",
    ])
    for n in (1, 2):
        _report(case, f"电梯监督检验报告{n}.pdf", {
            "report_no": f"XG-DTJ-2024-905{n + 3}", "user": buyer,
            "installer": seller, "device_code": f"3110320120240000005{n + 3}",
            "inspect_date": "2024年11月14日", "approve_date": "2024年11月21日",
            "site": f"{site}{n}栋", "model": "HGP",
        })


def case_page_ocr_failed() -> None:
    """扫描合同第 2 页识别失败（#406）：违约金、争议解决条款都写在这一页。付款条款在第 1 页、读到了。没读到不等于没约定：
    违约金一项不写 LPR、法院不按未约定推，都留【待补充】，写明第 2 页识别失败。第 2 页的缓存是手工放的 .failed（见该案 NOTES.md）。"""
    case = "虚构识别失败案BE"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "常州虚构置业有限公司", "常州市天宁区虚构路57号虚构苑"
    _approval(case, f"AH9000057{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000157", "title": f"AH9000057{buyer}虚构苑项目",
        "contract_no": "AH9000057", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构未", "contact_phone": "13800000057",
        "buyer_address": "常州市钟楼区虚构路57号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-05-13", "qty": "1", "qty_actual": "1",
        "total": "60,000.00", "paid": "30,000.00", "unpaid": "30,000.00",
        "gov_accept": "2024-10-18", "last_pay_date": "2024-06-03", "reason": "电梯已验收，买方未支付验收款。",
    })
    _scanned_pdf(os.path.join(ROOT, case, "materials", "常州虚构苑项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000057
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

一、总则
工程地点：{site}。乙方负责安装电梯1台。

二、合同价格
2.1 本合同安装总价为人民币60,000元（大写：陆万元整）。

三、付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%；
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。""",
        """四、违约责任
4.1 甲方逾期付款的，每逾期一日，按应付未付款的万分之三向乙方支付违约金。
4.2 乙方未按约定期限竣工的，应承担甲方因此造成的直接损失。

五、争议解决
5.1 因本合同引起的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。""",
        f"""六、其他
6.1 本合同未尽事宜，双方另行协商。
6.2 本合同一式肆份，甲乙双方各执贰份。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年5月13日""",
    ])
    _report(case, "电梯监督检验报告1.pdf", {
        "report_no": "XG-DTJ-2024-5701", "user": buyer,
        "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": "31103204022024000571",
        "inspect_date": "2024年10月11日", "approve_date": "2024年10月18日",
        "site": site, "model": "HGP",
    })


def case_page_barely_recognized() -> None:
    """扫描合同第 2 页没认全、付款条款里又有一句「甲方逾期付款的，工期顺延」（PR #446）：违约金、争议解决条款都写在第 2 页，
    这页印了不少字，识别只回来页码；第 1 页那句没写要付什么，不是违约条款。都不能当成「合同未约定」写 LPR。
    第 2 页的 OCR 缓存、抽取返回里的那句是手工放的（见该案 NOTES.md）。"""
    case = "虚构没认全案BI"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "泰州虚构置业有限公司", "泰州市海陵区虚构路60号虚构汀"
    _approval(case, f"AH9000060{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000160", "title": f"AH9000060{buyer}虚构汀项目",
        "contract_no": "AH9000060", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构戌", "contact_phone": "13800000060",
        "buyer_address": "泰州市高港区虚构路60号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-05-13", "qty": "1", "qty_actual": "1",
        "total": "60,000.00", "paid": "30,000.00", "unpaid": "30,000.00",
        "gov_accept": "2024-10-18", "last_pay_date": "2024-06-03", "reason": "电梯已验收，买方未支付验收款。",
    })
    _scanned_pdf(os.path.join(ROOT, case, "materials", "泰州虚构汀项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000060
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

一、总则
工程地点：{site}。乙方负责安装电梯1台。

二、合同价格
2.1 本合同安装总价为人民币60,000元（大写：陆万元整）。

三、付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%；
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。
3.3 甲方逾期付款的，工期相应顺延。""",
        """四、违约责任
4.1 甲方逾期付款的，每逾期一日，按应付未付款的万分之三向乙方支付违约金。
4.2 乙方未按约定期限竣工的，应承担甲方因此造成的直接损失。

五、争议解决
5.1 因本合同引起的争议，双方协商解决；协商不成的，任何一方可向工程所在地人民法院提起诉讼。""",
        f"""六、其他
6.1 本合同未尽事宜，双方另行协商。
6.2 本合同一式肆份，甲乙双方各执贰份。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年5月13日""",
    ])
    _report(case, "电梯监督检验报告1.pdf", {
        "report_no": "XG-DTJ-2024-6001", "user": buyer,
        "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": "31103204022024000601",
        "inspect_date": "2024年10月11日", "approve_date": "2024年10月18日",
        "site": site, "model": "HGP",
    })


def _warranty_period_case(
    case: str, buyer: str, *, no: str, city: str, district: str, project: str, contact: str, code: str,
    sign: tuple[str, str], accept: tuple[str, str, str], warranty: str,
) -> None:
    """文字版安装合同，欠款 50000 元里含未到期的质保金 5000 元；warranty 是质保金条款里质保期的写法。
    sign：审批表签约日期、合同签订日期；accept：审批表验收日期、报告检验日期、报告批准日期。"""
    site = f"{city}{district}虚构路{no}号{project}"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    _approval(case, f"AH90000{no}{buyer}诉讼审批表.pdf", {
        "serial": f"SS2099-0001{no}", "title": f"AH90000{no}{buyer}{project}项目",
        "contract_no": f"AH90000{no}", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": contact, "contact_phone": f"138000000{no}",
        "buyer_address": f"{city}{district}虚构路{no}号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": sign[0], "qty": "2", "qty_actual": "2",
        "total": "100,000.00", "paid": "50,000.00", "unpaid": "50,000.00", "retention": "5,000.00元",
        "gov_accept": accept[0], "last_pay_date": "2025-04-01", "reason": "电梯已验收并移交，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", f"{city.removesuffix('市')}{project}项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH90000{no}
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：{site}。乙方负责安装客梯2台。

第二条 合同价款
本合同安装总价为人民币100,000元（大写：壹拾万元整）。

第三条 工期
乙方在电梯到场后60日内完成安装。

第四条 付款条件
4.1 甲方须采用电汇方式向乙方付款。
4.2 甲方在安装前7日向乙方支付合同总价的40%作为动工款。
4.3 电梯经技术监督部门验收合格后15日内，甲方支付至合同总价的95%。
4.4 余款5%为质保金，质保期（自验收合格之日起{warranty}）满后30日内无息付清。""",
        f"""第五条 违约责任
甲方逾期付款的，应向乙方支付逾期付款利息。

第六条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：{sign[1]}""",
    ])
    for i in (1, 2):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-{accept[0][:4]}-{no}{i:02d}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": f"{code}{i}",
            "inspect_date": accept[1], "approve_date": accept[2],
            "site": site, "model": "HGP",
        })


def case_split_warranty_months() -> None:
    """质保期的月数断在两行（#407）：「2」换行「4个月」→ 24 个月，as_of 时未届满，诉请金额 = 未付 − 质保金。
    只读后一段时是 4 个月、已届满，诉请金额写成未付款全额，出处也不提醒。"""
    _warranty_period_case(
        "虚构断行质保期案BG", "徐州虚构泉山置业有限公司",
        no="58", city="徐州市", district="泉山区", project="虚构澜", contact="虚构申", code="3110320320260000058",
        sign=("2025-03-06", "2025年3月8日"), accept=("2026-01-10", "2026年1月5日", "2026年1月10日"),
        warranty="2\n4个月",
    )


def case_year_and_month_warranty() -> None:
    """质保期写成「一年六个月」（#432）→ 18 个月，as_of 时未届满，诉请金额 = 未付 − 质保金。
    只读「一年」时已届满，诉请金额写成未付款全额，出处也不提醒。"""
    _warranty_period_case(
        "虚构年月质保期案BH", "淮安虚构清江置业有限公司",
        no="59", city="淮安市", district="清江浦区", project="虚构汀", contact="虚构酉", code="3110320820250000059",
        sign=("2025-03-06", "2025年3月8日"), accept=("2025-08-01", "2025年7月28日", "2025年8月1日"),
        warranty="一年六个月",
    )


def case_hundred_months_warranty() -> None:
    """质保期写成「一百二十个月」（#456）→ 120 个月，as_of 时未届满，诉请金额 = 未付 − 质保金。
    只读「二十个月」时已届满，诉请金额写成未付款全额，出处也不提醒。"""
    _warranty_period_case(
        "虚构百月质保期案BJ", "镇江虚构京口置业有限公司",
        no="61", city="镇江市", district="京口区", project="虚构沂", contact="虚构亥", code="3110321120230000061",
        sign=("2023-03-06", "2023年3月8日"), accept=("2023-08-01", "2023年7月28日", "2023年8月1日"),
        warranty="一百二十个月",
    )


def case_lawyer_left_qty_blank() -> None:
    """合同与验收报告台数不一致、律师在台数断点留空（#545，维护者决定；开发口径，律师未明确）：合同、审批表都写 3 台，只有
    两份文字版验收报告，合同没有 VGE 家用电梯 → 台数断点请律师定，律师留空：起诉状写【待补充】，不按验收报告的 2 台写。"""
    case = "虚构台数留空案BM"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "连云港虚构置业有限公司", "连云港市海州区虚构路64号虚构澜庭"
    _approval(case, f"AH9000064{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000164", "title": f"AH9000064{buyer}虚构澜庭项目",
        "contract_no": "AH9000064", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构辰", "contact_phone": "13800000064",
        "buyer_address": "连云港市海州区虚构路64号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-05-13", "qty": "3", "qty_actual": "3",
        "total": "90,000.00", "paid": "45,000.00", "unpaid": "45,000.00",
        "gov_accept": "2024-11-22", "last_pay_date": "2024-07-15", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "连云港虚构澜庭项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000064
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：{site}。乙方负责安装电梯3台。

第二条 合同价款
本合同安装总价为人民币90,000元（大写：玖万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方未按约定付款的，应向乙方支付合同总价5%的违约金。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年5月15日""",
    ])
    for i in (1, 2):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-964{i}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": f"3110320702024000064{i}",
            "inspect_date": "2024年11月18日", "approve_date": f"2024年11月{20 + i}日",
            "site": site, "model": "HGP",
        })


def case_only_plaintiff_penalty() -> None:
    """合同全文只写了乙方逾期竣工的违约金，没有甲方逾期付款的约定（#569）：不把乙方的违约金当成被告的、不引用，按合同没约定
    写逾期付款利息 + 一年期 LPR，标待核实。**LLM 缓存是人为改过的**（把乙方那句当成违约条款抽出来，见该案 NOTES.md）。"""
    case = "虚构只写乙方违约案BN"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, site = "盐城虚构置业有限公司", "盐城市亭湖区虚构路65号虚构汀"
    _approval(case, f"AH9000065{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000165", "title": f"AH9000065{buyer}虚构汀项目",
        "contract_no": "AH9000065", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构巳", "contact_phone": "13800000065",
        "buyer_address": "盐城市亭湖区虚构路65号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-04-10", "qty": "2", "qty_actual": "2",
        "total": "70,000.00", "paid": "35,000.00", "unpaid": "35,000.00",
        "gov_accept": "2024-10-18", "last_pay_date": "2024-06-20", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "盐城虚构汀项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000065
甲方：{buyer}
乙方：日立电梯（中国）有限公司梧桐分公司

第一条 工程概况
工程地点：{site}。乙方负责安装电梯2台。

第二条 合同价款
本合同安装总价为人民币70,000元（大写：柒万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 工期与违约责任
4.1 乙方应在具备安装条件后60日内完成安装。
4.2 乙方未按约定期限竣工的，每逾期一日，按合同总价的万分之三向甲方支付违约金。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：日立电梯（中国）有限公司梧桐分公司
签订日期：2024年4月12日""",
    ])
    for i in (1, 2):
        _report(case, f"电梯监督检验报告{i}.pdf", {
            "report_no": f"XG-DTJ-2024-965{i}", "user": buyer,
            "installer": "日立电梯（中国）有限公司梧桐分公司", "device_code": f"3110320902024000065{i}",
            "inspect_date": "2024年10月11日", "approve_date": "2024年10月18日",
            "site": site, "model": "HGP",
        })


def case_blank_page_in_scan() -> None:
    """扫描合同中间夹一页空白页，只有背面很淡的透印（#570）：材料同虚构扫描未约定管辖案AV（须先生成），只在合同第 1 页后面多这一页。
    空白页不送识别、算读过 → 合同照样算全文读完，写法同案AV。改成送识别（缓存里没有这一页）或算没读到时，门槛失败。"""
    case, same_as = "虚构扫描空白页案BP", "虚构扫描未约定管辖案AV"
    shutil.copytree(os.path.join(ROOT, same_as, "materials"), os.path.join(ROOT, case, "materials"), dirs_exist_ok=True)
    name = "无锡虚构广场项目电梯安装合同.pdf"
    with fitz.open(os.path.join(ROOT, same_as, "materials", name)) as doc, fitz.open() as back:
        page = back.new_page()
        page.draw_rect(page.rect, color=None, fill=(0.97,) * 3)
        page.insert_textbox(fitz.Rect(60, 60, 535, 790), "背面透过来的字，比纸色只深一点\n" * 20, fontname=_FONT, fontsize=12, color=(0.91,) * 3)
        pix = page.get_pixmap(dpi=120, colorspace=fitz.csGRAY)
        blank = doc.new_page(1, width=page.rect.width, height=page.rect.height)
        blank.insert_image(blank.rect, stream=pix.tobytes("png"))
        doc.save(os.path.join(ROOT, case, "materials", name), garbage=4, deflate=True)


def case_pleading_among_materials() -> None:
    """
    虚构夹带起诉状案 BO：律师写好的起诉状和材料一起上传，开头写着与审批表相同的合同编号（#572）。
    起诉状不算合同 → 只有一份合同的编号对得上，扫描合同的条款照常取；认成合同时两份都对得上、认不准本案合同。
    """
    case = "虚构夹带起诉状案BO"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, seller = "常州虚构置业有限公司", "日立电梯（中国）有限公司梧桐分公司"
    site = "常州市新北区虚构路66号虚构雅苑"
    _approval(case, f"AH9000066{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000166",
        "title": f"AH9000066{buyer}虚构雅苑项目",
        "contract_no": "AH9000066",
        "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer,
        "contact": "虚构戌",
        "contact_phone": "13800000066",
        "buyer_address": "常州市天宁区虚构路66号",
        "site": site,
        "contract_type": "安装合同",
        "amount_label": "安装",
        "sign_date": "2024-04-10",
        "qty": "1",
        "qty_actual": "1",
        "total": "200,000.00",
        "paid": "160,000.00",
        "unpaid": "40,000.00",
        "gov_accept": "2024-10-24",
        "last_pay_date": "2024-09-05",
        "reason": "电梯已检验合格，付款条件已成就，甲方至今未支付剩余款项，多次催收未果。",
    })
    _scanned_pdf(os.path.join(ROOT, case, "materials", "虚构雅苑项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000066
项目名称：虚构雅苑项目
甲方（发包方）：{buyer}
乙方（安装方）：{seller}

第一条 工程概况
1.1 工程地点：{site}。
1.2 乙方负责安装电梯共1台。

第二条 合同价款
2.1 本合同安装总价为人民币200,000元（大写：贰拾万元整），含税。""",
        """第三条 付款方式
3.1 本合同签订后15个日历日内，甲方支付合同总价的40%作为预付款。
3.2 电梯安装完毕后15个日历日内，甲方支付合同总价的40%。
3.3 电梯经特种设备检验机构检验合格后15个日历日内，甲方支付合同总价的20%。

第四条 违约责任
4.1 甲方逾期付款的，每逾期一日，按应付未付款的万分之三向乙方支付违约金。""",
        f"""第五条 争议解决
因本合同引起的争议，双方应协商解决；协商不成的，任何一方均可向工程所在地人民法院提起诉讼。
（以下无正文）

甲方（盖章）：{buyer}
乙方（盖章）：{seller}
签订日期：2024年4月10日""",
    ])
    _text_pdf(os.path.join(ROOT, case, "materials", f"起诉状-{buyer}.pdf"), [
        f"""民事起诉状

原告：{seller}
被告：{buyer}
案由：安装合同纠纷
合同编号：AH9000066

诉讼请求：
一、判令被告支付安装款40,000元及逾期付款违约金；
二、本案诉讼费用由被告承担。

事实与理由：
原、被告签订《电梯安装合同》，由原告为被告的虚构雅苑项目安装电梯。电梯已检验合格，被告未付清安装款。

此致
常州市新北区人民法院
具状人：{seller}""",
    ])
    _report(case, "电梯监督检验报告.pdf", {
        "report_no": "XG-DTJ-2024-9066",
        "user": buyer,
        "installer": seller,
        "device_code": "31103204202400000661",
        "inspect_date": "2024年10月21日",
        "approve_date": "2024年10月24日",
        "site": site,
        "model": "HGP",
    })


def case_spaced_report_numbers() -> None:
    """
    虚构编号空格案BQ：四份各一页的扫描验收报告，编号开头都是「XN-TJ-2024」（#607）。前两份没有设备代码、编号识别出来横杠旁多了空格
    （「XN-TJ-2024 -42581」），后两份设备代码不同、编号在横杠处断行。编号停在空格处，或只因编号截成一样就算重复，都少数。
    **OCR 缓存是人为改过的**（只改编号那一行的空格，见该案 NOTES.md）。
    """
    case = "虚构编号空格案BQ"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, seller = "泰州虚构置业有限公司", "日立电梯（中国）有限公司梧桐分公司"
    site = "泰州市海陵区虚构路68号虚构云庭"
    _approval(case, f"AH9000068{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000168", "title": f"AH9000068{buyer}虚构云庭项目",
        "contract_no": "AH9000068", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构亥", "contact_phone": "13800000068",
        "buyer_address": "泰州市海陵区虚构路68号", "site": site,
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-03-11", "qty": "4", "qty_actual": "4",
        "total": "120,000.00", "paid": "60,000.00", "unpaid": "60,000.00",
        "gov_accept": "2024-09-26", "last_pay_date": "2024-05-20", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "泰州虚构云庭项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000068
甲方：{buyer}
乙方：{seller}

第一条 工程概况
工程地点：{site}。乙方负责安装电梯4台。

第二条 合同价款
本合同安装总价为人民币120,000元（大写：壹拾贰万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方未按约定付款的，应向乙方支付合同总价5%的违约金。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：{seller}
签订日期：2024年3月12日""",
    ])
    reports = [
        ("XN-TJ-2024-42581", None),
        ("XN-TJ-2024-75045", None),
        ("XN-TJ-2024-\n00036", "31103212202400000683"),
        ("XN-TJ-2024-\n00071", "31103212202400000684"),
    ]
    for i, (no, code) in enumerate(reports, start=1):
        device = f"\n设备代码：{code}" if code else ""
        _scanned_pdf(os.path.join(ROOT, case, "materials", f"电梯监督检验报告{i}.pdf"), [
            f"""曳引驱动乘客电梯监督检验报告

报告编号：{no}

使用单位名称：{buyer}
施工单位名称：{seller}
安装地点：{site}
设备品种：曳引驱动乘客电梯{device}
施工类别：安装
检验结论：合格

批准：虚构检验员  日期：2024年9月2{i}日
（检验机构公章或者检验专用章）""",
        ])


def case_merged_report_scan() -> None:
    """
    虚构合并报告案 BR：34 份验收报告合并成一个 34 页的扫描 PDF，每页一台电梯的报告首页，合同 34 台（#610）。
    首页算 1 页、其余最多 30 页时只数出 31 台、停在台数断点；最晚批准日期在第 33 页，只读 31 页取不到。
    """
    case = "虚构合并报告案BR"
    os.makedirs(os.path.join(ROOT, case, "materials"), exist_ok=True)
    buyer, seller = "徐州虚构置业有限公司", "日立电梯（中国）有限公司梧桐分公司"
    site = "徐州市云龙区虚构路68号虚构新城"
    _approval(case, f"AH9000068{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000168",
        "title": f"AH9000068{buyer}虚构新城项目",
        "contract_no": "AH9000068",
        "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer,
        "contact": "虚构亥",
        "contact_phone": "13800000068",
        "buyer_address": "徐州市云龙区虚构路68号",
        "site": site,
        "contract_type": "安装合同",
        "amount_label": "安装",
        "sign_date": "2024-02-20",
        "qty": "34",
        "qty_actual": "34",
        "total": "1,700,000.00",
        "paid": "1,360,000.00",
        "unpaid": "340,000.00",
        "gov_accept": "2024-11-26",
        "last_pay_date": "2024-08-15",
        "reason": "电梯已检验合格，买方未支付验收款，多次催收未果。",
    })
    _text_pdf(os.path.join(ROOT, case, "materials", "徐州虚构新城项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：AH9000068
甲方：{buyer}
乙方：{seller}

第一条 工程概况
工程地点：{site}。乙方负责安装电梯共34台。

第二条 合同价款
本合同安装总价为人民币1,700,000元（大写：壹佰柒拾万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯安装完毕后10日内，甲方支付至合同价款的80%。
3.3 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方逾期付款的，每逾期一日，按应付未付款的万分之三向乙方支付违约金。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：{seller}
签订日期：2024年2月20日""",
    ])
    _scanned_pdf(os.path.join(ROOT, case, "materials", "电梯监督检验报告合并.pdf"), [
        f"""电梯监督检验报告

报告编号：HB2024{100 + 7 * k}
设备品种：曳引驱动乘客电梯
设备代码：3110{100000 + 7919 * k}2024{1000 + 37 * k}
安装地点：虚构新城{k}号梯
检验结论：合格
批准：虚构检验员  日期：2024年{'11月26' if k == 33 else f'10月{8 + k % 20}'}日"""
        for k in range(1, 35)
    ])


def case_variation_quote_settlement() -> None:
    """
    虚构签证报价结算案 BS：安装合同的编号栏空白，另有签证资料、报价确认书、结算书（#609）。报价确认书写着与审批表
    相同的合同编号，标题排在商标、标语、表单编号、公司名后面；结算书首行是合同名 → 三份都不算合同、不读，只有一份合同，
    扫描合同的条款照常取。认成合同时，写着编号的报价确认书会被当成本案合同。
    """
    case = "虚构签证报价结算案BS"
    materials = os.path.join(ROOT, case, "materials")
    os.makedirs(materials, exist_ok=True)
    buyer, seller = "镇江虚构置业有限公司", "日立电梯（中国）有限公司梧桐分公司"
    site = "镇江市京口区虚构路67号虚构云庭"
    _approval(case, f"AH9000067{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000167",
        "title": f"AH9000067{buyer}虚构云庭项目",
        "contract_no": "AH9000067",
        "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer,
        "contact": "虚构亥",
        "contact_phone": "13800000067",
        "buyer_address": "镇江市润州区虚构路67号",
        "site": site,
        "contract_type": "安装合同",
        "amount_label": "安装",
        "sign_date": "2024-05-10",
        "qty": "1",
        "qty_actual": "1",
        "total": "300,000.00",
        "paid": "240,000.00",
        "unpaid": "60,000.00",
        "gov_accept": "2024-11-22",
        "last_pay_date": "2024-10-08",
        "reason": "电梯已检验合格，付款条件已成就，甲方至今未支付剩余款项，多次催收未果。",
    })
    _scanned_pdf(os.path.join(materials, "虚构云庭项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：
项目名称：虚构云庭项目
甲方（发包方）：{buyer}
乙方（安装方）：{seller}

第一条 工程概况
1.1 工程地点：{site}。
1.2 乙方负责安装电梯共1台。

第二条 合同价款
2.1 本合同安装总价为人民币300,000元（大写：叁拾万元整），含税。
2.2 施工中发生变更的，以双方签字的现场签证单为准，竣工后一并结算。""",
        """第三条 付款方式
3.1 本合同签订后15个日历日内，甲方支付合同总价的40%作为预付款。
3.2 电梯安装完毕后15个日历日内，甲方支付合同总价的40%。
3.3 电梯经特种设备检验机构检验合格后15个日历日内，甲方支付合同总价的20%。

第四条 违约责任
4.1 甲方逾期付款的，每逾期一日，按应付未付款的万分之三向乙方支付违约金。""",
        f"""第五条 争议解决
因本合同引起的争议，双方应协商解决；协商不成的，任何一方均可向工程所在地人民法院提起诉讼。
（以下无正文）

甲方（盖章）：{buyer}
乙方（盖章）：{seller}
签订日期：2024年5月10日""",
    ])
    _scanned_pdf(os.path.join(materials, "AH9000067安装签证资料1.pdf"), [
        f"""{seller}

工程施工联系单  编号：XG-LX-011

工程名称：虚构云庭电梯安装工程
合同金额：300,000元
工程部位：电梯井道
联系内容：井道内增加钢梁2根，增加费用8,000元。""",
    ])
    _scanned_pdf(os.path.join(materials, "001.pdf"), [
        f"""XUGOU
Ride the Next
XG-XX00-GC-0000 第1版
{seller}
维护修理工程业务报价确认书
致：{buyer}
公司的报价如下：
项目名称：维护修理
报价日期：
2024/6/24
合同编号：AH9000067
报价内容：更换轿厢照明及井道护栏。
报价金额：12,000元
付款方式：合同签订后10日内一次性付清。
违约责任：逾期付款的，每逾期一日按万分之八支付违约金。""",
    ])
    _scanned_pdf(os.path.join(materials, "002.pdf"), [
        f"""虚构云庭项目电梯安装工程合同



结

算

书



施工单位：{seller}
建设单位：{buyer}
编制日期：2024年12月2日""",
    ])
    _report(case, "电梯监督检验报告.pdf", {
        "report_no": "XG-DTJ-2024-9067",
        "user": buyer,
        "installer": seller,
        "device_code": "31103204202400000671",
        "inspect_date": "2024年11月19日",
        "approve_date": "2024年11月22日",
        "site": site,
        "model": "HGP",
    })


def _install_case_with_reports(case: str, v: dict) -> str:
    """文字版安装合同 + 审批表（虚构编号错位案BT、虚构文字扫描重复案BU 共用），台数由 v["qty"] 定；报告由调用方另加。返回材料目录。"""
    materials = os.path.join(ROOT, case, "materials")
    os.makedirs(materials, exist_ok=True)
    buyer, seller, no = v["buyer"], "日立电梯（中国）有限公司梧桐分公司", v["contract_no"]
    _approval(case, f"{no}{buyer}诉讼审批表.pdf", {
        "serial": v["serial"], "title": f"{no}{buyer}{v['project']}项目",
        "contract_no": no, "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": v["contact"], "contact_phone": v["phone"],
        "buyer_address": v["address"], "site": f"{v['address']}{v['project']}",
        "contract_type": "安装合同", "amount_label": "安装", "sign_date": "2024-03-11",
        "qty": str(v["qty"]), "qty_actual": str(v["qty"]),
        "total": "120,000.00", "paid": "60,000.00", "unpaid": "60,000.00",
        "gov_accept": "2024-09-26", "last_pay_date": "2024-05-20", "reason": "电梯已验收，买方未支付验收款。",
    })
    _text_pdf(os.path.join(materials, f"{v['project']}项目电梯安装合同.pdf"), [
        f"""电梯安装合同

合同编号：{no}
甲方：{buyer}
乙方：{seller}

第一条 工程概况
工程地点：{v['address']}{v['project']}。乙方负责安装电梯{v['qty']}台。

第二条 合同价款
本合同安装总价为人民币120,000元（大写：壹拾贰万元整）。

第三条 付款方式
3.1 电梯进场后10日内，甲方支付合同价款的50%。
3.2 电梯经政府验收合格后15日内，甲方支付至合同价款的100%。

第四条 违约责任
甲方未按约定付款的，应向乙方支付合同总价5%的违约金。

第五条 争议解决
因本合同发生的争议，双方协商不成的，向工程所在地人民法院提起诉讼。

（以下无正文）
甲方（盖章）：{buyer}
乙方（盖章）：{seller}
签订日期：2024年3月12日""",
    ])
    return materials


def case_report_ids_away_from_labels() -> None:
    """
    虚构编号错位案 BT：文字版检验报告的文字层不按版面顺序，标签和值分开，没有设备代码（#611）。曳引梯两台（一页一台）的报告编号
    排在页首、标签在页末；扶梯两台（一页一台）的「报告编号：」后面接的是产品型号。每页都印使用单位的信用代码和施工单位的许可证号。
    """
    v = {
        "buyer": "宿迁虚构置业有限公司", "contract_no": "AH9000069", "serial": "SS2099-000169", "project": "虚构星城",
        "address": "宿迁市宿城区虚构路69号", "contact": "虚构鼠", "phone": "13800000069", "qty": 4,
    }
    materials = _install_case_with_reports("虚构编号错位案BT", v)
    values = f"{v['buyer']}\n91999900MA1K00069F\n日立电梯（中国）有限公司梧桐分公司\nTS3399999-2099"
    _text_pdf(os.path.join(materials, "曳引电梯监督检验报告.pdf"), [
        f"""TJ20240009{n}
设备品种
产品型号
使用单位名称
使用单位统一社会信用代码
施工单位名称
曳引驱动乘客电梯
HGE-1050-CO105
{values}
检验结论：合格
批准：虚构检验员  日期：2024年9月{day}日
曳引驱动乘客电梯监督检验报告
报告编号："""
        for n, day in ((11, 18), (12, 19))
    ])
    _text_pdf(os.path.join(materials, "自动扶梯监督检验报告.pdf"), [
        f"""自动扶梯监督检验报告
报告编号：
1000XX-EN
设备品种
产品型号
使用单位名称
使用单位统一社会信用代码
施工单位名称
自动扶梯
TJ20240009{n}
{values}
检验结论：合格
批准：虚构检验员  日期：2024年9月{day}日"""
        for n, day in ((21, 23), (22, 24))
    ])


def case_text_and_scan_of_same_report() -> None:
    """
    虚构文字扫描重复案 BU：3 台电梯的验收报告，1、2 号是文字版（设备代码、报告编号都离开了标签），2 号另有扫描件、只拍到报告编号；
    3 号只有扫描件，「设备品种」栏没拍到，同一张又上传了一遍（#615）。去重后 3 台。
    """
    v = {
        "buyer": "盐城虚构置业有限公司", "contract_no": "AH9000070", "serial": "SS2099-000170", "project": "虚构月城",
        "address": "盐城市亭湖区虚构路70号", "contact": "虚构牛", "phone": "13800000070", "qty": 3,
    }
    materials = _install_case_with_reports("虚构文字扫描重复案BU", v)
    seller = "日立电梯（中国）有限公司梧桐分公司"
    _text_pdf(os.path.join(materials, "1-2号梯监督检验报告.pdf"), [
        f"""TJ20240007{n}
设备品种
设备代码
使用单位名称
使用单位统一社会信用代码
施工单位名称
曳引驱动乘客电梯
{v['buyer']}
91999900MA1K00070L
{seller}
311032092024000007{n}
检验结论：合格
批准：虚构检验员  日期：2024年9月{day}日
曳引驱动乘客电梯监督检验报告
报告编号："""
        for n, day in ((11, 18), (12, 19))
    ])
    _scanned_pdf(os.path.join(materials, "2号梯监督检验报告（扫描）.pdf"), [
        f"""曳引驱动乘客电梯监督检验报告

报告编号：TJ2024000712
设备品种：曳引驱动乘客电梯
使用单位名称：{v['buyer']}
检验结论：合格
批准：虚构检验员  日期：2024年9月19日""",
    ])
    for name in ("3号梯监督检验报告（扫描）.pdf", "3号梯监督检验报告（扫描）副本.pdf"):
        _scanned_pdf(os.path.join(materials, name), [
            f"""曳引驱动乘客电梯监督检验报告

报告编号：TJ2024000713
设备代码：31103209202400000713
使用单位名称：{v['buyer']}
检验结论：合格
批准：虚构检验员  日期：2024年9月24日""",
        ])


def case_handover_list() -> None:
    """
    虚构移交清单案 BV：材料里多一份扫描的移交清单，表里列着「电梯监督检验报告」「电梯安装合同」（#621）；其余材料同虚构扫描
    未约定管辖案AV（须先生成）。清单按首页标题归「未知」→ 不当成验收报告，台数出处不写「有报告数不出台数」、显示「正常」。
    """
    case, same_as = "虚构移交清单案BV", "虚构扫描未约定管辖案AV"
    materials = os.path.join(ROOT, case, "materials")
    shutil.copytree(os.path.join(ROOT, same_as, "materials"), materials, dirs_exist_ok=True)
    _scanned_pdf(os.path.join(materials, "无锡虚构广场项目移交单.pdf"), [(
        """虚构广场项目
电梯部件、资料移交清单

移交日期：2024年11月25日
移交单位（盖章）：日立电梯（中国）有限公司梧桐分公司
接收单位（盖章）：无锡虚构物业服务有限公司""",
        [
            ["序号", "部件、资料名称", "数量", "备注"],
            ["1", "特种设备使用标识", "2份", "原件"],
            ["2", "电梯监督检验报告", "2份", "原件"],
            ["3", "电梯安装合同", "1份", "复印件"],
            ["4", "机房钥匙", "2份", ""],
        ],
    )])


def case_main_contract_with_orders() -> None:
    """一份没有编号的扫描年度主合同加两张文字版订单，审批表的编号哪份都对不上（#635）→ 断点选「一份主合同加几张订单」：付款 / 违约 /
    争议 / 质保条款与签约日期取自主合同，主合同约定仲裁 → 仲裁申请书；主合同的全年暂定总价 900 万元、40 台不当本案的。漏传了第三张
    订单：两张订单合计 3 台、500,000 元，审批表 4 台、680,000 元，只提醒，金额仍按审批表。"""
    case = "虚构主合同订单案BW"
    materials = os.path.join(ROOT, case, "materials")
    os.makedirs(materials, exist_ok=True)
    buyer, seller = "南京虚构云栖置业有限公司", "日立电梯（中国）有限公司"
    site = "南京市江宁区虚构云栖路74号虚构云栖府"
    _approval(case, f"XX9000074{buyer}诉讼审批表.pdf", {
        "serial": "SS2099-000174", "title": f"XX9000074{buyer}虚构云栖府项目",
        "contract_no": "XX9000074", "branch_path": "集团/营销网络/梧桐分公司",
        "buyer": buyer, "contact": "虚构申", "contact_phone": "13800000074",
        "buyer_address": "南京市建邺区虚构路74号", "site": site,
        "contract_type": "买卖合同", "amount_label": "设备", "sign_date": "2024-03-15", "qty": "4", "qty_actual": "4",
        "total": "680,000.00", "paid": "476,000.00", "unpaid": "204,000.00",
        "gov_accept": "2024-11-22", "last_pay_date": "2024-07-05",
        "reason": "甲方分三张订单采购电梯4台，均已检验合格，付款条件已成就，甲方至今未支付剩余款项，多次催收未果。",
    })
    _scanned_pdf(os.path.join(materials, "虚构云栖2024年度电梯采购主合同.pdf"), [
        f"""2024年度电梯采购主合同

买方（甲方）：{buyer}
卖方（乙方）：{seller}

本合同为年度采购合同，具体项目、台数和金额以双方另行签订的订单为准。""",
        """第一条 采购范围
1.1 甲方在2024年度内向乙方采购电梯，全年暂定40台，每个项目由双方另签订单。
1.2 订单未约定的商务条件，按本合同执行。

第二条 合同价款
2.1 本合同全年暂定总价为人民币9,000,000元（大写：玖佰万元整），含税，最终以各订单金额之和为准。""",
        """第三条 付款方式
3.1 每张订单签订后，发货前10个日历日内，甲方支付该订单合同总价的70%。
3.2 该订单的电梯经特种设备检验机构检验合格后15个日历日内，甲方支付该订单合同总价的30%。""",
        """第四条 交货与安装
4.1 乙方按订单约定的地点交货，运输费用由乙方承担。
4.2 甲方应在到货后3个日历日内组织开箱验收，逾期未验收的视为验收合格。""",
        """第五条 质量保证
5.1 质保期为电梯经特种设备检验机构检验合格之日起24个月。

第六条 违约责任
6.1 甲方逾期付款的，每逾期一日，按应付未付款的万分之三向乙方支付违约金。""",
        """第七条 保密
7.1 任何一方不得向第三方披露本合同的价格和技术资料，法律另有规定的除外。
7.2 本条在合同终止后两年内继续有效。""",
        f"""第八条 争议解决
因本合同及各订单引起的争议，双方应协商解决；协商不成的，提交南京仲裁委员会仲裁。
（以下无正文）

甲方（盖章）：{buyer}
乙方（盖章）：{seller}
签订日期：2024年3月15日""",
    ])
    for n, (qty, price, total, spec) in enumerate([(2, "160,000.00", "320,000.00", "HGE 乘客电梯 1050kg"),
                                                   (1, "180,000.00", "180,000.00", "HGE 无障碍电梯 1050kg")], 1):
        _text_pdf(os.path.join(materials, f"虚构云栖府项目电梯采购合同订单{n}.pdf"), [f"""电梯采购合同订单

订单编号：DD2024-0{n}
项目名称：虚构云栖府项目
交货地点：{site}

序号  名称及规格  数量  单价（元）  金额（元）
1  {spec}  {qty}台  {price}  {total}
合计  {qty}台  人民币{total}元（含税）

本订单的付款方式、违约责任、争议解决等商务条件与主合同一致。

甲方（盖章）：{buyer}
乙方（盖章）：{seller}"""])
    for n in range(1, 5):
        _report(case, f"电梯监督检验报告{n}.pdf", {
            "report_no": f"SDTS2024000174{n}", "user": buyer, "installer": seller, "site": site, "model": "HGE-1050-CO105",
            "device_code": f"3110320120240000074{n}", "inspect_date": "2024年11月20日", "approve_date": "2024年11月22日",
        })


def _registry_pdf(case: str, buyer: str, seat: str) -> None:
    """被告的企查查查询结果（文字版）：有了它才推得出被告住所地法院。"""
    _text_pdf(os.path.join(ROOT, case, "materials", "被告企查查信息.pdf"), [
        f"""企查查 企业信息
{buyer}
登记状态
存续
法定代表人
虚构戊
住所
{seat}""",
    ])


def case_other_matters_by_strategic() -> None:
    """主合同自己约定了起诉，同一条又写「其他事项按战略合同执行」，战略合同也上传了、约定仲裁（#554）→ 按主合同写民事
    起诉状、被告住所地法院，主合同的争议条款不清空，不取战略合同的仲裁机构。"""
    case, buyer, seat = "虚构其他事项转引案BX", "镇江虚构置业有限公司", "镇江市润州区虚构大道73号"
    _sales_case(
        case, "73", buyer, "京口区", "镇江市", "虚构湾", "虚构申",
        {"buyer_address": seat, "sign_iso": "2024-03-05", "sign_cn": "2024年3月5日",
         "accept_iso": "2024-09-12", "accept_cn": "2024年9月12日", "inspect_cn": "2024年9月5日", "last_pay": "2024-10-08"},
        {"total": "280,000.00", "paid": "252,000.00", "unpaid": "28,000.00"},
        _BREACH_PENALTY,
        "因本合同引起的争议，双方协商解决；协商不成的，向甲方所在地起诉；其他事项按战略合同执行。",
    )
    _registry_pdf(case, buyer, seat)
    _text_pdf(os.path.join(ROOT, case, "materials", "镇江虚构集团电梯采购战略合同.pdf"), [
        """电梯采购战略合同

甲方：镇江虚构集团有限公司（含其下属项目公司）
乙方：日立电梯（中国）有限公司

第一条 合作范围
甲方及其下属项目公司在合作期内采购电梯，按本合同约定的条件与乙方签订具体合同。

第二条 配合事项
乙方应配合甲方各项目公司办理进场、交接手续。

第九条 争议解决
因本合同及各项目具体合同引起的争议，提交镇江虚构仲裁委员会仲裁。仲裁裁决是终局的。

第十条 其他
本合同有效期三年，自双方盖章之日起生效。""",
    ])


def case_strategic_supplement_scanned_first() -> None:
    """战略合作合同原文与补充协议都是扫描件、文件名只有「扫描1」「扫描2」，补充协议排在前面（#375）：主合同（文字版）争议
    转引战略合同 → 读完补充协议接着读原文，以原文第10条为准，位置写「第十五条及战略合同第10条」。"""
    case, buyer = "虚构补充协议在前案BY", "扬州虚构城建有限公司"
    _sales_case(
        case, "75", buyer, "邗江区", "扬州市", "虚构汀", "虚构酉",
        {"buyer_address": "扬州市广陵区虚构路75号", "sign_iso": "2024-04-18", "sign_cn": "2024年4月18日",
         "accept_iso": "2024-10-22", "accept_cn": "2024年10月22日", "inspect_cn": "2024年10月15日", "last_pay": "2024-11-08"},
        {"total": "320,000.00", "paid": "288,000.00", "unpaid": "32,000.00"},
        _BREACH_PENALTY, "本合同争议的解决按“战略合同”内相关条款执行。",
    )
    _scanned_pdf(os.path.join(ROOT, case, "materials", "扫描1.pdf"), [
        """扬州虚构集团电梯战略合作协议补充协议（二）

甲方：扬州虚构集团有限公司
乙方：日立电梯（中国）有限公司

第一条 合作期限
原战略合作合同有效期延长至2026年12月31日。

第三条 争议解决
因本协议产生的争议由双方友好协商解决；协商不成的，提交扬州虚构仲裁委员会仲裁。

第四条 其他
本补充协议未约定事项，仍按原战略合作合同执行。""",
    ])
    _scanned_pdf(os.path.join(ROOT, case, "materials", "扫描2.pdf"), [
        """扬州虚构集团电梯战略合作合同

甲方：扬州虚构集团有限公司
乙方：日立电梯（中国）有限公司

1 合作范围
甲方下属各项目公司向乙方采购电梯设备，具体以各项目采购合同为准。

9 文件解释顺序
本合同及其附件均为合同的组成部分，内容不一致时以本合同条款为准。

10 争议
凡因执行本合同及各项目采购合同所发生的一切争议，双方应通过友好协商解决；协商不能达成一致的，应提交扬州虚构仲裁委员会仲裁。仲裁裁决是终局的，对双方均有约束力。

11 其他
本合同自双方盖章之日起生效。""",
    ])


def case_payment_in_both_contracts() -> None:
    """主合同与战略合同（都是文字版）都写了付款条款、内容不同（#285）→ 付款条款取自主合同第五条。两份的违约条款也不同，
    同样取主合同的；主合同没写质保期，用战略合同的。**LLM 缓存是人为改过的**，见该案 NOTES.md。"""
    case, buyer = "虚构两份都有付款案BZ", "泰州虚构城建有限公司"
    _sales_case(
        case, "76", buyer, "海陵区", "泰州市", "虚构澜", "虚构戌",
        {"buyer_address": "泰州市高港区虚构路76号", "sign_iso": "2024-05-16", "sign_cn": "2024年5月16日",
         "accept_iso": "2024-11-20", "accept_cn": "2024年11月20日", "inspect_cn": "2024年11月13日", "last_pay": "2024-12-06"},
        {"total": "360,000.00", "paid": "324,000.00", "unpaid": "36,000.00"},
        _BREACH_PENALTY, "因本合同引起的争议，双方协商解决；协商不成的，向工程所在地人民法院提起诉讼。",
    )
    _text_pdf(os.path.join(ROOT, case, "materials", "泰州虚构集团电梯采购战略合同.pdf"), [
        """电梯采购战略合同

甲方：泰州虚构集团有限公司（含其下属项目公司）
乙方：日立电梯（中国）有限公司

第一条 合作范围
甲方及其下属项目公司在合作期内采购电梯，按本合同约定的条件与乙方签订具体合同。

第三条 付款方式
3.1 各项目具体合同签订后15日内，甲方支付合同总价的20%作为预付款。
3.2 电梯到货验收合格后30日内，甲方支付至合同总价的70%。
3.3 电梯经政府验收合格后60日内，甲方支付至合同总价的100%。

第六条 质保期
电梯质保期为自政府验收合格之日起24个月。

第七条 违约责任
甲方逾期付款的，应按应付未付款的每日万分之一向乙方支付违约金。

第十条 其他
本合同有效期三年，自双方盖章之日起生效。""",
    ])


if __name__ == "__main__":
    case_install_scanned()
    case_sales_arbitration()
    case_install_vge()
    case_lump_sum_penalty()
    case_unread_page()
    case_mixed_breach_clause()
    case_period_payment()
    case_strategic_not_uploaded()
    case_stop_after_first_batch()
    case_retention_not_due()
    case_integrated_contract()
    case_amount_reminders()
    case_sealed_sign_date()
    case_payment_sections()
    case_toc_guided()
    case_toc_breach_not_agreed()
    case_no_dispute_clause()
    case_sign_stamp_misread()
    case_concatenated_item_no()
    case_strategic_original_and_supplement()
    case_unrecognized_rate()
    case_unpicked_litigation_or_arbitration()
    case_mixed_interest_penalty_cap()
    case_dispute_pick_after_list()
    case_penalty_named_with_interest_basis()
    case_dispute_checked_option()
    case_dispute_colon_only()
    case_dispute_either_unlisted()
    case_dispute_letter_options()
    case_dispute_space_blank()
    case_appendix_branch_arbitration()
    case_appendix_not_uploaded()
    case_strategic_no_clause_numbers()
    case_scan_layer_misread()
    case_filename_scan_words()
    case_uncoded_acceptance_report()
    case_lawyer_confirmed_qty_no_report()
    case_contract_address_not_registry()
    case_uncountable_text_reports()
    case_digits_not_anchored()
    case_registry_prefix_and_other_company()
    case_amount_inside_account()
    case_weekly_penalty_rate()
    case_amount_with_decimals()
    case_biweekly_penalty_rate()
    case_daily_accrual_penalty_rate()
    case_scanned_no_dispute_clause()
    case_signature_watermark()
    case_clause_quoted_in_approval()
    case_site_in_function_zone()
    case_province_without_sheng()
    case_wrapped_party_name()
    case_seal_page_after_cover()
    case_split_day_date()
    case_two_scanned_contracts()
    case_page_ocr_failed()
    case_page_barely_recognized()
    case_split_warranty_months()
    case_year_and_month_warranty()
    case_hundred_months_warranty()
    case_dispute_as_main_contract()
    case_credit_code_last_digits()
    case_lawyer_left_qty_blank()
    case_only_plaintiff_penalty()
    case_blank_page_in_scan()
    case_pleading_among_materials()
    case_spaced_report_numbers()
    case_merged_report_scan()
    case_variation_quote_settlement()
    case_report_ids_away_from_labels()
    case_text_and_scan_of_same_report()
    case_handover_list()
    case_main_contract_with_orders()
    case_other_matters_by_strategic()
    case_strategic_supplement_scanned_first()
    case_payment_in_both_contracts()
    print("已生成：", ", ".join(sorted(n for n in os.listdir(ROOT) if not n.startswith(("_", ".")) and os.path.isdir(os.path.join(ROOT, n)))))
