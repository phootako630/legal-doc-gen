# ④ 起诉状模板渲染：结构化字段 → 起诉状全文（确定性填槽，非 LLM 自由生成）
#
# 设计意图（对应 AGENTS.md「模板渲染，不自由生成」）：
#   起诉状是固定法律格式，由结构化字段 + 模板确定性渲染，LLM 不写全文。
#   标注规则由代码按字段 status 贴，稳定可控：
#     value 为空       → 【待补充】
#     冲突字段         → 【高亮冲突：<值>】
#     OCR/扫描来源     → ⚠️ 待核实：<值>
#     正常             → 直接写入
#   格式对齐律师诉状模板：金额只出阿拉伯数字（模板自带「¥…元」），日期写 2024年2月26日。
#   逾期利息标准、管辖法院辖区为派生字段（derived_fields），缺则渲染时补推。
#   冲突状态由本模块重跑 validators.run_all_checks 自行判定（律师改后即时反映），
#   不依赖前端传入；字段预处理（prepare_fields）与审核页重算校验（services/review_checks.py）共用，
#   保证与审核页「系统核对」一致（#216）。
from __future__ import annotations

import re

from app.services.derived_fields import (
    CLAUSE_QUOTED_HINT,
    CONTRACT_UNCLEAR_HINT,
    OCR_BUDGET_HINT,
    apply_derived_fields,
    dispute_not_agreed,
    is_arbitration_application,
    is_daily_amount_penalty,
    is_lump_sum_penalty,
    lacking_basis_note,
)
from app.services.lawyer_source import without_old_location
from app.services.ocr_source import is_ocr_src
from app.services.page_reads import page_failures
from app.services.prompt_loader import load_prompt
from app.services.validators import parse_amount, parse_date, run_all_checks

# ── 金额 → 人民币大写 ─────────────────────────────────────────────────────────
_DIGITS = "零壹贰叁肆伍陆柒捌玖"
_SMALL_UNITS = ["", "拾", "佰", "仟"]  # 个/十/百/千
_SECTION_UNITS = ["", "万", "亿", "兆", "京"]  # 每 4 位一节


def _four_to_chinese(section: int) -> str:
    """把 0–9999 的一节转成大写（内部零折叠为单个「零」，无首尾多余零）。"""
    if section == 0:
        return ""
    digits = [
        (section // 1000) % 10,
        (section // 100) % 10,
        (section // 10) % 10,
        section % 10,
    ]  # 千 百 十 个
    result = ""
    pending_zero = False
    for i, d in enumerate(digits):
        unit = _SMALL_UNITS[3 - i]
        if d == 0:
            if result:  # 前面已有数字才可能需要补零
                pending_zero = True
        else:
            if pending_zero:
                result += "零"
                pending_zero = False
            result += _DIGITS[d] + unit
    return result


def _int_to_chinese(num: int) -> str:
    """非负整数转人民币大写（不含「元」）。"""
    if num == 0:
        return "零"
    sections: list[int] = []  # 由低位到高位，每节 4 位
    while num > 0:
        sections.append(num % 10000)
        num //= 10000

    parts: list[str] = []
    last_printed_idx: int | None = None
    for idx in range(len(sections) - 1, -1, -1):
        sec = sections[idx]
        if sec == 0:
            continue
        # 高节与低节之间：跨过整零节，或低节千位为 0（sec<1000），都需补一个「零」
        if last_printed_idx is not None and (last_printed_idx - idx > 1 or sec < 1000):
            parts.append("零")
        parts.append(_four_to_chinese(sec) + _SECTION_UNITS[idx])
        last_printed_idx = idx
    return "".join(parts)


def amount_to_chinese_rmb(amount: object) -> str | None:
    """
    金额转人民币大写，如 256266.8 → 贰拾伍万陆仟贰佰陆拾陆元捌角。
    解析失败返回 None。按分（两位小数）处理，规避浮点误差。
    """
    num = parse_amount(amount)
    if num is None:
        return None
    if num < 0:
        inner = amount_to_chinese_rmb(-num)
        return f"负{inner}" if inner else None

    cents = round(num * 100)
    yuan, jiao, fen = cents // 100, (cents // 10) % 10, cents % 10

    if cents == 0:
        return "零元整"

    result = _int_to_chinese(yuan) + "元" if yuan > 0 else ""
    if jiao == 0 and fen == 0:
        result += "整"
    else:
        if jiao > 0:
            result += _DIGITS[jiao] + "角"
        elif yuan > 0:
            result += "零"  # 元与分之间需补零
        if fen > 0:
            result += _DIGITS[fen] + "分"
    return result


# ── 单字段基础显示串（未贴状态标注前）───────────────────────────────────────
_AMOUNT_KEYS = {"total_amount", "paid_amount", "unpaid_amount", "claim_amount"}
# 违约金金额自带「¥…元」：待核实标注放在整个金额前（「⚠️ 待核实：¥5000元」）
_YUAN_KEYS = {"penalty_amount"}
_DATE_KEYS = {
    "contract_sign_date",
    "acceptance_latest_date",
    "penalty_start_date",
    "penalty_until_date",
}
# 台数：模板在填空后面自带「台」（「安装{{elevator_qty_contract}}台电梯」），见 _strip_qty_unit
_QTY_KEYS = {"elevator_qty", "elevator_qty_contract"}
_QTY_UNIT_RE = re.compile(r"[台\s]+$")


def _format_arabic(num: float) -> str:
    """金额格式化：按分（两位小数）呈现后去掉多余的尾零与小数点。

    不用 f"{num:g}"——其默认 6 位有效数字会把 256266.8 误舍成 256267。
    """
    return f"{num:.2f}".rstrip("0").rstrip(".")


# 条款摘录后接模板自带的「。」，去掉摘录末尾标点避免「。。」
_CLAUSE_TEXT_KEYS = {
    "payment_clause_text",
    "payment_clause_summary",
    "payment_cite_text",
    "dispute_clause_text",
}
_TRAILING_PUNCT = "。；;，,.、 \n"
# 各种换行（含 Word 软回车、分页符、Unicode 行 / 段分隔符）。去条目编号与去换行须认同一组：
# 编号先去、换行后去，漏认一种就会把「100000↵2. 」拼成「1000002.」
_BREAKS = "\r\n\x0b\x0c\x85\u2028\u2029"
# 句中出现的条目编号（「1. 进度款：…；2. 验收款：…」）：起诉状里是连贯的一句话，去掉编号
_ITEM_NO_RE = re.compile(rf"(?:^|(?<=[。；;{_BREAKS}]))\s*\d{{1,2}}\s*[.、．]\s*(?!\d)")
_CJK = "\u4e00-\u9fa5\u3000-\u303f\uff00-\uffef"
# 与汉字/中文标点相邻的空白（OCR 常插入：「总价的 20%」「30 个工作日」）
_SPACE_NEAR_CJK_RE = re.compile(f"(?<=[{_CJK}])\\s+|\\s+(?=[{_CJK}])")
_LINE_BREAK_RE = re.compile(rf"\s*[{_BREAKS}]\s*")
# 换行挨着这些字符时直接接上；_CJK 不含破折号、省略号和引号，另补
_NO_SPACE_BESIDE_RE = re.compile(f"[{_CJK}—…“”‘’]")
# 填写值里不该有的字符，判空之前就去掉：⟦⟧ 是本模块的填空标记；控制字符 Word 写不进去；软连字符、零宽字符、
# 方向控制符看不见，只剩它们时应算缺失。\x0b、\x0c 是换行（见 _BREAKS），不在这里删
_DROP_RE = re.compile(
    "[⟦⟧\x00-\x08\x0e-\x1f\u00ad\u061c\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\ud800-\udfff\ufffe\uffff]"
)


def _one_line(text: str) -> str:
    """
    填写值并成一行：模板每行就是一段，值里的换行（审核页粘贴、识别断行）不该多出一段。
    换行两侧都不是中文时补一个空格，免得两个号码或单词拼成一个。
    """
    text = _DROP_RE.sub("", text).strip()

    def _join(m: re.Match[str]) -> str:
        beside = text[m.start() - 1] + text[m.end()]
        return "" if _NO_SPACE_BESIDE_RE.search(beside) else " "

    return _LINE_BREAK_RE.sub(_join, text)


def _tidy_clause(text: str) -> str:
    """条款摘录整理为起诉状正文里的一句话：去换行、去条目编号、去 OCR 插入的空格。"""
    text = _ITEM_NO_RE.sub("", _DROP_RE.sub("", text).strip())
    text = _LINE_BREAK_RE.sub("", text)
    text = _SPACE_NEAR_CJK_RE.sub("", text)
    return text.rstrip(_TRAILING_PUNCT)


def _strip_qty_unit(text: str) -> str:
    """
    去掉台数末尾的「台」，免得接上模板自带的「台」写成「13台台电梯」（#561）；字段里仍是律师填的原值。
    只去末尾的字，不用 parse_qty 取数：它会把「13或15」拼成 1315。只填了「台」的去完为空，按缺失写【待补充】。
    「13台（含1台VGE）」这类末尾不是「台」的照原样写。
    """
    return _QTY_UNIT_RE.sub("", text)


def _base_display(key: str, value: object) -> str:
    """按字段类型生成基础显示串：金额取数字（模板自带 ¥/元）、日期规整、台数去末尾「台」、条款去尾标点。"""
    if key in _AMOUNT_KEYS | _YUAN_KEYS:
        num = parse_amount(value)
        if num is not None:
            text = _format_arabic(num)
            return f"¥{text}元" if key in _YUAN_KEYS else text
    elif key in _DATE_KEYS:
        d = parse_date(value)
        if d is not None:
            return f"{d[0]}年{d[1]}月{d[2]}日"
    elif key in _CLAUSE_TEXT_KEYS:
        return _tidy_clause(str(value))
    elif key in _QTY_KEYS:
        return _strip_qty_unit(_one_line(str(value)))
    return _one_line(str(value))


# ── 状态标注（代码按 status 贴，非 LLM）──────────────────────────────────────
def _uncertain_src(src: object) -> bool:
    """
    出处标了待核实：OCR / 扫描识别（只看《文件名》之外的标记，文件名含「扫描件」「(OCR)」的文字版材料
    不算，#205），或出处写了「待核实」（推定值等；照旧查整段出处）。
    """
    return is_ocr_src(src) or "待核实" in str(src or "")


def _conflict_field_keys(fields: dict) -> set[str]:
    """
    对已预处理（prepare_fields）的字段重跑确定性校验，收集处于冲突的字段 key。与审核页口径一致：
    审核页重算（review_checks.recheck）同样先 prepare_fields 再 run_all_checks，
    前端按同一规则（build-review-fields.ts 的 collectConflictKeys）标冲突。
    """
    keys: set[str] = set()
    for c in run_all_checks(fields):
        if c.is_conflict:
            keys.update(c.related_fields)
            if c.key == "qty_consistency":
                keys.add("elevator_qty")  # 展示字段为最终台数
    return keys


def _contacts_display(contacts: object) -> str:
    """
    联系人列表 → 「张三 13800000000」，多人以「；」分隔；任一项来自 OCR 则整体标待核实。
    取哪一栏见抽取提示词 `contacts`（律师未明确，待确认单（十一）第 17 题）。
    """
    parts: list[str] = []
    uncertain = False
    for c in contacts if isinstance(contacts, list) else []:
        if not isinstance(c, dict):
            continue
        vals = []
        for sub in ("name", "phone"):
            node = c.get(sub)
            if isinstance(node, dict):
                v = node.get("value")
                if _uncertain_src(node.get("src")):
                    uncertain = uncertain or v is not None
            else:
                v = node
            text = "" if v is None else _one_line(str(v))
            if text:
                vals.append(text)
        if vals:
            parts.append(" ".join(vals))
    if not parts:
        return _MISSING_MARK
    text = "；".join(parts)
    return f"{UNCERTAIN_MARK}{text}" if uncertain else text


# 随合同类型切换的模板措辞（安装/供货、安装价格/产品价格、违约金/逾期付款利息）：
# 写出措辞时不是填空，不计入就绪度，带待核实 / 冲突标注的才标黄（#571，见 _is_highlighted）；认不出、留成【待补充】时才算填空
# （#409，见 _is_fill）
_WORDING_KEYS = {"contract_action", "price_term", "plaintiff_rep_label", "interest_term", "debt_term"}
# 可有可无的句子 / 括注（违约条款引用、已付与欠款的比例或算式）：规则判定不需要时为空，
# 渲染为空串，不算【待补充】，也不计入就绪度（上限值为 None 是认不全、不是不需要，见 _annotate）
_OPTIONAL_KEYS = {
    "breach_clause_sentence",
    "paid_note",
    "unpaid_note",
    "penalty_cap",
    "warranty_expiry_sentence",  # 欠款含质保金时写「根据合同第X条约定，案涉电梯质保期已经届满」（核对表 Q42 / Q43）
    "supplement_sentence",  # 有补充协议时才写（确认单（五）第 8 题）
    "contract_total_breakdown",  # 一体化合同括注设备款 + 安装款（确认单（六）第 6 题）
}

# 约定仲裁时整篇改为仲裁申请书（律师补充确认单第 6 题）。只替换模板的固定文字，不动填入的值
# （值里系统写出的称谓由 derived_fields._party_terms 选，照抄的原文不改）。
# 按顺序替换，「原、被告」须先于单独的「原告」「被告」。
_ARBITRATION_TERMS: list[tuple[str, str]] = [
    ("民 事 起 诉 状", "仲 裁 申 请 书"),
    ("诉讼请求", "仲裁请求"),
    ("诉讼费用", "仲裁费用"),
    ("提起诉讼", "提请仲裁"),
    # 第三轮确认单第 15 题：须在「贵院」「判」等单字替换之前
    ("自起诉之日起", "自申请仲裁之日起"),
    ("诉至贵院", "提请贵委仲裁"),
    ("祈判如所请", "祈裁如所请"),
    ("贵院", "贵委"),
    ("判决", "裁决"),
    ("判令", "裁决"),
    ("原、被告", "申请人、被申请人"),
    ("原告", "申请人"),
    ("被告", "被申请人"),
]


def to_arbitration_template(template: str) -> str:
    """把起诉状模板的固定措辞换成仲裁申请书措辞；占位符 {{…}} 原样保留。"""
    parts = re.split(r"(\{\{\w+\}\})", template)
    for i, part in enumerate(parts):
        if part.startswith("{{"):
            continue
        for old, new in _ARBITRATION_TERMS:
            part = part.replace(old, new)
        parts[i] = part
    return "".join(parts)


# 主字段缺失时改用的字段：付款条款默认写 AI 归纳，没有归纳时退回合同原文（律师确认单第 8 题）
_FALLBACK_KEYS = {"payment_clause_summary": "payment_clause_text"}
# 填空值的包裹标记（mark_fills=True 时）：网页预览和 Word 文件据此把填空处标黄（律师确认单第 19 题）
FILL_OPEN, FILL_CLOSE = "⟦", "⟧"
# 审核阶段的提示字样：冲突标记包住整个填空值，待核实标记写在值前面；导出 Word 时去掉（complaint_docx）
CONFLICT_OPEN, CONFLICT_CLOSE = "【高亮冲突：", "】"
UNCERTAIN_MARK = "⚠️ 待核实："
# 缺失字段在正文中的字面提示（预览页按此统计「N 处待补充」）
_MISSING_MARK = "【待补充】"


# 以「，」开头的质保期句：待核实标记放在逗号之后（不夹在上一句与逗号之间）；句中有【待补充】时
# 每段前都带标记，预览高亮（遇「【」截止）才覆盖整句（#199 评审）。导出 Word 时标记一律去掉
_SEGMENT_MARKED_KEYS = {"warranty_expiry_sentence"}


def _mark_uncertain(key: str, base: str) -> str:
    if key not in _SEGMENT_MARKED_KEYS:
        return f"{UNCERTAIN_MARK}{base}"
    lead = "，" if base.startswith("，") else ""
    parts = base[len(lead) :].split(_MISSING_MARK)
    return lead + _MISSING_MARK.join(f"{UNCERTAIN_MARK}{part}" if part else "" for part in parts)


def _annotate(key: str, fields: dict, conflict_keys: set[str]) -> str:
    """对单个占位符按字段状态返回带标注的显示串。"""
    if key == "contacts":
        return _contacts_display(fields.get("contacts"))
    fallback = _FALLBACK_KEYS.get(key)
    if fallback and _is_blank(fields.get(key)) and not _is_blank(fields.get(fallback)):
        key = fallback
    node = fields.get(key)
    if isinstance(node, dict):
        value = node.get("value")
        src = str(node.get("src") or "")
    else:
        value, src = node, ""

    # 按整理后的文字判缺失，正文不能留空：值里只有空白或看不见的字符；条款摘录另会去掉编号和末尾标点、台数去掉末尾的「台」，只剩这些也算
    base = "" if value is None else _base_display(key, value)
    if not base:
        if key == "penalty_cap" and value is None:
            return f"，上限为{_MISSING_MARK}"  # 合同约定了上限、写法认不全（penalty_cap_field）：留给律师，不悄悄少写
        if key in _OPTIONAL_KEYS:
            return ""  # 规则判定此句不需要，或律师清空
        if CONTRACT_UNCLEAR_HINT in src:
            limit = f"；{OCR_BUDGET_HINT}，可能未读到" if OCR_BUDGET_HINT in src else ""
            return f"{_MISSING_MARK}（{CONTRACT_UNCLEAR_HINT}，请核对{limit}）"
        if failed := page_failures(src):
            limit = f"；{OCR_BUDGET_HINT}" if OCR_BUDGET_HINT in src else ""
            return f"{_MISSING_MARK}（{failed}{limit}，请查看上传材料）"
        if OCR_BUDGET_HINT in src:
            # 页数用完没读到：说明原因，免得律师当成「合同没约定」（#71）
            return f"{_MISSING_MARK}（{OCR_BUDGET_HINT}，可能未读到，请查看上传材料）"
        if CLAUSE_QUOTED_HINT in src:
            return f"{_MISSING_MARK}（未取得该条款的合同原文，请查看合同）"
        return _MISSING_MARK  # 缺失：字面提示，留给律师手填

    if key == "penalty_cap":
        base = "，" + base.lstrip("，, ")  # 律师填写时常不写开头的逗号
    if key in conflict_keys:
        return f"{CONFLICT_OPEN}{base}{CONFLICT_CLOSE}"
    if _uncertain_src(src):
        return _mark_uncertain(key, base)
    return base


def _is_fill(key: str, text: str) -> bool:
    """
    占位符写出来的字（_annotate 的结果）算不算填空：就绪度（fill_status）按这里，标黄见 _is_highlighted。
    可选句不写时不算，措辞类只有留空才算。
    """
    return _MISSING_MARK in text if key in _WORDING_KEYS else bool(text)


def _is_highlighted(key: str, text: str) -> bool:
    """
    占位符写出来的字要不要标黄：填空都标；措辞类写了出来、但带待核实或冲突标注的也标（#571）——下载的 Word 会去掉标注，
    不标黄律师就看不出这处要核对。它不是填空，就绪度的填空数与缺项不算它，两者口径由此不同。
    """
    return _is_fill(key, text) or text.startswith((UNCERTAIN_MARK, CONFLICT_OPEN))


def _is_blank(node: object) -> bool:
    value = node.get("value") if isinstance(node, dict) else node
    return value is None or (isinstance(value, str) and value.strip() == "")


# ── 主入口 ────────────────────────────────────────────────────────────────────
_PLACEHOLDER_RE = re.compile(r"\{\{(\w+)\}\}")


# 按利率持续计付的写法；违约金为固定金额 / 一次性比例时整段换成违约金金额「¥X元」
# （律师确认单（四）第 1 题）。须在换仲裁措辞之前替换（仲裁会改掉「自起诉之日起」）
_PERIODIC_CALC = (
    "（以¥{{claim_amount}}元为基数，自起诉之日起，按照{{interest_rate_basis}}"
    "计至实际付清之日止{{penalty_cap}}）"
)
_LUMP_SUM_CALC = "{{penalty_amount}}"
# 争议条款引用半句（模板「依据案涉合同{{dispute_clause_location}}约定，{{dispute_clause_text}}。{{jurisdiction_text}}」）
_DISPUTE_CITE = "依据案涉合同{{dispute_clause_location}}约定，{{dispute_clause_text}}。"
# 按日计付的固定金额违约金（补充答复 Q6）
_DAILY_CALC = (
    "{{penalty_amount}}（自{{penalty_start_date}}起，按照{{penalty_daily_text}}"
    "计至实际付清之日止，暂计至{{penalty_until_date}}）"
)


def prepare_fields(fields: dict, edited_key: str | None = None) -> dict:
    """
    渲染与审核页重算校验共用的字段预处理：在副本上按律师规则补推派生字段（原告、台数、利息、管辖、付款比例等），
    不改调用方数据。起诉状判冲突与审核页面板用同一份字段，两边结论才一致（#216）；审核页显示的重推结果也取自这里（#422）。
    edited_key 只在审核页看律师改过的字段的来源时给，见 apply_derived_fields。
    """
    return apply_derived_fields({key: without_old_location(node) for key, node in fields.items()}, edited_key)


def _prepare(fields: dict, template: str | None) -> tuple[dict, str]:
    """渲染前准备：补推派生字段（prepare_fields）；按违约金类型和是否仲裁换措辞。"""
    if template is None:
        # load_prompt 不传变量时原样返回模板（占位符保留）
        template = load_prompt("complaint-template.md")
    fields = prepare_fields(fields)
    if is_lump_sum_penalty(fields):
        template = template.replace(_PERIODIC_CALC, _LUMP_SUM_CALC)
    elif is_daily_amount_penalty(fields):
        template = template.replace(_PERIODIC_CALC, _DAILY_CALC)
    if dispute_not_agreed(fields):
        # 合同没有争议条款：只写依民诉法第二十四条的管辖句，不写「依据案涉合同【待补充】约定，【待补充】。」
        template = template.replace(_DISPUTE_CITE, "")
    if is_arbitration_application(fields):
        template = to_arbitration_template(template)
    return fields, template


def fill_status(
    fields: dict, template: str | None = None
) -> tuple[list[str], set[str]]:
    """返回 (模板中的填空字段，去重保序；其中会渲染成【待补充】的字段)。

    供「起诉状就绪度」使用：与预览页统计的【待补充】口径一致。措辞类占位符（安装/供货等）
    写出措辞时不计入（带待核实 / 冲突标注、正文标黄的也不计入，见 _is_highlighted），留成【待补充】时计入填空与缺项。
    """
    fields, template = _prepare(fields, template)
    texts = {k: _annotate(k, fields, set()) for k in _PLACEHOLDER_RE.findall(template)}
    keys = [k for k, text in texts.items() if _is_fill(k, text)]
    return keys, {k for k in keys if _MISSING_MARK in texts[k]}


def missing_fields(fields: dict, template: str | None = None) -> dict[str, str]:
    """
    正文里写着【待补充】的填空 → 它的出处（为什么留空），按在正文里第一次出现的先后。出处没写的，缺上游字段才推不出的
    写明缺哪一项（只写在这里，不写回字段，免得审核页多出原来没有的行），其余为空串。
    值里夹着【待补充】的（如管辖句）也算。只给预览页的提醒面板用（#422），不写进起诉状。
    列出的字段与 fill_status 的 missing 相同，这里另带出处和先后。
    """
    fields, template = _prepare(fields, template)
    out: dict[str, str] = {}
    for key in _PLACEHOLDER_RE.findall(template):
        if key not in out and _MISSING_MARK in _annotate(key, fields, set()):
            node = fields.get(key)
            src = str(node.get("src") or "").strip() if isinstance(node, dict) else ""
            out[key] = src or lacking_basis_note(fields, key)
    return out


def render_complaint(
    fields: dict, template: str | None = None, mark_fills: bool = False
) -> str:
    """
    将律师确认的字段渲染为起诉状全文（确定性填槽 + 代码贴标注）。
    模板中未知/缺失的占位符一律填 【待补充】（落款日期由律师手写，模板留空）。
    mark_fills=True 时每个填空值包在 ⟦…⟧ 里，供前端预览与 Word 导出标黄；措辞类带待核实 / 冲突标注的也包，见 _is_highlighted。
    """
    fields, template = _prepare(fields, template)
    conflict_keys = _conflict_field_keys(fields)

    def _repl(m: re.Match[str]) -> str:
        key = m.group(1)
        text = _annotate(key, fields, conflict_keys)
        if mark_fills and _is_highlighted(key, text):
            return f"{FILL_OPEN}{text}{FILL_CLOSE}"
        return text

    return _PLACEHOLDER_RE.sub(_repl, template).strip()


def placeholder_texts(fields: dict) -> list[tuple[str, str]]:
    """
    模板里的占位符按先后各写成什么：（字段，带标注的文字），同一字段写几处就有几项，写成空的也在内。
    全文里只看得到【待补充】几个字，靠它认出某一处是哪个字段。
    """
    fields, template = _prepare(fields, None)
    conflict_keys = _conflict_field_keys(fields)
    return [(key, _annotate(key, fields, conflict_keys)) for key in _PLACEHOLDER_RE.findall(template)]


def rendered_paragraph(fields: dict, key: str) -> str | None:
    """
    起诉状里含 {{key}} 的那一段，渲染方式同 render_complaint；模板里没有这个占位符时 None。
    eval 的 LLM 裁判用它按律师读到的整段比对：管辖句、付款引用句前面的「依据案涉合同第 X 条约定」
    写在模板里、不在字段值里，只拿字段比会误判成缺了条款引用（#90 校准）。
    """
    marker = "{{" + key + "}}"
    line = next((ln for ln in load_prompt("complaint-template.md").splitlines() if marker in ln), None)
    return render_complaint(fields, template=line) if line else None
