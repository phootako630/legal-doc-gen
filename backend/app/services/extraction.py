# 抽取流程的框架无关纯 helper：拼装文本 / OCR 标记 / 校验结论渲染
#
# 供 v1 的 routers/extract.py 与 v2 的 agent/nodes.py 共用，避免重复实现。
from __future__ import annotations

import os
import re
import unicodedata
from collections.abc import Sequence
from typing import Any, Literal

from app.services.acceptance_report import (
    count_distinct_reports,
    has_report_label,
    latest_approved_date,
)
from app.services.anchoring import field_value_kind, literal_hits
from app.services.cn_numerals import CN_NUMERAL_CHARS
from app.services.confidence import ConfidenceSignals, compute_confidence
from app.services.doc_search import (
    STRATEGIC_DISPUTE_REF_RE,
    dispute_source,
    refers_to_strategic,
)
from app.services.doc_types import UNREAD_TYPE
from app.services.lawyer_source import is_lawyer_confirmed
from app.services.ocr_source import has_ocr_mark
from app.services.provenance import (
    Provenance,
    _src_filename,
    cited_spots,
    replace_src_page,
    resolve_provenance,
    src_page,
)
from app.services.text_report_ids import ReportGap, read_text_reports
from app.services.validators import (
    DATE_PATTERN,
    date_from_match,
    parse_amount,
    parse_date,
)


def build_combined_text(files: list[dict]) -> str:
    """拼装带文件名/类型/OCR标记的文本块，给模型结构化的出处依据。

    每个 file 需含 filename / identified_type / is_scanned / text 字段。
    """
    blocks: list[str] = []
    for f in files:
        name = f.get("filename", "未知文件")
        dtype = f.get("identified_type", "未知")
        body = f.get("text") or ""
        if f.get("is_scanned"):
            if body.strip():
                tag = "（本文件为 OCR 扫描识别，文字可能存在误差）"
            else:
                # 扫描件尚未 OCR（按需 OCR 延后到 agent 阶段）：给占位文案，
                # 让清点/抽取知道该文件存在但暂无正文，不要误判为空文件
                tag = "（扫描件，暂未 OCR，正文将在需要时按需识别）"
                body = "[扫描件正文暂未识别]"
        else:
            tag = ""
        blocks.append(f"【文件：{name}｜{dtype}】{tag}\n{body}")
    return "\n\n---\n\n".join(blocks)


def mark_ocr_fields(data: Any, scanned_filenames: set[str]) -> None:
    """
    递归遍历 extracted_fields，若某字段的 src 引用了扫描件文件名，
    代码层面确保 src 中带有 OCR 标记——不依赖模型是否记得主动声明，
    因为前端/渲染是靠 src 文本里的"OCR"/"扫描"关键词判定待核实状态的。
    已有标记只认《文件名》之外的「OCR」（ocr_source.has_ocr_mark）：扫描件文件名本身带「(OCR)」时照样补（#205）；
    出处只写了「扫描」的也照样补，同改动前（#211 评审）。
    """
    if not scanned_filenames:
        return
    if isinstance(data, dict):
        if "value" in data and "src" in data and isinstance(data.get("src"), str):
            src = data["src"]
            if src and not has_ocr_mark(src) and any(fn in src for fn in scanned_filenames):
                data["src"] = f"{src}（OCR识别，请核实）"
            return
        for v in data.values():
            mark_ocr_fields(v, scanned_filenames)
    elif isinstance(data, list):
        for item in data:
            mark_ocr_fields(item, scanned_filenames)


# 代码数出来的台数（验收报告设备代码 / 报告编号、合同 VGE 型号）出处末尾的标记：值不是从原文摘的，
# 原文里没有「共 N 台」可核对，回原文锚定时不按「原文未找到」标，出处保留计数说明（enrich_provenance）
CODE_COUNT_MARK = "（代码计数）"
# 台数出处末尾的提醒：台数照旧，出处带「待核实」，审核页标待核实、起诉状台数标「⚠️ 待核实」（宁缺勿造）。
# 前面接哪几份、差多少，以及原因：有报告没认出设备代码（#209、#611）；有报告什么标识都没认出，或几份报告认出的编号相同
# （#611）。可能多算的（离开标签找到的编号像是合同号，#611）不写原因，结尾换成 _COUNT_EXCESS
UNCODED_REPORT_REASON = "有报告没认出设备代码"
UNNUMBERED_REPORT_REASON = "有报告没认出编号"
_COUNT_INCOMPLETE = "，台数可能不全，待核实"
_COUNT_EXCESS = "，台数可能偏多，待核实"
# 扫描件只凭报告编号当成重复、编号又停在年份时，附在「不重复计数」后面（acceptance_report.doubtful_duplicates）
DOUBTFUL_DUPLICATE_NOTE = f"；编号只读到年份，可能不是同一份{_COUNT_INCOMPLETE}"
# 有验收报告但代码数不出台数（设备代码、报告编号都没认出）时附在台数出处里：文字版报告（apply_acceptance_count）
# 与扫描报告汇总（nodes._merge_acceptance_qty）同一措辞，标待核实（宁缺勿造）。与扫描报告没读全的原因
# 并成一句时只取原因 UNCOUNTED_REPORT_REASON，整段只留一个「可能不全，待核实」（incomplete_tail）
UNCOUNTED_REPORT_REASON = "有报告数不出台数"


def incomplete_tail(missed: str = "", uncounted: bool = False) -> str:
    """
    验收日期 / 台数出处里的「；……，可能不全，待核实」：扫描报告没读全的说明 missed 与「有报告数不出台数」
    （uncounted）并成一句，只留一个「可能不全，待核实」；都没有为空串。
    """
    why = [w for w in (missed, UNCOUNTED_REPORT_REASON if uncounted else "") if w]
    return f"；{'；'.join(why)}，可能不全，待核实" if why else ""


UNCOUNTED_REPORT_HINT = incomplete_tail(uncounted=True).removeprefix("；")


def pop_uncounted_hint(fields: dict, key: str) -> bool:
    """
    出处里已有文字版报告数不出台数的提醒（apply_acceptance_count）时去掉它并返回 True，
    由调用方把原因并进自己的说明：同一出处不连写两段「可能不全，待核实」。
    """
    node = fields.get(key)
    src = str(node.get("src") or "") if isinstance(node, dict) else ""
    if UNCOUNTED_REPORT_HINT not in src:
        return False
    fields[key] = {
        **node, "src": src.replace(f"；{UNCOUNTED_REPORT_HINT}", "").replace(UNCOUNTED_REPORT_HINT, ""),
    }
    return True


def unread_scan_note(reasons: list[str], uncounted: bool) -> str:
    """
    扫描验收报告一页都没读到时追加在验收日期 / 台数出处里的说明，reasons 是没读到的原因（页数上限、识别服务暂时
    不可用、上传材料取不到；识别失败为空）。出处里原有「有报告数不出台数」（uncounted）时把它放在括号外另成一条：
    括号里只写扫描报告没读到的原因，说的是文字版报告的那条不混进去；整段只留一个「待核实」。
    """
    if uncounted:
        why = f"（{'；'.join(reasons)}）" if reasons else ""
        return f"扫描验收报告未识别{why}{incomplete_tail(uncounted=True)}"
    why = f"{'；'.join(reasons)}，" if reasons else ""
    return f"扫描验收报告未识别（{why}可能不全），待核实"


def report_gap_note(gaps: Sequence[ReportGap], *, parenthesized: bool = False) -> str:
    """
    提醒律师哪几份报告的台数可能不对：点名文件、写出依据，再写原因，以「台数可能不全，待核实」结尾；
    只有可能多算的（ReportGap 两种原因都不占）时没有原因，以「台数可能偏多，待核实」结尾；
    gaps（read_text_reports 算好的）为空返回空串。两种原因（怎么判断见 text_report_ids）并成一句，只写一个「待核实」：
    - 有报告没认出设备代码：按设备代码计数时报告编号多于设备代码等（#209）；按报告编号计数时编号不同的报告印着同一个
      设备代码（#611）；
    - 有报告的设备代码、报告编号都没认出，或几份报告认出的编号相同（#611）。

    parenthesized：把提示括在汇总出处里对应那一项后面用（nodes._count_acceptance 汇总文字版报告与
    扫描报告时只取台数、不整句拼 count_acceptance_units 的出处，不另附就丢了），有提示时加全角括号。
    """
    if not gaps:
        return ""
    flagged = "；".join(f"《{g.filename}》{g.detail}" for g in gaps)
    reasons = [
        *([UNCODED_REPORT_REASON] if any(g.without_code for g in gaps) else []),
        *([UNNUMBERED_REPORT_REASON] if any(g.without_any for g in gaps) else []),
    ]
    note = f"{flagged}，{'、'.join(reasons)}{_COUNT_INCOMPLETE}" if reasons else f"{flagged}{_COUNT_EXCESS}"
    return f"（{note}）" if parenthesized else note


def single_incomplete_note(src: str) -> str:
    """
    台数出处里有几处「可能不全，待核实」时只留最后一处，前面 report_gap_note 等写的只留原因；
    与「可能偏多，待核实」并存时去掉后者，可能多算的依据仍在。
    """
    if "可能不全" in src:
        src = src.replace(_COUNT_EXCESS, "")
    times = src.count(_COUNT_INCOMPLETE)
    if "可能不全" not in src.replace(_COUNT_INCOMPLETE, ""):
        times -= 1
    return src.replace(_COUNT_INCOMPLETE, "", times) if times > 0 else src


def count_acceptance_units(files: list[dict]) -> tuple[int, str] | None:
    """
    数验收报告覆盖的电梯台数（确定性代码；验收口径：每台电梯一份监督检验报告，台数按不同设备代码计数，取不到再按报告编号计数）。
    文本里只要有设备代码就只按设备代码数，台数不取报告编号数；有报告没认出标识时台数照旧，出处末尾附提醒（report_gap_note）。
    怎么取标识见 text_report_ids；与扫描报告一起汇总时用同样的标识去重，见 nodes._count_acceptance。
    返回 (台数, 出处说明)；都取不到返回 None。
    """
    reports = [
        f for f in files if f.get("identified_type") == "验收报告" and f.get("text")
    ]
    read = read_text_reports(reports)
    if not read.ids:
        return None
    names = "、".join(f"《{f.get('filename', '验收报告')}》" for f in reports)
    qty = sum(count_distinct_reports([read.ids]))
    kind = "设备代码" if read.by_code else "报告编号"
    src = f"{names}按{kind}计数：共 {qty} 个不同{kind}{CODE_COUNT_MARK}"
    note = report_gap_note(read.gaps)
    return qty, src + (f"；{note}" if note else "")


def own_filename(f: dict) -> str:
    """能说明这份材料是什么的文件名。从合并文件拆出的（带 origin）沿用整案的名字，说明不了，返回空串。"""
    return "" if f.get("origin") else str(f.get("filename") or "")


def src_with_piece_types(src: object, files: Sequence[dict]) -> str:
    """
    按出处文字判断字段取自哪类材料时用：把拆出材料的文件名换成律师确认的类型（「《审批表》第1页」），单独上传的
    文件名不动。合并文件名常写着「审批表、合同、检验报告」或只写「案件材料」，照原文匹配两头都会判错。
    """
    text = str(src or "")
    pieces = [f for f in files if f.get("origin")]
    # 长的先换：「材料(原1页).pdf」是「案件材料(原1页).pdf」的后半截
    for f in sorted(pieces, key=lambda f: len(f["filename"]), reverse=True):
        text = text.replace(f["filename"], f.get("identified_type") or "未知")
    # 模型漏写「(原2-3页)」的说不清是哪一份：去掉。连书名号一起匹配，不碰名字相近的单独材料
    for merged in {f["origin"]["filename"] for f in pieces}:
        text = text.replace(f"《{merged}》", "")
    return text


# 拆出的材料里认不出出处写的是哪一份：没法判断是不是取自合同，值保留、交律师核对
UNCLEAR_PIECE_NOTE = "来源没写清是哪一份材料，待核实"
# 改用词之前的写法：升级时停在抽取之后的案件，checkpoint 里存的是这句，仍要认得，否则「待核实」会丢
_OLD_UNCLEAR_PIECE_NOTE = "出处没写清是哪一份材料，待核实"
# 合同当事人的名称不能从合同里证实（`_resolve_party`）：随后被清空时也留着这句，原告、被告名称改按别的依据写时
# 据此标待核实（`derived_fields`），不悄悄换掉
PARTY_UNCONFIRMED_NOTE = "合同的甲方 / 乙方处没核对到这个名称，待核实"


def _cites_unclear_piece(src: str, files: Sequence[dict]) -> bool:
    """
    有拆出的材料，而出处里没有任何一份材料的完整文件名（漏了 .pdf、括号成了全角、只写合并文件名等）。
    后面带「｜类型」的算写清；单独上传的漏写扩展名也算，它的文件名就是自己的名字，照旧按文件名判断。
    从「《」起比：单独的「合同.pdf」不能命中「《审批表、合同.pdf》」。
    """
    if not any(f.get("origin") for f in files):
        return False
    singles = [os.path.splitext(f["filename"])[0] for f in files if not f.get("origin")]
    cited = [f"《{f['filename']}" for f in files] + [f"《{stem}》" for stem in singles]
    return not any(name in src for name in cited)


def mark_supplement_agreements(fields: dict, files: list[dict]) -> None:
    """
    上传材料里有补充协议时记下文件名（确认单（五）第 8 题）：起诉状据此加一句
    「后双方签订补充协议，确认合同总价变更为…」，并提醒律师核对。补充协议本身不 OCR。
    """
    names = [f.get("filename", "") for f in files if f.get("identified_type") == "补充协议"]
    if names:
        fields["supplement_agreement"] = {
            "value": "、".join(f"《{n}》" for n in names),
            "src": "上传材料中识别到补充协议（按文件名 / 标题），请律师核对其内容",
        }


# 旧版 KA 审批表（合同类型「买卖附带安装合同」）一张表同时列买卖、安装两份合同的金额（律师新案例第二批，PR #80）
_AMT = r"\*?([\d,]+(?:\.\d+)?)"
_DUAL_SECTION_RE = {
    "买卖": re.compile(f"买卖合同总额{_AMT}已付款金额{_AMT}未付款金额{_AMT}(.*?)(?=安装合同总额|其他情况|$)"),
    "安装": re.compile(f"安装合同总额{_AMT}已付款金额{_AMT}未付款金额{_AMT}(.*?)(?=买卖合同总额|其他情况|$)"),
}
_SECTION_RETENTION_RE = re.compile(r"质保金([\d,]+(?:\.\d+)?)元")
_SALE_TITLE_RE = re.compile(r"供货|买卖|设备|采购|购销")


def _case_contract_kind(files: list[dict]) -> str | None:
    """
    本案合同是买卖还是安装：文件名与正文标题一起看（从合并文件拆出的不看文件名），只出现一类字样才判；两类都有（「电梯设备安装合同」
    「设计、供应及安装」）或都没有、合同不止一份时返回 None，不动审批表金额（#80 评审）。
    """
    contracts = [f for f in files if f.get("identified_type") == "合同"]
    if len(contracts) != 1:
        return None
    f = contracts[0]
    title = f"{own_filename(f)}{(f.get('text') or '')[:60]}"
    sale, install = bool(_SALE_TITLE_RE.search(title)), "安装" in title
    if sale == install:
        return None
    return "买卖" if sale else "安装"


# 「未付款总金额」：标签后可带「（元）」、冒号、币种符号；金额可带「万」（「6.44万元」）
# 单位可写在表头（「未付款总金额（万元）：6.44」）或数字后（「6.44万元」），两处都参与换算
_UNPAID_TOTAL_RE = re.compile(
    r"未付款总金额(?:[（(](?:人民币)?(?P<head_wan>万)?元[）)])?[:：]?(?:¥|￥|RMB|人民币)?"
    r"(?P<num>\d[\d,，]*(?:\.\d+)?)(?P<tail_wan>万)?"
)


def _unpaid_total_in(text: str) -> float | None:
    m = _UNPAID_TOTAL_RE.search(re.sub(r"[\s|｜*]", "", text or ""))
    if not m:
        return None
    amount = parse_amount(m.group("num"))
    if amount is None:
        return None
    return round(amount * 10000, 2) if (m.group("head_wan") or m.group("tail_wan")) else amount


def approval_unpaid_total(files: list[dict], unpaid_node: object = None) -> tuple[float, str] | None:
    """
    审批表「未付款总金额」（代码从原文读，不经模型）及出处（《文件》第N页）。文字版取各页 / text，
    扫描版取 OCR 各页；表格线、加粗符号、空白去掉后匹配。多份审批表时按本案未付金额（unpaid_node）
    出处里的文件名选对应那份；对应不上时不取（不按上传顺序猜，#171 评审）。
    """
    approvals = [f for f in files if f.get("identified_type") == "审批表"]
    if len(approvals) > 1:
        node = unpaid_node if isinstance(unpaid_node, dict) else {}
        source, src = node.get("source_file"), str(node.get("src") or "")
        approvals = [
            f for f in approvals
            if (source and f.get("filename") == source) or (not source and f"《{f.get('filename')}》" in src)
        ]
        if len(approvals) != 1:
            return None
    for f in approvals:
        name = f.get("filename", "审批表")
        for page in f.get("pages") or []:
            amount = _unpaid_total_in(str(page.get("text") or ""))
            if amount is not None:
                return amount, f"《{name}》第{page.get('page')}页「未付款总金额」"
        amount = _unpaid_total_in(f.get("text") or "")
        if amount is not None:
            return amount, f"《{name}》「未付款总金额」"
    return None


# 审批表「签约时间」栏（「签约时间* 2020-08-03」「签约时间\n2020-08-03」）
_APPROVAL_SIGN_RE = re.compile(r"签约时间[*＊:：\s|]*" + DATE_PATTERN)


def approval_sign_date(files: list[dict]) -> tuple[str, str] | None:
    """
    审批表「签约时间」（代码从原文读，不经模型）→ (「2020-08-03」, 出处)。只有一份审批表时才取：
    多份时对应不上本案合同，不猜。
    """
    approvals = [f for f in files if f.get("identified_type") == "审批表"]
    if len(approvals) != 1:
        return None
    f = approvals[0]
    name = f.get("filename", "审批表")
    for page in [*(f.get("pages") or []), {"page": None, "text": f.get("text") or ""}]:
        m = _APPROVAL_SIGN_RE.search(str(page.get("text") or ""))
        ymd = date_from_match(m) if m else None
        if ymd:
            where = f"第{page['page']}页" if page.get("page") else ""
            return "{:04d}-{:02d}-{:02d}".format(*ymd), f"《{name}》{where}「签约时间」"
    return None


def apply_dual_contract_amounts(fields: dict, files: list[dict]) -> None:
    """
    审批表同时列了买卖、安装两份合同时，按本案合同取对应一栏的合同总额 / 已付 / 未付 / 未付质保金，
    合同类型改为本案的那一种（LLM 会把两栏加总，或都取买卖栏）。判断不了本案是哪份合同时不动，留给律师。
    """
    approval = next(
        (f for f in files if f.get("identified_type") == "审批表"
         and "买卖合同总额" in re.sub(r"\s+", "", f.get("text") or "")
         and "安装合同总额" in re.sub(r"\s+", "", f.get("text") or "")),
        None,
    )
    kind = _case_contract_kind(files) if approval else None
    if not approval or not kind:
        return
    m = _DUAL_SECTION_RE[kind].search(re.sub(r"\s+", "", approval["text"]))
    if not m:
        return
    name = approval.get("filename", "审批表")
    # 扫描审批表 OCR 出来的金额仍须带待核实标记：审核页与起诉状按 src 判断状态（#80 评审）
    ocr = "（OCR识别，请核实）" if approval.get("is_scanned") else ""
    channel = {"channel": "ocr"} if ocr else {}
    note = f"《{name}》{kind}合同栏（审批表同时列买卖、安装两份合同，按本案{kind}合同取）"
    for key, raw in zip(("total_amount", "paid_amount", "unpaid_amount"), m.groups()[:3]):
        value = parse_amount(raw)
        if value is not None:
            fields[key] = {"value": value, "src": note + ocr, **channel}
    retention = _SECTION_RETENTION_RE.search(m.group(4))
    amount = parse_amount(retention.group(1)) if retention else None
    if amount is not None:
        fields["retention_unpaid_amount"] = {
            "value": amount, "src": f"{note}未付款项构成-质保金{ocr}", **channel
        }
    else:
        # 本栏没写质保金：不能沿用另一栏的值，也不凭空记 0，交律师核实（#80 评审）
        fields["retention_unpaid_amount"] = {
            "value": None, "src": f"{note}未列质保金，请律师核实"
        }
    fields["contract_type"] = {
        "value": f"{kind}合同",
        "src": f"《{name}》合同类型「买卖附带安装合同」，本案为{kind}合同{ocr}",
        **channel,
    }


# 一体化合同的价格表（确认单（六）第 6 题，#140）：表头「设备…总价 / 安装…总价」之后的第一行「小计」
_PRICE_HEAD_RE = re.compile(r"(设备|安装)[^|\n]{0,4}总价")
_SUBTOTAL_RE = re.compile(r"小\s*计")
_GRAND_TOTAL_RE = re.compile(r"总\s*计|合\s*计")
_ROW_BREAK_RE = re.compile(r"序\s*号|小\s*计|总\s*计|合\s*计")
_ROW_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
INTEGRATED_KEYS = ("contract_equipment_amount", "contract_install_amount")


def _row_amount(lines: list[str], i: int, start: int) -> float | None:
    """
    「小计 / 总计」一行的含税总价：取行内能由另两个数相加得到的数（含税总价 = 不含税 + 税额），
    没有这样的数取最大的。表格识别成每格一行时往下最多读 8 行，遇到下一行表头 / 小计为止。
    """
    nums = [parse_amount(n) for n in _ROW_NUM_RE.findall(lines[i][start:])]
    if len(nums) < 2:  # 一行里不够：每格一行
        for line in lines[i + 1 : i + 9]:
            if _ROW_BREAK_RE.search(line) or _PRICE_HEAD_RE.search(line):
                break
            nums += [parse_amount(n) for n in _ROW_NUM_RE.findall(line)]
    nums = [n for n in nums if n]
    for x in nums:
        if any(abs(a + b - x) <= 0.01 for j, a in enumerate(nums) for b in nums[j + 1 :] if a != x and b != x):
            return x
    return max(nums) if nums else None


def _table_unit(lines: list[str], i: int) -> float | None:
    """价格表金额单位：看表头这一行及上面 3 行，「万元」→ 10000，「元」→ 1，都没写 → None（单位不明）。"""
    near = "".join(lines[max(i - 3, 0) : i + 1])
    if "万元" in near:
        return 10000
    return 1 if "元" in near else None


def find_integrated_prices(f: dict) -> dict[str, tuple[float | None, int | None]]:
    """
    合同价格表里的设备款小计、安装款小计与总计：{"设备" / "安装" / "总计": (金额（元）, 页码)}。
    金额按表头单位换算成元（「万元」× 10000，#145 评审）；单位不明时金额为 None。
    总计沿用最后一张表的单位，所在行自带「元 / 万元」时以该行为准。
    """
    pages = f.get("pages") or [{"page": None, "text": f.get("text") or ""}]
    found: dict[str, tuple[float | None, int | None]] = {}
    kind, unit = None, None
    for pg in pages:
        lines = (pg.get("text") or "").replace("|", " ").splitlines()
        for i, line in enumerate(lines):
            head = _PRICE_HEAD_RE.findall(line)
            if head:
                kind, unit = head[-1], _table_unit(lines, i)
                continue
            m = _SUBTOTAL_RE.search(line)
            if m and kind and kind not in found:
                amount = _row_amount(lines, i, m.end())
                if amount:
                    found[kind] = (amount * unit if unit else None, pg.get("page"))
                continue
            m = _GRAND_TOTAL_RE.search(line)
            if m and "设备" in found and "安装" in found and "总计" not in found:
                amount = _row_amount(lines, i, m.end())
                row_unit = 10000 if "万元" in line else (1 if "元" in line else unit)
                if amount:
                    found["总计"] = (amount * row_unit if row_unit else None, pg.get("page"))
    return found


def _is_integrated(fields: dict, files: list[dict]) -> bool:
    """一体化合同：审批表全文（合同类型栏常在后面）、合同文件名 / 开头或合同类型字段写着「一体化」。"""
    if "一体化" in str((fields.get("contract_type") or {}).get("value") or ""):
        return True
    return any(
        ("一体化" in f"{own_filename(f)}{f.get('text') or ''}" if f.get("identified_type") == "审批表"
         else "一体化" in f"{own_filename(f)}{(f.get('text') or '')[:200]}")
        for f in files
        if f.get("identified_type") in ("审批表", "合同")
    )


def apply_integrated_contract_amounts(fields: dict, files: list[dict]) -> None:
    """
    一体化合同（设备与安装签在同一份合同里）只诉安装款时，起诉状合同总价写全部总价并括注
    「设备款 + 安装款」（确认单（六）第 6 题，#140）：由代码从合同价格表读设备款、安装款小计，
    并核对两者之和等于表中总计。读到即记 contract_equipment_amount / contract_install_amount；
    是一体化合同却读不全或对不上时记下原因（设备款 value 为空），由派生字段退回只写安装款。
    律师改过的不动。
    """
    if any(is_lawyer_confirmed(fields.get(k)) for k in INTEGRATED_KEYS):
        return
    for f in files:
        if f.get("identified_type") != "合同":
            continue
        found = find_integrated_prices(f)
        if "设备" not in found or "安装" not in found:
            continue
        name = f.get("filename", "合同")
        ocr = "（OCR识别，请核实）" if f.get("is_scanned") else ""
        channel = {"channel": "ocr"} if ocr else {}
        (equip, ep), (install, ip) = found["设备"], found["安装"]
        grand = found.get("总计", (None, None))[0]
        # 不能把读到的两项小计直接写进起诉状的情形：单位不明、没有总计可核对、或对不上总计（#145 评审）
        problem = None
        if equip is None or install is None or ("总计" in found and grand is None):
            problem = "价格表金额单位（元 / 万元）不明"
        elif "总计" not in found:
            problem = "价格表未读到「总计」，设备款与安装款无法核对"
        elif abs(equip + install - grand) > 0.01:
            problem = f"价格表设备款小计 {equip:g} + 安装款小计 {install:g} 与总计 {grand:g} 不符"
        if problem:
            fields["contract_equipment_amount"] = {"value": None, "src": f"《{name}》{problem}，请律师核实"}
            fields.pop("contract_install_amount", None)
            return
        for key, amount, page, label in (
            ("contract_equipment_amount", equip, ep, "设备"),
            ("contract_install_amount", install, ip, "安装"),
        ):
            where = f"第{page}页" if page else ""
            fields[key] = {
                "value": amount, "src": f"《{name}》{where}价格表{label}总价「小计」{ocr}", **channel,
                **({"page": page} if page else {}),
            }
        return
    if _is_integrated(fields, files):
        fields["contract_equipment_amount"] = {
            "value": None, "src": "一体化合同，但合同价格表里的设备款 / 安装款小计未读到",
        }


def apply_acceptance_count(fields: dict, files: list[dict]) -> None:
    """
    用代码计数覆盖 LLM 给的验收口径台数。有带文字的验收报告却数不出来时保留 LLM 的值，出处注明
    UNCOUNTED_REPORT_HINT、标待核实，与扫描报告汇总时数不出台数的提醒一致；LLM 也没给台数时不另写
    （与 nodes._merge_acceptance_qty 一样：没有值的台数由派生规则写待补充）。
    """
    counted = count_acceptance_units(files)
    if counted is None:
        has_report = any(f.get("identified_type") == "验收报告" and f.get("text") for f in files)
        node = fields.get("elevator_qty_by_acceptance")
        if has_report and isinstance(node, dict) and node.get("value") not in (None, ""):
            src = str(node.get("src") or "")
            fields["elevator_qty_by_acceptance"] = {
                **node, "src": f"{src}；{UNCOUNTED_REPORT_HINT}" if src else UNCOUNTED_REPORT_HINT,
            }
        return
    qty, src = counted
    fields["elevator_qty_by_acceptance"] = {"value": qty, "src": src}


# 模型给的验收日期不是一个有效日期（「2024年9月31日」）时附在出处里
INVALID_DATE_NOTE = "不是有效日期，待核实"


def apply_acceptance_date(fields: dict, files: list[dict]) -> None:
    """
    文字版验收报告的最晚批准日期由代码在**全部**报告文件里取（律师规则：批准 / 盖章日期，多份取最晚一批，
    确认单第 10 题）：一个案件常是每台电梯一份 PDF，LLM 容易只看第一份。取「批准」后的日期见
    acceptance_report.latest_approved_date。读不到「批准」日期时保留 LLM 的值；扫描报告由
    report_ocr 节点按同一规则合并（nodes._merge_acceptance_date）。
    有的报告读出、有的没读出时，取到的可能不是最晚：值不变，出处注明没读出的份数、标待核实。按份判断，
    不按页（文字版报告的首页表格与批准日期常不在同一页）；是不是报告见 acceptance_report.has_report_label；
    扫描件不在这里算，由 report_ocr 补读后提醒。
    都没读出、保留的 LLM 值又不是有效日期（照抄断行的「2024年9月3 1日」，原文里找得到，回原文核对拦不住）时，
    值不变，出处注明 INVALID_DATE_NOTE。
    """
    best: tuple[tuple[int, int, int], str, str, int | None] | None = None
    undated = 0
    for f in files:
        # 部分扫描的报告（is_scanned 但有文字层）也用文字页取日期；纯扫描报告此时还没有 text（#79 评审）
        if f.get("identified_type") != "验收报告" or not f.get("text"):
            continue
        pages = f.get("pages") or [{"page": None, "text": f["text"]}]
        found = latest_approved_date(pages)
        if not found and not f.get("is_scanned") and has_report_label(pages):
            undated += 1
        ymd = parse_date(found[0]) if found else None
        if found and ymd and (best is None or ymd > best[0]):
            best = (ymd, found[0], f.get("filename", "验收报告"), found[1])
    if best is None:
        node = fields.get("acceptance_latest_date")
        if _has_value(fields, "acceptance_latest_date") and parse_date(node["value"]) is None:
            fields["acceptance_latest_date"] = {**node, "src": f"{node.get('src') or ''}；{INVALID_DATE_NOTE}"}
        return
    _, value, filename, page = best
    where = f"第{page}页" if page else ""
    note = f"；{undated} 份文字版报告未读出批准日期，可能不是最晚，待核实" if undated else ""
    fields["acceptance_latest_date"] = {
        "value": value,
        "src": f"《{filename}》{where}批准日期（代码取全部验收报告中最晚{note}）",
    }


# 律师规则（确认单第 5 题）：被告住址、法定代表人一律用工商登记信息，其他材料（审批表、合同、验收报告等）上的不用
_REGISTRY_ONLY_KEYS = ("defendant_address", "defendant_legal_rep")
_REGISTRY_ONLY_NOTE = "按律师规则：被告住址、法定代表人用工商登记信息（企查查、爱企查、启信宝等），请查询后填写"
# 工商登记材料的文件名关键词：工商查询平台的结果 / 截图（企查查、爱企查、启信宝；天眼查、国家企业信用信息公示系统），
# 营业执照，以及写明「工商登记 / 工商信息 / 工商查询 / 工商注册 / 工商档案 / 工商局 / 市场监督管理」的材料。
# 不用单独的「工商」：被告名称里的「工商贸」「工商业广场」、银行回单里的「工商银行」都不是登记信息。
# 天眼查、公示系统、营业执照算不算是开发口径，律师未明确，待确认单（十一）第 19 题
_REGISTRY_FILE_RE = re.compile(
    r"企查查|爱企查|启信宝|天眼查|企业信用信息|营业执照|工商(?:登记|信息|查询|注册|档案|局)|市场监督管理"
)
# 已知案卷类型（与 file_parser.DocType 除「未知」外一致，tests/test_rule_guards.py 校验两边没改岔）：
# 这些材料不是工商登记信息，文件名里带上述关键词也不算（如检验报告文件名里写了市场监督管理局）
_CASE_DOC_TYPES = frozenset({"审批表", "合同", "补充协议", "验收报告", "战略合同", UNREAD_TYPE})
_SUMMARY_MARK = "AI 归纳，待核实"
# 模型在付款条款归纳句末尾加的备注（「（合同扫描件暂未识别，其余付款节点待核实）」「（据审批表引述条款）」）：
# 归纳句会写进起诉状，备注移到出处（#366）。只认括注里明说没读到、引述了哪条或出自审批表的；单独出现「待核实」「引述」
# 「OCR」「扫描件」不算，「（工程量待核实后调整）」「（须经付款审批表确认）」是付款条件，保留。含「除外」，或以「支付」
# 「付款」「确认」结尾的（「（据付款审批表支付）」）也按付款条件保留；「请律师确认」仍算备注。分不清的宁可留在归纳句里
_SUMMARY_REMARK_RE = re.compile(
    r"[（(【](?![^（）()【】]*(?:除外|(?:支付|付款|(?<!律师)确认)[）)】]))((?:"
    r"[^（）()【】]*(?:(?:未|无法)能?(?:识别|读取|读到)|付款节点[^（）()【】]*待核实|引述[^（）()【】]*(?:条(?!件)|审批表)|审批表[^（）()【】]*引述)"
    r"|(?:[根依]?据|摘自|引自|来自|出自|取自|来源)[^（）()【】，,；;]*审批表"
    r")[^（）()【】]*)[）)】](?=[。.]?\s*$)"
)


def is_missing(fields: dict, key: str) -> bool:
    """字段是否缺失（value 为 None 或空串 / 空白串）：agent 节点与 clause_absence 共用。"""
    node = fields.get(key)
    val = node.get("value") if isinstance(node, dict) else node
    return val is None or (isinstance(val, str) and val.strip() == "")


def _has_value(fields: dict, key: str) -> bool:
    node = fields.get(key)
    return isinstance(node, dict) and node.get("value") not in (None, "")


# 合同编号（#125）：审批表标题紧挨合同号栏时，模型会把「AH1234567-某某项目」整段当合同号。
# 编号本身是「字母 + 数字」（位数不限），后面跟连字符 / 空格再接中文的，只保留编号作为起诉状用的值，
# 原抽取串保留在 raw_value，出处写明删掉了什么（证据原文保留，#129 评审）；
# 不是「字母 + 数字」格式、又切不出编号的不猜，原样保留并标待核实。
_CONTRACT_NO_RE = re.compile(r"[A-Za-z]+\d+")
_CONTRACT_NO_TAIL_RE = re.compile(r"^\s*([A-Za-z]+\d+)\s*[-－—–_\s]+\s*[\u4e00-\u9fff]")
_CONTRACT_NO_ODD_NOTE = "（合同编号不是「字母 + 数字」格式，待核实）"
# 违约条款只留甲方逾期付款那一句（#124）：模型常把整条违约责任抽进 breach_clause_text，
# 乙方延迟交货的「违约金」会让系统把甲方的逾期付款利息认成违约金。按句号 / 分号切句：
# 甲方（买方 / 发包方 / 需方）未按期付款的句子留下，乙方（卖方）延迟交货 / 完工的句子去掉，
# 两样都不像的句子跟随上一句（「此违约金最高不得超过……」）。认不出谁逾期付款的整条不动。
_BUYER = r"(?:甲方|买方|发包方|需方|采购方)"
_BUYER_LATE_PAY_RE = re.compile(
    _BUYER + r"[^。；;]{0,20}?(?:未|没有|逾期|延期|延迟|迟延|拖延|拖欠)[^。；;]{0,15}?(?:付|支付|付款)"
)
# 「乙方逾期交货」「乙方未按期交货」「乙方未能按时交付」都算（#130 评审）
_SELLER_DELAY_RE = re.compile(
    r"(?:乙方|卖方|供方|承包方)[^。；;]{0,15}?"
    r"(?:逾期|延期|延迟|迟延|未能?按期|未能?按时|未能?如期|不能按期|不能按时)[^。；;]{0,6}?"
    r"(?:交货|供货|完工|竣工|安装|交付)"
    r"|(?:延迟|逾期|迟延)(?:交货|供货|完工|竣工)"
)
# 违约条款去掉了乙方的句子后，抽出的「违约利率」若出自去掉的部分，一并去掉（#130 评审）：
# 否则「违约金」仍留在 breach_interest_rate_text 里，系统照样认成违约金
SELLER_RATE_DROPPED_NOTE = "（原抽取的违约利率出自乙方延迟交货等其他违约约定，已去掉，待核实）"
# 留下的甲方句子里有利率写法：去掉的利率不能换成 LPR 常规话术，交律师按原文填写
# 违约条款其实是逾期返还保修款 / 质保金的约定时，违约三字段清空并写这句（apply_rule_guards，PR #53）：
# 按需 OCR 后改写违约字段出处时不能盖掉它（`clause_absence.mark_breach_absent`）
RETENTION_CLAUSE_DROPPED_NOTE = "按律师规则：该条款是逾期返还保修款 / 质保金的约定，不是逾期支付合同价款的违约条款"
RATE_MARK_RE = re.compile(r"万分之|千分之|百分之|[%％‰]|利率")
_CLAUSE_SPLIT_RE = re.compile(r"[^。；;]+[。；;]?")
_RETENTION_RETURN_RE = re.compile(r"返还[^。；;]{0,6}(保修|质保)|(保修|质保)(款|金)[^。；;]{0,12}返还")
# 独立的「逾期支付合同价款」义务：动词是支付 / 付款，对象是价款。只出现价款名称不算——
# 「未按时返还安装费质保金」里的「安装费」只是质保金的前缀（#53 复审）
_PRICE = r"(?:合同价款|合同款|工程款|安装费|货款|进度款|价款)"
_CONTRACT_PRICE_RE = re.compile(
    rf"(?:逾期|迟延|延期|延迟|拖欠|未及时|未按[^。；;，,]{{0,6}}?)(?:支付|付款|付清)[^。；;，,]{{0,8}}{_PRICE}"
    rf"|(?:支付|付款)[^。；;，,]{{0,4}}{_PRICE}[^。；;，,]{{0,6}}(?:逾期|延期|迟延)"
    rf"|(?:拖欠|欠付){_PRICE}"
)


# 战略 / 框架合同只能提供这些条款：它不是本案合同（与 agent/nodes.py 的按需 OCR 白名单一致）
STRATEGIC_CLAUSE_KEYS = frozenset({
    "payment_clause_location",
    "payment_clause_text",
    "payment_clause_summary",
    "breach_interest_clause_location",
    "breach_interest_rate_text",
    "breach_clause_text",
    "dispute_clause_location",
    "dispute_clause_text",
    "arbitration_institution",
    "warranty_period",
    "retention_ratio",
    "retention_clause_text",
})
STRATEGIC_LABEL = "战略合同"
# 争议条款位置只剩「战略合同」、没有条款号时出处里的说明（#189）：按有没有主合同转引句分两种措辞（#201 评审）
STRATEGIC_NO_CLAUSE_NO_NOTE = "（主合同转引条款号与战略合同条款号都未读到，待核实）"
STRATEGIC_CLAUSE_NO_UNREAD_NOTE = "（战略合同条款号未读到，待核实）"
# 战略合作合同的补充协议只是到期后对条款的再确认，引用以原文条款为准（确认单（六）第 5 题，#141）
_STRATEGIC_SUPPLEMENT_RE = re.compile(r"补充协议|补充合同")
STRATEGIC_ORIGINAL_NOTE = "律师要求引用战略合作合同原文条款，请在「核对信息」一步点「补充材料」加上原文"


def is_strategic_supplement(f: dict) -> bool:
    """战略类材料里的补充协议：文件名（拆出的材料不看）或开头标题写着「补充协议 / 补充合同」。"""
    return f.get("identified_type") == "战略合同" and bool(
        _STRATEGIC_SUPPLEMENT_RE.search(f"{own_filename(f)}{(f.get('text') or '')[:100]}")
    )


def _strategic_names(files: list[dict], supplement: bool) -> list[str]:
    return [
        f.get("filename", "") for f in files
        if f.get("identified_type") == "战略合同" and is_strategic_supplement(f) == supplement
    ]


def _main_ref_src(files: list[dict]) -> str:
    """主合同里「争议……按战略合同执行」转引句所在页的出处；找不到时标待核实（#146 评审）。"""
    for f in files:
        if f.get("identified_type") != "合同":
            continue
        for pg in f.get("pages") or [{"page": None, "text": f.get("text") or ""}]:
            if STRATEGIC_DISPUTE_REF_RE.search(_TAG_RE.sub("", pg.get("text") or "")):
                where = f"第{pg['page']}页" if pg.get("page") else ""
                ocr = "（OCR识别，请核实）" if f.get("is_scanned") else ""
                return f"《{f.get('filename', '合同')}》{where}争议解决转引战略合同{ocr}"
    return "主合同争议解决转引战略合同的条款，未在主合同原文定位到转引句，待核实"


def prefer_strategic_original(fields: dict, files: list[dict]) -> None:
    """
    初次抽取后：争议条款的内容、位置或仲裁机构取自战略合作协议的补充协议、而原文也上传了时，
    把取自补充协议的各项分别清空，交给按需读取先读原文（按需读取原文在前，原文没有争议条款时才轮到
    补充协议）。位置里主合同的转引条款号保留，出处改到主合同转引句所在页（#146 评审）。
    """
    supplements, originals = _strategic_names(files, True), _strategic_names(files, False)
    if not (supplements and originals):
        return
    note = "取自战略合作协议的补充协议，原文也已上传，以原文条款为准（确认单（六）第 5 题），待从原文读取"
    if from_files(fields.get("dispute_clause_text"), supplements):
        fields["dispute_clause_text"] = {"value": None, "src": f"争议条款{note}", "strategic_ref": True}
    if from_files(fields.get("arbitration_institution"), supplements):
        fields["arbitration_institution"] = {"value": None, "src": f"仲裁机构{note}"}
    loc = fields.get("dispute_clause_location")
    if from_files(loc, supplements):
        main = str(loc.get("value") or "").split(f"及{STRATEGIC_LABEL}")[0]
        fields["dispute_clause_location"] = (
            {"value": main, "src": _main_ref_src(files)}
            if main and not main.startswith(STRATEGIC_LABEL)
            else {"value": None, "src": f"争议条款位置{note}"}
        )


def mark_strategic_supplement(fields: dict, files: list[dict]) -> None:
    """争议条款最终取自补充协议（原文没上传或原文里没读到）：照用，出处提醒上传原文并标待核实。"""
    supplements = _strategic_names(files, True)
    text = fields.get("dispute_clause_text")
    keys = ("dispute_clause_text", "dispute_clause_location")
    if not (supplements and isinstance(text, dict) and any(from_files(fields.get(k), supplements) for k in keys)):
        return
    text["strategic_supplement"] = True
    for key in ("dispute_clause_text", "dispute_clause_location"):
        node = fields.get(key)
        if isinstance(node, dict) and node.get("value") and STRATEGIC_ORIGINAL_NOTE not in str(node.get("src") or ""):
            node["src"] = f"{node.get('src') or ''}；条款取自战略合作协议的补充协议，{STRATEGIC_ORIGINAL_NOTE}，待核实"


# 从主合同原文补抽转引句用（#126）：OCR 输出常是 HTML，列表编号丢在 <li> 里
_TAG_RE = re.compile(r"<[^>]+>")
_LI_RE = re.compile(r'<li\b[^>]*?data-bbox="(\d+)[^"]*"[^>]*>(.*?)</li>', re.DOTALL)
_ITEM_NO_RE = re.compile(r"^\s*(?:第\s*([一二三四五六七八九十\d]{1,3})\s*条|[（(]?(\d{1,2})[)）]?\s*[.、．](?!\d))")
# 合同用「1 ……」「2 本合同……」这样只写数字、后接空格或换行的条款编号（律师新案件核对）：合并换行前认行首或句首的
# 「2」+ 空白 + 汉字，既认转引句自己的编号，也认全文各行的行首标题；
# 须有条款结构佐证（`_bare_article_heading`），「2 份文件」这类数量短语不算（#178 评审）
_BARE_HEADING_LINE_RE = re.compile(r"(?m)^[ \t]*(\d{1,2})\s+(?=[一-鿿])")
# OCR HTML 的列表项 / 段落边界：去标签前换成分隔符，免得相邻两项粘成一句（#133 评审）
_BLOCK_END_RE = re.compile(r"</(?:li|p|td|th|div|h\d)>|<br\s*/?>", re.IGNORECASE)
_BLOCK = "\x00"
_SENTENCE_START = "。；;" + _BLOCK  # 文字版 PDF 会折行，换行不算句子边界
_SENTENCE_END = "。；;：:" + _BLOCK  # 「……按战略合同内相关条款执行，其中：」到冒号为止
_LI_INDENT_TOL = 10  # 同一级列表项左边距相差不超过的像素


def _clause_no(raw: str, sentence: str) -> tuple[str | None, bool]:
    """
    转引句所在条款的编号：先看句首写没写「2.」「第二条」；OCR 把列表编号丢了（只剩 <ol><li>）时，
    按同一页同一缩进的列表项数到第几项（返回 guessed=True，出处标「推算，待核实」）。
    """
    m = _ITEM_NO_RE.match(sentence)
    if m:
        return m.group(1) or m.group(2), False
    items = [(int(x), _TAG_RE.sub("", body)) for x, body in _LI_RE.findall(raw)]
    hit = next((i for i, (_, body) in enumerate(items) if STRATEGIC_DISPUTE_REF_RE.search(body)), None)
    if hit is None:
        return None, False
    indent = items[hit][0]
    n = sum(1 for x, _ in items[: hit + 1] if abs(x - indent) <= _LI_INDENT_TOL)
    return str(n), True


def apply_strategic_dispute_ref(fields: dict, files: list[dict]) -> None:
    """
    争议条款没抽到（或抽到了转引句却没给位置）、主合同原文里有「争议……按战略合同执行」时，
    由代码补上这句及其条款位置（#126）。
    这句常写在「合同的组成及解释」列表里，不在争议解决章节，模型容易漏。条款原文照抄；
    战略合同已上传时，随后的 apply_strategic_guards 会清空内容、转去战略合同里读。
    条款号的认法（`_strategic_ref_in`）：句首「2.」「2、」「第二条」照原写法取；只写数字、后接空格或换行的
    「2 本合同……」须有条款结构佐证（`_bare_article_heading`），佐证不足不当条款号、原文不删；OCR 丢了列表编号时
    按同一缩进的列表项数（`_clause_no`），出处标「推算，待核实」。认不出条款号时不补位置，不猜。
    """
    node = fields.get("dispute_clause_text")
    text = node.get("value") if isinstance(node, dict) else None
    loc = fields.get("dispute_clause_location")
    loc_missing = not (isinstance(loc, dict) and loc.get("value"))
    # 模型抽到了转引句却没给条款位置时只补位置（虚构买卖案I）；抽到了别的争议条款不动
    if (text and not (refers_to_strategic(text) and loc_missing)) or (isinstance(node, dict) and node.get("strategic_ref")):
        return
    for f in files:
        ref = _strategic_ref_in(f)
        if ref is None:
            continue
        sentence, no, guessed, src = ref
        if not text:
            fields["dispute_clause_text"] = {"value": sentence, "src": src}
        if no and loc_missing:
            note = "（条款号按扫描页列表顺序推算，待核实）" if guessed else ""
            fields["dispute_clause_location"] = {"value": f"第{no}条", "src": src + note}
        return


# 数量短语开头的量词（「1 台电梯」「2 份文件」）：这样的行不算条款标题。「本」不列入：「3 本合同……」正是条款常见开头
_CLASSIFIERS = frozenset("个只台部份笔项家件套张名位次条层栋幢座间处批年月日天周号元万千百米吨种类组根块片把辆樘扇页册段节级期")


def _bare_article_heading(text: str, n: int, follow: str) -> bool:
    """
    转引句开头的「n」确是条款标题：同一份合同里行首「数字 + 空白 + 汉字」、数字后不是量词（「1 台」「2 份」不算）的
    标题中，有一条编号为 n、其后文字就是转引句开头（`follow`）；它与前面的 1…n−1、后面的 n+1…按文档顺序连成
    连续编号，合计至少 3 条（「1 以下文件……」「2 本合同……」「3 本合同一式四份」）。只核对编号存在不够：
    合同别处真有第 2 条标题时，另一行「2 份……」不能借用它（#178 评审）。
    """
    plain = _TAG_RE.sub("\n", text or "")
    heads: list[tuple[int, int, str]] = []  # (编号, 位置, 其后文字去空白)
    for m in _BARE_HEADING_LINE_RE.finditer(plain):
        if plain[m.end()] not in _CLASSIFIERS:
            heads.append((int(m.group(1)), m.start(), re.sub(r"\s+", "", plain[m.end() : m.end() + 80])))
    probe = re.sub(r"\s+", "", follow)[:12]
    if len(probe) < 4:
        return False
    for no, pos, after in heads:
        if no != n or not after.startswith(probe):
            continue
        prev, ok = pos, True
        for k in range(n - 1, 0, -1):  # 前面 n−1 … 1 依次在它之前
            before = [p for x, p, _ in heads if x == k and p < prev]
            if not before:
                ok = False
                break
            prev = max(before)
        if not ok:
            continue
        nxt, run = pos, n
        while True:  # 后面 n+1 … 依次在它之后
            after_pos = [p for x, p, _ in heads if x == run + 1 and p > nxt]
            if not after_pos:
                break
            nxt, run = min(after_pos), run + 1
        if run >= 3:
            return True
    return False


def _strategic_ref_in(f: dict) -> tuple[str, str | None, bool, str] | None:
    """
    一份主合同里「争议……按战略合同执行」那句：(句子原文, 条款号原写法, 条款号是否推算, 出处)；没有返回 None。
    条款号原写法：「2.」「2 本合同」→「2」，「第二条」→「二」。
    """
    if f.get("identified_type") != "合同":
        return None
    pages = f.get("pages") or [{"page": 1, "text": f.get("text") or ""}]
    whole = "\n".join(p.get("text") or "" for p in pages)
    for pg in pages:
        raw = pg.get("text") or ""
        plain = _TAG_RE.sub("", _BLOCK_END_RE.sub(_BLOCK, raw))
        m = STRATEGIC_DISPUTE_REF_RE.search(plain)
        if not m:
            continue
        left = max(plain.rfind(ch, 0, m.start()) for ch in _SENTENCE_START) + 1
        rights = [i for i in (plain.find(ch, m.end()) for ch in _SENTENCE_END) if i != -1]
        right = min(rights) + 1 if rights else len(plain)
        # 只写数字的条款之间常只有换行、没有句号分号（OCR）：经核实的行首条款标题也是条款边界，
        # 转引句从它所在条款的标题起、到下一条标题前止；普通正文折行不算边界（#178 评审）
        for h in _BARE_HEADING_LINE_RE.finditer(plain, left, right):
            if not _bare_article_heading(whole, int(h.group(1)), plain[h.end() :]):
                continue
            if h.start() <= m.start():
                left = h.start()
            elif h.start() >= m.end():
                right = h.start()
                break
        sentence = plain[left:right].replace(_BLOCK, "").lstrip()
        bare = _BARE_HEADING_LINE_RE.match(sentence)
        if bare and not _bare_article_heading(whole, int(bare.group(1)), sentence[bare.end() :]):
            bare = None  # 没有条款结构佐证：不当条款号，原文不删
        if bare:
            sentence = sentence[bare.end() :]
        sentence = re.sub(r"\s*\n\s*", "", sentence).strip()
        no, guessed = (bare.group(1), False) if bare else _clause_no(raw, sentence)
        sentence = _ITEM_NO_RE.sub("", sentence, count=1).strip()  # 编号已写进条款位置
        src = f"《{f.get('filename', '合同')}》第{pg.get('page', 1)}页"
        if f.get("is_scanned"):
            src += "（OCR识别，请核实）"
        return sentence, no, guessed, src
    return None


def strategic_ref_numbers(files: list[dict]) -> list[tuple[str, str | None, bool]]:
    """写有「争议……按战略合同执行」的各份主合同：(文件名, 转引句条款号原写法, 是否推算)。"""
    out = []
    for f in files:
        ref = _strategic_ref_in(f)
        if ref is not None:
            out.append((f.get("filename", ""), ref[1], ref[2]))
    return out


# 主合同自己写了起诉、法院或仲裁，又提到战略合同（`doc_search.dispute_source` 的 unclear）：条款留主合同的，出处提醒律师对照
DISPUTE_UNCLEAR_LEAD = "（这一条提到了战略合同，看不出争议解决是不是也按它执行"


def from_files(node: object, names: list[str]) -> bool:
    """出处写的是不是这几份文件。提醒律师对照战略合同的那句（`DISPUTE_UNCLEAR_LEAD`）里也有文件名，不是出处，不看。"""
    src = str(node.get("src") or "").partition(DISPUTE_UNCLEAR_LEAD)[0] if isinstance(node, dict) else ""
    return any(name and name in src for name in names)


# 规则按结构化出处判断来源的字段（#60 试点，逐步扩大）；其余字段仍从 src 文字里找文件名
STRUCTURED_SOURCE_KEYS = frozenset({"contract_sign_date"})


def field_source_file(node: object) -> str | None:
    """
    字段实际出自哪份文件（#60）：锚定过的用锚定结果 `source_file`（原文没找到、或同时命中几份文件说不清
    时为 None，不从模型写的 src 猜）；旧会话、或刚抽出还没锚定的字段没有这个键，退回从 src 里取文件名。
    """
    if not isinstance(node, dict):
        return None
    if "source_file" in node:
        return node["source_file"]
    return _src_filename(str(node.get("src") or ""))


def _dropped_field(node: dict, reason: str) -> dict:
    """清空不该取自这份材料的字段；合同当事人「没核对到」的提醒留在出处里。"""
    kept = f"；{PARTY_UNCONFIRMED_NOTE}" if PARTY_UNCONFIRMED_NOTE in str(node.get("src") or "") else ""
    return {"value": None, "src": f"{reason}{kept}"}


def _from_strategic(key: str, node: object, names: list[str]) -> bool:
    if key in STRUCTURED_SOURCE_KEYS:
        # 只认锚定结果：还没锚定（刚抽出，extract 节点在锚定前也会把关一次）时不按模型写的 src 清空，
        # 等锚定后的那次把关再判断（#150 评审）；命中说不清是哪份文件时也不清空
        return isinstance(node, dict) and "source_file" in node and node["source_file"] in names
    return from_files(node, names)


def apply_strategic_guards(fields: dict, files: list[dict]) -> None:
    """
    战略 / 框架合同的把关（确定性代码）：
    - 取自战略合同的当事人、签约日期、合同名称、台数、地点、金额等本案字段一律清空（它不是本案合同）；
    - 争议条款取自战略合同时，位置写成「战略合同第X条」，起诉状不会误写成「案涉合同第X条」（按需读取从战略合同
      读到时，位置另写成「主合同第X条及战略合同第Y条」）；位置只剩「战略合同」、没有条款号时标待核实
      （`mark_label_only_dispute_location`）；
    - 主合同的争议条款把争议解决交给战略合同（`dispute_source` 的 strategic）时清空条款内容、保留主合同条款位置，
      交给按需读取去战略合同里找（律师反馈，PR #56）；
    - 主合同自己约定了起诉、没约定仲裁时，取自战略合同的仲裁机构清空（#554）；争议条款原文取自战略合同的不清；
    - 主合同自己有约定、又看不出争议是不是也转引（unclear）的：留主合同的条款，出处提醒对照哪份战略合同，不取它的仲裁机构。
    白名单条款（`STRATEGIC_CLAUSE_KEYS`）取自战略合同时照留，不看主合同有没有：初次抽取时文字版战略合同的正文与其他材料
    一起交给模型，主合同已有的条款也可能取成战略合同的，由按需读取改用主合同的
    （`strategic_clauses.InitialStrategicClauses`，#285）。
    """
    names = [f.get("filename", "") for f in files if f.get("identified_type") == "战略合同"]
    if not names:
        return
    for key, node in list(fields.items()):
        if key not in STRATEGIC_CLAUSE_KEYS and _from_strategic(key, node, names):
            fields[key] = _dropped_field(node, "按律师规则：战略 / 框架合同不是本案合同，此项不取自战略合同")
    text = fields.get("dispute_clause_text")
    loc = fields.get("dispute_clause_location")
    if from_files(text, names) and isinstance(loc, dict) and loc.get("value"):
        if STRATEGIC_LABEL not in str(loc["value"]) and from_files(loc, names):
            loc["value"] = f"{STRATEGIC_LABEL}{loc['value']}"
    elif isinstance(text, dict) and (source := dispute_source(text.get("value"))) == "strategic":
        fields["dispute_clause_text"] = {
            "value": None,
            "src": f"主合同约定争议解决按战略 / 框架合同执行（原文：{text.get('value')}），待从战略合同中读取",
            "strategic_ref": True,
        }
    elif isinstance(text, dict) and text.get("value") and not from_files(text, names):
        if source == "unclear" and DISPUTE_UNCLEAR_LEAD not in str(text.get("src") or ""):
            cited = "、".join(f"《{name}》" for name in names)
            text["src"] = f"{text.get('src') or ''}{DISPUTE_UNCLEAR_LEAD}，请对照{cited}的争议条款，待核实）"
        body = fields.get("arbitration_institution")
        if (source == "unclear" or "仲裁" not in str(text["value"])) and from_files(body, names):
            # 主合同自己约定了起诉，战略合同的仲裁机构留着会把文书类型推成仲裁申请书（#554）；看不出的两边都不采用，写进出处
            why = (
                f"看不出主合同的争议解决是不是也按战略合同执行，没有采用战略合同的「{body['value']}」，待核实"
                if source == "unclear" else "主合同自己约定了争议解决方式，仲裁机构不取自战略合同"
            )
            fields["arbitration_institution"] = {"value": None, "src": why}
    mark_label_only_dispute_location(fields, files)


# 条款号：阿拉伯数字（含全角，「第10条」「12.1」）、「第」+ 中文数字（第三条 / 第二款 / 第一项 / 第十二章）、
# 「十二、」「三.」这样的中文数字编号、「（三）」括号编号
_CLAUSE_NO_RE = re.compile(
    r"\d|第\s*[一二三四五六七八九十百零〇两]+|[一二三四五六七八九十百]+\s*[、.．]|[（(]\s*[一二三四五六七八九十百]+\s*[)）]"
)


def is_label_only_location(value: object) -> bool:
    """
    争议条款位置只剩「战略合同」字样：取值里含「战略合同」，且整个取值（去掉《文件名》后）没有任何条款号
    （`_CLAUSE_NO_RE`）。「战略合同」「战略合同约定」「《战略合同》」「战略合同相关条款」（模型写「相关条款」时
    `apply_strategic_guards` 自己加前缀生成）都算；「战略合同第三条」不算；「第X条及战略合同」主合同有条款号、
    只缺战略合同条款号，也不算（complaint-rules：不专门标，一般随出处「原文未找到」标上）。#201 评审
    """
    text = _FILE_IN_LOCATION_RE.sub("", str(value or ""))
    return STRATEGIC_LABEL in text and not _CLAUSE_NO_RE.search(text)


def _merged_note(note: str) -> str:
    """「（……未读到，待核实）」与「原文未找到」合成一句：「（……未读到、原文未找到，待核实）」。"""
    return note.replace("，待核实）", "、原文未找到，待核实）")


# (只说条款号未读到, 与「原文未找到」合成的一句)
_LABEL_NOTES = tuple(
    (note, _merged_note(note)) for note in (STRATEGIC_NO_CLAUSE_NO_NOTE, STRATEGIC_CLAUSE_NO_UNREAD_NOTE)
)


def _add_unanchored_note(src: str) -> str:
    """追加「原文未找到」：出处已有「条款号未读到，待核实」时合成一句，不连写两段待核实（#201 评审）。"""
    for plain, merged in _LABEL_NOTES:
        if plain in src:
            return src.replace(plain, merged)
    return f"{src}{UNANCHORED_NOTE}"


def _drop_unanchored_note(src: str) -> str:
    """去掉「原文未找到」，含与「条款号未读到」合成的那一句（还原成只说条款号未读到）。"""
    src = src.replace(UNANCHORED_NOTE, "")
    for plain, merged in _LABEL_NOTES:
        src = src.replace(merged, plain)
    return src


def mark_label_only_dispute_location(fields: dict, files: list[dict]) -> None:
    """
    争议条款位置只剩「战略合同」字样、不带任何条款号（`is_label_only_location`）时，出处写明并标待核实（#189）。
    这几个字常在战略合同标题或主合同转引句里出现，回原文锚定会命中、不追加「原文未找到」；锚定还可能把出处
    改写成命中的那份文件、丢掉这句说明，所以每次锚定后的战略合同把关都再补一次。重复调用结果不变。
    措辞按路径分（#201 评审）：主合同原文里有「争议……按战略合同执行」转引句（`strategic_ref_numbers`）时写
    「主合同转引条款号与战略合同条款号都未读到」；没有转引句（初次抽取、位置直接取自战略合同）时只写
    「战略合同条款号未读到」，不让律师去找不存在的转引条款。出处已有「原文未找到，待核实」时合成一句
    「（……未读到、原文未找到，待核实）」，不连写两段待核实。
    引用写法待确认（待确认单（十一）第 8 题）：起诉状仍写「依据案涉合同战略合同约定」，只加待核实标记。
    """
    loc = fields.get("dispute_clause_location")
    if not (isinstance(loc, dict) and is_label_only_location(loc.get("value"))):
        return
    src = str(loc.get("src") or "")
    unanchored = UNANCHORED_NOTE in src or any(merged in src for _, merged in _LABEL_NOTES)
    src = _drop_unanchored_note(src)
    for plain, _ in _LABEL_NOTES:
        src = src.replace(plain, "")
    note = STRATEGIC_NO_CLAUSE_NO_NOTE if strategic_ref_numbers(files) else STRATEGIC_CLAUSE_NO_UNREAD_NOTE
    loc["src"] = f"{src}{_merged_note(note) if unanchored else note}"


# 条款位置的取值里不该带文件名：模型有时写成「《某合同.pdf》第五条5.2」，拼进起诉状就成了
# 「依据合同《某合同.pdf》第五条约定」（新案卷核对）。文件名只留在出处（src）里
_FILE_IN_LOCATION_RE = re.compile(r"《[^》]*?\.(?:pdf|docx?|jpe?g|png)》\s*", re.IGNORECASE)


def strip_filename_from_locations(fields: dict) -> None:
    """
    各条款位置字段（*_location）的取值去掉《文件名.pdf》，文件名移到出处：
    - 只涉及一份文件：取值去掉文件名；出处没写文件时在开头补上「《文件名》」（来源锚定按它优先匹配）；
    - 出处写的是另一份文件（来源冲突）：取值原样保留，不让冲突被当成已核实的条款位置；
    - 涉及多份文件（「《主合同.pdf》第五条及《战略协议.pdf》第八条」）：文件名区分了各条款属于哪份合同，
      去掉会丢掉跨合同的限定，取值原样保留，交律师改写（#173 评审）。
    """
    for key, node in fields.items():
        if not key.endswith("_location") or not isinstance(node, dict):
            continue
        value = node.get("value")
        if not isinstance(value, str):
            continue
        names = list(dict.fromkeys(m.group(0).strip() for m in _FILE_IN_LOCATION_RE.finditer(value)))
        if len(names) != 1:
            continue
        cleaned = _FILE_IN_LOCATION_RE.sub("", value).strip()
        if not cleaned:
            continue
        src = str(node.get("src") or "")
        if names[0] not in src and _FILE_IN_LOCATION_RE.search(src):
            # 出处写的是另一份文件：来源有冲突，文件名是区分条款属于哪份文件的唯一依据，取值原样保留（#173 复审）
            continue
        node["value"] = cleaned
        if names[0] not in src:
            node["src"] = f"{names[0]}{src}"


def apply_rule_guards(fields: dict, files: Sequence[dict]) -> None:
    """
    抽取后按律师规则把关（确定性代码，不依赖模型是否照做）：
    - 合同当事人（`contract_party_a/b`）出处指向验收报告 / 审批表 → 清空，被告名称随之退回审批表「合同买方名称」
      （出处原来写的不是这些材料的，标待核实，见 `PARTY_UNCONFIRMED_NOTE`）；
      出处是从合并文件拆出的材料时按它的类型认（`src_with_piece_types`），
      认不出是哪一份的保留并标待核实（`UNCLEAR_PIECE_NOTE`）；
    - 付款条款的 AI 归纳句不是合同原文 → src 标「AI 归纳，待核实」，审核页与起诉状都会提示；句末夹带的模型备注
      移到出处，不写进起诉状。
    被告住址 / 法定代表人只用工商登记信息不在这里判：要看回原文锚定后实际命中的文件，由锚定之后的
    `apply_registry_source_guard` 做。
    """
    # 甲方逾期付款违约条款只算逾期支付合同价款的：逾期返还保修款 / 质保金的利息条款不算
    # （真实案件复跑时曾有一案把保修协议「未按时返还保修款……支付存款利息」当成逾期付款利率；PR #53）
    clause = str((fields.get("breach_clause_text") or {}).get("value") or "")
    if _RETENTION_RETURN_RE.search(clause) and not _CONTRACT_PRICE_RE.search(clause):
        for key in ("breach_clause_text", "breach_interest_rate_text", "breach_interest_clause_location"):
            fields[key] = {"value": None, "src": RETENTION_CLAUSE_DROPPED_NOTE}
    strip_filename_from_locations(fields)
    _guard_contract_no(fields)
    _guard_breach_clause(fields)
    # 合同当事人只能取自合同：曾把验收报告上的「施工单位」「使用单位」当成合同乙方 / 甲方（律师反馈）；
    # 审批表上的也不算（被告名称以合同盖章页甲方为准，律师反馈）。「诉讼流程」是审批表的文件名写法
    for key in _CONTRACT_PARTY_KEYS:
        node = fields.get(key)
        if not isinstance(node, dict):
            continue
        src = str(node.get("src") or "")
        if UNCLEAR_PIECE_NOTE in src or _OLD_UNCLEAR_PIECE_NOTE in src:
            continue  # 按需识别后会再把关一次，那时锚定可能已把出处改成先命中的那份（如验收报告），不能据此清空
        if node.get("value") and _cites_unclear_piece(src, files):
            node["src"] = f"{src}；{UNCLEAR_PIECE_NOTE}"
        elif re.search(r"报告|检验|审批|诉讼流程", src_with_piece_types(src, files)):
            fields[key] = _dropped_field(node, "按律师规则：合同当事人只取合同盖章页，验收报告 / 审批表上的单位不算")
    # 验收日期取不到报告批准日期、退回审批表「政府验收时间」时：不是同一个日期口径，标待核实
    # 退回审批表由抽取提示词（prompt-a-extract.md）落实，律师未明确，待确认单（十一）第 18 题；
    # 抽取模型写的出处已带「待核实」时不再追加。
    node = fields.get("acceptance_latest_date")
    if isinstance(node, dict) and node.get("value"):
        src = str(node.get("src") or "")
        if "政府验收时间" in src and "待核实" not in src:
            node["src"] = f"{src}（审批表政府验收时间，非报告批准日期，待核实）"
    node = fields.get("payment_clause_summary")
    if isinstance(node, dict) and node.get("value"):
        src = str(node.get("src") or "")
        while remark := _SUMMARY_REMARK_RE.search(str(node["value"])):
            node["value"] = _SUMMARY_REMARK_RE.sub("", node["value"])
            src = node["src"] = f"{src}（归纳时备注：{remark[1]}）"
        if _SUMMARY_MARK not in src:
            node["src"] = f"{src}（{_SUMMARY_MARK}）" if src else f"（{_SUMMARY_MARK}）"


def is_registry_file(file: dict) -> bool:
    """
    这份材料是不是工商登记信息（确认单第 5 题）：文件类型不是已知案卷类型（审批表、合同、补充协议、验收报告、
    战略合同、签证报价结算资料），且文件名命中 `_REGISTRY_FILE_RE`。按整份文件判：营业执照与合同合并成
    一份 PDF 时，类型认成合同，整份都不算（宁可让律师补填，不把合同页上的地址当登记信息）。
    从合并文件拆出的不看文件名，看它自己的标题（正文前 3 个非空行，去掉字间空格），认不出就不算。
    """
    title = own_filename(file)
    if file.get("origin"):
        lines = [re.sub(r"\s+", "", ln) for ln in (file.get("text") or "").splitlines() if ln.strip()]
        title = "\n".join(lines[:3])
    return file.get("identified_type") not in _CASE_DOC_TYPES and bool(_REGISTRY_FILE_RE.search(title))


# 工商材料里命中处前面这几个字内出现这些词：是变更记录（「住所变更 变更前：旧址 变更后：新址」）或历史 / 曾用信息，
# 不是当前登记项。「曾用名」说的是企业名称，常紧挨在「注册地址」前面且为空，不算
_REGISTRY_HISTORY_RE = re.compile(r"变更|历史|曾用(?!名)")
_REGISTRY_HISTORY_WINDOW = 8
# 变更信息区：从栏目标题（变更信息 / 变更记录）或变更表表头（变更事项 / 变更项目 / 变更日期 / 变更前 / 变更后，
# 变更表前面常常没有栏目标题，只有表头）起，到下一个栏目标题（找不到就到页末）整段都是历史。按栏列出的变更表
# 「变更事项」一栏只写「法定代表人」「住所」，表头的「变更」只挨得着第 1 行，第 2 行起的旧值靠上面的窗口排除不了。
# 认不准时往清空方向走：基本信息里若出现这些字样，其后到下一个栏目标题的当前值也会被清空，交给律师补填
_CHANGE_SECTION_RE = re.compile(r"变更(?:信息|记录|事项|项目|日期|前|后)")
# 变更信息栏之后的栏目标题（企查查、爱企查、天眼查、公示系统报告的常见栏目），见到就结束变更信息栏。
# 「统一社会信用代码」是基本信息栏的首个登记项，截图顶部的栏目导航里写着「变更记录」、下面紧接基本信息时靠它收尾。
# 后面紧跟「变更」的不算标题（变更事项里的「股东信息变更」「主要人员变更」）
_REGISTRY_SECTION_END_RE = re.compile(
    r"(?:基本信息|工商信息|照面信息|工商登记信息|统一社会信用代码|主要人员|董监高|高管信息|股东信息|股东及出资"
    r"|对外投资|分支机构|年报|年度报告|行政许可|行政处罚|经营异常|严重违法|股权出质|动产抵押|司法|法律诉讼"
    r"|知识产权|联系信息|最终受益人|实际控制人)(?!变更)"
)
# 法定代表人要紧跟「法定代表人」标签：标签末尾到姓名之间最多隔这几个字（冒号、截图识别出的头像单字等）。
# 「负责人」「经营者」不认：分公司负责人不是法定代表人（AGENTS.md 术语约定），能不能这样填待律师确认
_LEGAL_REP_LABEL = "法定代表人"
_LEGAL_REP_MAX_GAP = 6
# 被告住址在工商材料里命中处后面紧接着这些内容：工商登记的地址更长（「某路88号」后面还有「3幢501室」），
# 抽取值可能只是前半截（合同常省略幢、室）。续接内容含中文数字（「三幢」「一单元」）、「-3」「#」「之一」「第三幢」
# 「附1号」（「附近企业」是企查查页面上的栏目，不算）。
# 表格下一行的序号、OCR 断行也会被当成续接，误报只多一个待核实。不认「（」：登记地址常带「（自主申报）」后缀
_ADDRESS_TAIL_RE = re.compile(rf"\d|[A-Za-z]|[幢栋座室号层楼]|单元|[{CN_NUMERAL_CHARS}]|[-－—#之第]|附(?!近)")
_REGISTRY_TRUNCATED_NOTE = "（工商登记材料里该地址后面还有内容（如幢、室号），可能不完整，请对照工商登记材料核对，待核实）"
# 工商材料这一页上的命中：complete 是完整的当前登记项；truncated 只是被告住址的前半截（后面还有续接内容）
RegistryHit = Literal["complete", "truncated"]


def _change_sections(stripped: str) -> list[tuple[int, int]]:
    """去空白后的工商材料页里，各段变更信息区的（起，止）下标：标题或表头起，到其后第一个其他栏目标题止，没有就到页末。"""
    sections = []
    for m in _CHANGE_SECTION_RE.finditer(stripped):
        end = _REGISTRY_SECTION_END_RE.search(stripped, m.end())
        sections.append((m.start(), end.start() if end else len(stripped)))
    return sections


def registry_current_hit(key: str, value: object, text: str) -> RegistryHit | None:
    """
    值是不是工商材料这一页上的当前登记项（不是变更记录、主要人员、股东栏里的旧值或他人）。在整页文本上逐处看
    命中位置，不按行切分（截图识别常把标签和值、地址中间断成几行）：
    - 命中处前 `_REGISTRY_HISTORY_WINDOW` 个字内有「变更 / 历史 / 曾用」的跳过；
    - 住址：其余命中都算。不要求前面有「住所 / 地址」标签：分公司营业执照写「营业场所」、个体户写「经营场所」，
      按列抽取的表格（标签一列、值一列）里标签离值很远，按标签判会把这些当前地址误清；
      命中处后面紧接着数字（含中文数字）、字母、「幢 / 栋 / 座 / 室 / 号 / 单元 / 层 / 楼」或「- / # / 之 / 第 / 附」
      （`_ADDRESS_TAIL_RE`）的，
      工商登记的地址比抽取值长，算 truncated（值保留、标待核实）；这一页另有一处后面没有续接的，算 complete；
    - 法定代表人：还要求命中前 `_LEGAL_REP_MAX_GAP` 个字内紧跟「法定代表人」：两三个字的姓名在主要人员、
      股东栏里常出现，只看字面会把旧法定代表人当成现任。
    - 变更信息区（`_CHANGE_SECTION_RE` 栏目标题或变更表表头起，到下一个栏目标题 `_REGISTRY_SECTION_END_RE`，
      找不到就到页末）里的命中整段不算：按栏列出的变更表第 2 行起，旧值前面没有「变更」字样。
    返回 complete / truncated，不是当前登记项返回 None。
    已知遗留（都是往清空的方向，律师手填即可）：新住址只出现在变更记录「变更后」、基本信息栏里没有时会被清空；
    按列抽取的表格里法定代表人离标签太远，也会被清空；截图顶部栏目导航写着「变更记录」、后面的基本信息又没有
    栏目标题和「统一社会信用代码」时，或基本信息里出现「变更日期」等字样时，其后都算变更信息区。
    已知遗留（往保留的方向）：法定代表人只是工商登记姓名的前半截（合同写「王某」、工商登记是「王某东」）时也算
    命中：姓名后面几乎总紧接下一栏的汉字，没有可靠的边界可判断。住址后面续接的是楼宇名（「88号虚构大厦12楼」
    「88号院」「88号（虚构大厦）」）时判不出，算 complete。
    已知遗留（往多报待核实的方向）：按列抽取的表格里地址后面紧跟下一栏的「一般项目」或空栏「-」时，算 truncated，
    后果只是多一个待核实。
    """
    stripped, hits = literal_hits(str(value or ""), text)
    # 命中处的下标在去空白后的文本里，值的长度也按同样处理后算
    value_len = len(re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))))
    history = _change_sections(stripped)
    found: RegistryHit | None = None
    for pos in hits:
        if any(start <= pos < end for start, end in history):
            continue
        if _REGISTRY_HISTORY_RE.search(stripped[max(0, pos - _REGISTRY_HISTORY_WINDOW) : pos]):
            continue
        if key == "defendant_legal_rep":
            label_end = stripped.rfind(_LEGAL_REP_LABEL, 0, pos)
            if label_end != -1 and pos - (label_end + len(_LEGAL_REP_LABEL)) <= _LEGAL_REP_MAX_GAP:
                return "complete"
            continue
        if not _ADDRESS_TAIL_RE.match(stripped, pos + value_len):
            return "complete"
        found = "truncated"
    return found


def _registry_hit(key: str, value: object, files: list[dict], defendant_name: object) -> RegistryHit | None:
    """
    值在工商登记材料上的最好命中（逐页看；没有逐页文本时看整份文本），见 `registry_current_hit`：
    任一页 complete 即 complete，否则有 truncated 即 truncated。
    只认按字面（NFKC、去空白）出现被告名称的那几页：原告或第三方的营业执照、企查查页面上的值不是被告的登记信息。
    被告名称没抽到时不做这一步（不因此多清空，照旧按其余规则判）。
    """
    name = str(defendant_name or "").strip()
    found: RegistryHit | None = None
    for f in files:
        if not is_registry_file(f):
            continue
        texts = [p.get("text") or "" for p in f.get("pages") or []] or [f.get("text") or ""]
        for text in texts:
            if name and not literal_hits(name, text)[1]:
                continue
            hit = registry_current_hit(key, value, text)
            if hit == "complete":
                return hit
            found = hit or found
    return found


def _drop_non_registry(fields: dict, key: str) -> None:
    """清空被告住址 / 法定代表人，提示律师查工商登记信息；住址挪到参考地址（已有参考地址时不覆盖）。"""
    node = fields[key]
    if key == "defendant_address" and not _has_value(fields, "defendant_address_ref"):
        # 非工商登记来源的地址不写进起诉状、也不推断法院，只留在审核页给律师参考（确认单（九）第 2 题选 C）
        fields["defendant_address_ref"] = dict(node)
    fields[key] = {"value": None, "src": _REGISTRY_ONLY_NOTE}


def apply_registry_source_guard(fields: dict, files: list[dict]) -> None:
    """
    被告住址 / 法定代表人只用工商登记信息（确认单第 5 题）：回原文锚定（`enrich_provenance`）之后调用，
    按值实际出现在哪份材料里判断，不信模型自报的出处文字（#60 约定）。
    - 值是某份工商登记材料（`is_registry_file`）上、写着被告名称的那一页上的当前登记项（`_registry_hit`、
      `registry_current_hit`：不算变更记录、主要人员、股东栏里的旧值，也不算原告或第三方的工商材料）才保留：
      合同与企查查截图写着同一地址时也保留。不直接用锚定的 `source_candidates`：候选只说值在哪份文件出现，
      分不出是不是当前登记项、是不是被告那一页；
    - 被告住址在工商材料里只命中前半截（后面紧接幢、室号、数字等，见 `registry_current_hit`）：值保留，出处注明
      工商登记材料里地址后面还有内容、可能不完整，标待核实（`_REGISTRY_TRUNCATED_NOTE`）；
    - 只出现在合同、审批表、验收报告等其他材料里，或在工商材料里只是变更记录、主要人员里的旧值，或所在那页没有
      被告名称，或原文未找到 → 清空，住址挪到 `defendant_address_ref`（已有参考地址时不覆盖），只在审核页供律师参考，不写进起诉状、也不推断法院（确认单（九）第 2 题选 C）；
    - 律师写回的值（出处以「律师」开头）、还没锚定的值（没有 `source_file` 键）不动。
    只在律师断点之前调用（抽取节点、按需 OCR 节点的锚定之后）：`enrich_provenance` 会改写出处（在「律师…」前补
    文件名），律师写回的值再经锚定就认不出来，跳过律师值只在锚定前有效。重复调用结果不变。
    天眼查、公示系统、营业执照也算工商登记信息是开发口径，律师未明确，待确认单（十一）第 19 题。
    """
    for key in _REGISTRY_ONLY_KEYS:
        node = fields.get(key)
        if (
            not isinstance(node, dict)
            or node.get("value") in (None, "")
            or is_lawyer_confirmed(node)
            or "source_file" not in node
        ):
            continue
        name = fields.get("defendant_name")
        hit = _registry_hit(key, node["value"], files, name.get("value") if isinstance(name, dict) else name)
        src = str(node.get("src") or "").replace(_REGISTRY_TRUNCATED_NOTE, "")
        if hit is None:
            _drop_non_registry(fields, key)
        elif hit == "truncated":
            node["src"] = f"{src}{_REGISTRY_TRUNCATED_NOTE}"
        else:
            node["src"] = src


def _guard_contract_no(fields: dict) -> None:
    """合同编号只保留编号本身（#125）；见 _CONTRACT_NO_TAIL_RE 的说明。重复调用结果不变。"""
    node = fields.get("contract_no")
    if not isinstance(node, dict) or not isinstance(node.get("value"), str):
        return
    value, src = node["value"].strip(), str(node.get("src") or "")
    if not value or _CONTRACT_NO_RE.fullmatch(value):
        return
    m = _CONTRACT_NO_TAIL_RE.match(value)
    if m:
        node["raw_value"] = value
        node["value"] = m.group(1)
        node["src"] = f"{src}（原抽取「{value}」，已去掉编号后的项目名）"
    elif _CONTRACT_NO_ODD_NOTE not in src:
        node["src"] = f"{src}{_CONTRACT_NO_ODD_NOTE}"


def _guard_breach_clause(fields: dict) -> None:
    """违约条款只留甲方逾期付款的句子（#124）；见 _BUYER_LATE_PAY_RE 的说明。重复调用结果不变。"""
    node = fields.get("breach_clause_text")
    if not isinstance(node, dict) or not isinstance(node.get("value"), str):
        return
    text = node["value"]
    sentences = [m.group(0) for m in _CLAUSE_SPLIT_RE.finditer(text) if m.group(0).strip()]
    keep: list[bool | None] = []
    for sent in sentences:
        if _BUYER_LATE_PAY_RE.search(sent):
            keep.append(True)
        elif _SELLER_DELAY_RE.search(sent):
            keep.append(False)
        else:
            keep.append(keep[-1] if keep else None)  # 跟随上一句；开头认不出的先待定
    if True not in keep or all(k is not False for k in keep):
        return  # 认不出甲方逾期付款，或没有要去掉的句子
    kept = [i for i, k in enumerate(keep) if k]
    if kept != list(range(kept[0], kept[-1] + 1)):
        return  # 甲方的句子不连续：拼接后回原文对不上，宁可不动
    node["raw_value"] = text
    node["value"] = "".join(sentences[kept[0] : kept[-1] + 1]).strip()
    node["src"] = f"{node.get('src') or ''}（原条款另含乙方延迟交货等其他违约约定，只取甲方逾期付款部分）"
    _guard_breach_rate(fields, kept=node["value"], dropped=text)


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _guard_breach_rate(fields: dict, kept: str, dropped: str) -> None:
    """
    违约条款裁掉乙方句子后，违约利率若只在裁掉的部分出现（或本身是乙方延迟交货的写法）就去掉，
    原值留在 raw_value。dropped 是裁剪前的整条条款，命中留下部分的不算出自裁掉部分。
    （#130 评审：否则「违约金」仍留在利率字段里，甲方的逾期付款利息会被认成违约金。）
    """
    node = fields.get("breach_interest_rate_text")
    if not isinstance(node, dict) or not isinstance(node.get("value"), str) or not node["value"].strip():
        return
    rate = _squash(node["value"])
    in_kept = rate in _squash(kept)
    if in_kept or not (rate in _squash(dropped) or _SELLER_DELAY_RE.search(node["value"])):
        return
    fields["breach_interest_rate_text"] = {
        "value": None,
        "raw_value": node["value"],
        "src": f"{node.get('src') or ''}{SELLER_RATE_DROPPED_NOTE}",
    }


# 原文里找不到的抽取值：保留但标「待核实」（审核页与起诉状都按 src 里的「待核实」判定状态）
UNANCHORED_NOTE = "（原文未找到，待核实）"
# 不是从原文摘抄的字段（AI 归纳 / 系统状态），找不到原文是正常的，不标；代码计数的台数（出处带
# CODE_COUNT_MARK）同理：台数回原文要挨着「台 / 部 / 数量」，报告里没有这样的字，按原文未找到标就成了误报，
# 改写出处还会把计数说明换成碰巧写着同一数字的审批表（#231）
_NOT_ANCHORED_KEYS = {"payment_clause_summary", "internet_lookup_status"}
# 只有这两个字段的出处是代码写的计数说明（count_acceptance_units、nodes 的 VGE 计数）；别的字段出处里出现同样字样
# （模型照抄）不跳过核对，否则会连带绕过回原文核对与工商材料判定
_CODE_COUNTED_KEYS = {"elevator_qty_by_acceptance", "elevator_qty_vge"}
# 出处改成实际命中的文件时仍要留下的提醒：它不是原位置描述，是给律师的提示。文字版报告数不出台数时保留的
# 抽取台数常在审批表命中（多是签约台数），合同甲方可能在验收报告等材料里命中，去掉提醒就成了看似正常的值；
# 合同编号格式不对说的是值本身，与在哪份材料命中无关，换了出处照样要留
_KEPT_ON_RELOCATE = (
    INVALID_DATE_NOTE,
    UNCOUNTED_REPORT_HINT,
    UNCLEAR_PIECE_NOTE,
    _OLD_UNCLEAR_PIECE_NOTE,
    _CONTRACT_NO_ODD_NOTE,
)


def _is_anchored(key: str | None, node: dict) -> bool:
    """这个字段值要不要回原文核对（不核对的不加「原文未找到」，也不改写出处）。"""
    if key in _NOT_ANCHORED_KEYS:
        return False
    return not (key in _CODE_COUNTED_KEYS and CODE_COUNT_MARK in str(node.get("src") or ""))


# 字段节点上记模型原本在出处里写的文件名与位置描述（#354，#397 评审，PR #434 维护者决定）：src 里的文件名被锚定改写或
# 补上（模型写的文件没命中、没写文件）时记下，没写文件记 None；位置描述（provenance.cited_spots，如「签章页」「第5页」）
# 改写时随原文件名一并去掉，另记一份。
# 只用在材料面板：同等命中几份材料时，模型写的那份在候选里才标「系统所选」并排第一，按模型写的位置取页；否则系统挑的那份
# （多为按上传顺序，也可能是第一次锚定时唯一的命中）不标（material_location._same_hit_candidates）。字段本身不因此改回：
# 模型写的扫描件补读后才命中时，出处、通道、待核实状态都保持第一次锚定的结论（维护者决定，选 A），合同当事人也一样
# （_resolve_party 不再找模型写的那份）。
# 抽取后与 OCR 补读后各锚定一次，第二次看到的 src 已是第一次改写的结果，所以记下后就留着；节点整个换掉（按需读取用新读到的
# 值覆盖）时随之消失，重新按模型写的出处判断
SRC_FILE_CITED_BY_MODEL = "src_file_cited_by_model"
SRC_SPOT_CITED_BY_MODEL = "src_spot_cited_by_model"
# 升级前的记号：只记了「出处里的文件是系统改写的」（True），没记模型写的是哪份。checkpoint 里的旧节点照旧当作
# 模型写的文件认不出（model_cited_file 返回 None），再锚定时保留它、不补记新键
_SRC_FILE_BY_SYSTEM = "src_file_by_system"
_SRC_REWRITE_MARK_KEYS = (SRC_FILE_CITED_BY_MODEL, SRC_SPOT_CITED_BY_MODEL, _SRC_FILE_BY_SYSTEM)


def _src_rewritten(node: dict) -> bool:
    """出处里的文件名被锚定改写 / 补上过（新键，或升级前的布尔记号）。"""
    return SRC_FILE_CITED_BY_MODEL in node or bool(node.get(_SRC_FILE_BY_SYSTEM))


def model_cited_file(node: dict) -> str | None:
    """模型原本在出处里写的文件名（见 SRC_FILE_CITED_BY_MODEL）；没写文件、或升级前的节点认不出时为 None。"""
    if not _src_rewritten(node):
        return _src_filename(str(node.get("src") or ""))
    return node.get(SRC_FILE_CITED_BY_MODEL)  # 升级前的节点没有这个键：认不出，None


def model_cited_src(node: dict) -> str:
    """模型原本写的出处（文件名 + 位置描述），材料面板给模型写的那份候选取页用；出处没被改写过、或升级前的节点，就是现在的 src。"""
    if SRC_FILE_CITED_BY_MODEL not in node:
        return str(node.get("src") or "")
    name = node[SRC_FILE_CITED_BY_MODEL]
    return f"{f'《{name}》' if name else ''}{node.get(SRC_SPOT_CITED_BY_MODEL) or ''}"


def _with_verified_source(src: str, prov) -> str:
    """
    让 src 与实际命中的出处一致，并按是否命中加 / 去「原文未找到」标记。
    每次重算：抽取后与 OCR 补读后各锚定一次，第二次可能才在 OCR 文本里找到原值。
    出处已写「战略合同条款号未读到，待核实」时与它合成一句，不连写两段待核实（#201 评审）。
    """
    src = _drop_unanchored_note(src)
    if prov.filename is None:
        return _add_unanchored_note(src)
    cited = _src_filename(src)
    if cited is not None and cited != prov.filename:
        # 模型写的是 A 文件，实际在 B 文件命中：来源改成 B，避免出现「审批表第 2 页」这种
        # 文件名与页码对不上的出处。原位置描述属于 A 文件，一并去掉
        kept = [note for note in _KEPT_ON_RELOCATE if note in src]
        src = f"《{prov.filename}》"
        if prov.channel == "ocr":
            src += "（OCR识别，请核实）"
        # 自带括号的说明直接接在文件名后面，不再加分号
        src += "".join(note if note.startswith("（") else f"；{note}" for note in kept)
    elif cited is None:
        # 模型没写文件名（如「合同签订页」）：补上实际命中的文件，出处可追溯，
        # 战略合同把关等按文件判断的规则也能认出来源（#56 复审）
        src = f"《{prov.filename}》{src}"
    written = src_page(src)
    if prov.page is not None and written is not None and written != prov.page:
        # 模型写的那一页没有这个值（值在那一页能命中时锚定会优先取它）：页码改成实际命中页，
        # 审核页出处文字与「材料第 N 页」页码、材料面板跳到的页一致（#120）
        src = replace_src_page(src, prov.page)
    return src


def _drop_cited_types(src: str, files: list[dict]) -> str:
    """
    模型有时照提示词里的材料标题（`build_combined_text`）把出处写成《文件名｜类型》：去掉类型，否则锚定认不出引用的是
    哪份材料，会把出处改成先命中的另一份（常是审批表）。只去真实文件名后面的，文件名本身带「｜」的不动。
    """
    for name in filter(None, (f.get("filename") for f in files)):
        src = re.sub(rf"(《{re.escape(name)})｜[^》]*》", r"\1》", src)
    return src


_CONTRACT_PARTY_KEYS = ("contract_party_a", "contract_party_b")
_PARTY_TITLE = {"contract_party_a": "甲方|买方|需方|发包方|发包人|买受人",
                "contract_party_b": "乙方|卖方|供方|承包方|承包人|出卖人|安装方|安装单位"}
# 称谓与名称之间只许隔着括号内容、别的称谓、固定标签和冒号、下划线这类符号（「甲方（盖章）：单位名称：」）；有别的字
# （「乙方委托……」）或逗号、顿号、句号隔开的，是正文叙述或另一家单位。都在去掉空白、全角转半角后的文字上比
_TITLE_GAP = (rf"(?:\([^()]*\)|{'|'.join(_PARTY_TITLE.values())}|单位名称|公司名称|名称|全称|单位|盖章|公章|签章|签字"
              r"|[^\w()、,。;!?]|_)*")
_BEFORE_NAME_RE = {key: re.compile(rf"(?:{t}){_TITLE_GAP}$") for key, t in _PARTY_TITLE.items()}
_AFTER_NAME_RE = {key: re.compile(rf"\((?:以?下)?(?:简?称)?为?\W*(?:{t})(?!\w)") for key, t in _PARTY_TITLE.items()}


def _beside_party_title(key: str, value: object, files: list[dict]) -> list[dict]:
    """名称紧挨着甲方 / 乙方称谓的材料，每份只留这样的页：前面「甲方（盖章）：」或后面「（以下简称甲方）」。"""
    size = len(literal_hits(str(value), str(value))[0])
    found = []
    for f in files:
        pages = []
        for page in f.get("pages") or [{"page": None, "text": f.get("text")}]:
            text, hits = literal_hits(str(value), page.get("text") or "")
            if any(_BEFORE_NAME_RE[key].search(text[max(0, h - 40) : h]) or _AFTER_NAME_RE[key].match(text, h + size)
                   for h in hits):
                pages.append(page)
        if pages:
            found.append({**f, "pages": pages})
    return found


def _resolve_party(key: str, node: dict, files: list[dict]) -> tuple[Provenance, bool]:
    """
    合同当事人回原文锚定，返回（出处，是否由合同证实）。只取自合同（律师反馈），先看出处写的那份合同（出处被锚定改写 / 补上过的不算，
    那是系统挑的，见 _src_rewritten），再看其他合同：
    - 完整命中，或名称断了行、但紧挨着甲方 / 乙方的称谓：由合同证实。断行只算宽松命中，与审批表的完整命中一起比会输，
      出处被改成审批表，再把关时合同甲方就被悄悄清空（#374）；
    - 断了行又不紧挨称谓：出处仍是合同，不去别的材料里找，但没有证实；
    - 合同里没有：出处写的那份材料里有就照用；审批表里有同名单位的，既不能证明取自合同、也说明多半不是验收报告等
      材料上的单位，标「原文未找到」；其余按实际命中的材料把关。
    """
    value, src = node.get("value"), node.get("src")
    # 出处里的文件是上一次锚定改写 / 补上的（#354）时，不当作模型写的那份去找，也不改去找模型原本写的那份：
    # OCR 补读后再锚定，同等命中几份合同照旧同等命中（否则会变成只命中系统按上传顺序挑的那一份）；模型写的扫描合同补读后才
    # 命中时，出处、状态也保持第一次锚定的结论（PR #434 维护者决定，选 A），模型写的那份只在材料面板候选里标「系统所选」
    cited_name = None if _src_rewritten(node) else _src_filename(str(src or ""))
    cited = [f for f in files if f.get("filename") == cited_name]
    contracts = [f for f in files if f.get("identified_type") == "合同"]
    groups = [[f for f in cited if f in contracts], contracts]
    for group in groups:
        prov = resolve_provenance(value, src, group)
        if prov.anchor_quality != "exact":
            prov = resolve_provenance(value, src, _beside_party_title(key, value, group))
        if prov.filename is not None:
            return prov, True
    others = [f for f in files if f not in contracts]
    for group in [*groups, [f for f in cited if f in others]]:
        prov = resolve_provenance(value, src, group)
        if prov.filename is not None:
            return prov, False
    if resolve_provenance(value, src, [f for f in others if f.get("identified_type") == "审批表"]).filename:
        return Provenance(), False
    return resolve_provenance(value, src, others), False


def enrich_provenance(data: Any, files: list[dict], key: str | None = None) -> None:
    """
    递归遍历 extracted_fields，为每个 FieldValue 补充**已验证**的出处信息：
      page    —— 值回原文逐页锚定得到的真实页码（未命中为 None，不伪造）
      anchor  —— 命中片段（供前端高亮/反幻觉比对）
      anchor_literal —— 命中片段是否按字面出现在原文里（等价命中为 False）；审核工作区只给字面命中的画框（#252）
      channel —— 命中所在文件的来源通道（扫描件 ocr / 文本 text）
      confidence —— 由确定性软信号加权得出的 0-100 分（仅供 UI 排序/默认展开）
      src     —— 改为实际命中的文件（模型没写文件名时补上）；原文找不到时追加「原文未找到，待核实」
      source_file / verified —— 实际命中的文件名（未命中为 None）与是否命中，供规则直接读取（#60）
      src_file_cited_by_model / src_spot_cited_by_model —— src 的文件名由这里改写 / 补上时，记下模型原本写的文件名与
                 位置描述（见 SRC_FILE_CITED_BY_MODEL）

    值保守保留（不因未命中而硬删，避免误删有效值），但未命中一定标「待核实」：
    审核页与起诉状据此提醒律师，不会把模型编造的值当作「正常」写进文书。
    """
    if isinstance(data, dict):
        if "value" in data and "src" in data:
            if data["src"]:
                data["src"] = _drop_cited_types(str(data["src"]), files)
            confirmed = True
            if key in _CONTRACT_PARTY_KEYS:
                prov, confirmed = _resolve_party(key, data, files)
            else:
                prov = resolve_provenance(data.get("value"), data.get("src"), files, field_value_kind(key))
            data["page"] = prov.page
            data["anchor"] = prov.matched_text
            data["anchor_literal"] = prov.anchor_literal
            data["channel"] = prov.channel
            data["confidence"] = compute_confidence(
                ConfidenceSignals(
                    channel=prov.channel, anchor_quality=prov.anchor_quality
                )
            )
            value = data.get("value")
            has_value = value is not None and not (
                isinstance(value, str) and value.strip() == ""
            )
            if has_value and _is_anchored(key, data):
                src = str(data.get("src") or "").replace(f"；{PARTY_UNCONFIRMED_NOTE}", "")
                cited = _src_filename(src)
                data["src"] = _with_verified_source(src, prov)
                if prov.filename is not None and not confirmed:
                    data["src"] += f"；{PARTY_UNCONFIRMED_NOTE}"
                # 结构化出处（#60）：规则读这几项，不解析 src 文字；src 仍是给律师看的说明。
                # 同一个值同等质量地命中几份文件时，来源说不清（选哪份只是按模型的 src 打破平局），
                # source_file 记为 None，命中的文件都列在 source_candidates（#150 评审）
                data["source_candidates"] = list(prov.candidates)
                data["source_file"] = prov.filename if len(prov.candidates) <= 1 else None
                data["verified"] = prov.filename is not None
                # 头一次改写时记下模型写的文件名，之后保留；升级前的旧记号也留着（见 _SRC_FILE_BY_SYSTEM）
                rewritten = prov.filename is not None and cited != prov.filename
                if rewritten and not _src_rewritten(data):
                    data[SRC_FILE_CITED_BY_MODEL] = cited
                    data[SRC_SPOT_CITED_BY_MODEL] = cited_spots(src)
            else:
                for k in ("source_file", "source_candidates", "verified", *_SRC_REWRITE_MARK_KEYS):
                    data.pop(k, None)
            return
        for k, v in data.items():
            enrich_provenance(v, files, k)
    elif isinstance(data, list):
        for item in data:
            enrich_provenance(item, files, key)
