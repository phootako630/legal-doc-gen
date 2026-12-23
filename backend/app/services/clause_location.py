# 条款位置的确定性兜底（#142）：模型对同一份合同时而写「第十二条」、时而写「第12.1条」，起诉状引用的条款号
# 不能取决于这次怎么写。按需 OCR 补读完合同后，用代码对照条款原文所在页：
#   - 细化到子项：条款原文在页里前面紧跟子项编号（「12.1 所有因本合同……」），而位置只写到条（「第十二条」
#     或「第12条」），且编号对得上（十二 ↔ 12）→「第12.1条」；
#   - 中文数字条号：合同自己用阿拉伯数字编子项（行首「6.1」）或正文写「第6条」时，「第六条」→「第6条」；
#     争议条款转引战略合同的组合位置「第二条及战略合同第10条」：唯一一份写有转引句的主合同里，转引条款号
#     原文写作阿拉伯数字「2」时前半改为「第2条」；
#   - 只写最细一级（#284）：「第十四条第14.1条」上级条号与子项编号是同一条时写「第14.1条」，组合位置（「…及…」、
#     战略合同转引）逐段处理；上下级不同号、「第二条第2.2款」这类款 / 项不改。违约句另用 derived_fields.finest_clause_no
#     的原规则（上下级不同号也精简、款 / 项也改写成条），两边口径不完全相同，统一见 #292。
# 只认条款原文出处那份文件（与那一页）；编号对不上、原文找不到或命中不止一处时不改；原值留在出处里。律师改过的不动。
from __future__ import annotations

import re

from app.services.cn_numerals import cn_int as _cn_int
from app.services.extraction import strategic_ref_numbers
from app.services.lawyer_source import is_lawyer_confirmed

# (位置字段, 条款原文字段, 中文名)
CLAUSE_PAIRS = (
    ("dispute_clause_location", "dispute_clause_text", "争议条款"),
    ("payment_clause_location", "payment_clause_text", "付款条款"),
)
_ARTICLE_RE = re.compile(r"^第\s*([一二三四五六七八九十两\d]{1,4})\s*条$")
_SRC_FILE_RE = re.compile(r"《([^》]+)》")
_SRC_PAGE_RE = re.compile(r"》第(\d+)页")
_NOISE_RE = re.compile(r"[\s|*#>]|<[^>]+>")
_PROBE_LEN = 30  # 用条款原文开头这么多个字回页里定位（不足则用全文），须唯一命中
_SUB_AT_LINE_START_RE = re.compile(r"(\d{1,2}[.．]\d{1,2})[、.．:：]?$")
# 争议条款转引战略合同的组合位置：前半是主合同条号（中文数字），后半原样保留
_STRATEGIC_COMBO_RE = re.compile(r"^第\s*([一二三四五六七八九十两]{1,4})\s*条(及战略合同第.+条)$")


def _compact(text: str) -> str:
    return _NOISE_RE.sub("", text or "")


def _source_pages(files: list[dict], src: str) -> list[dict] | None:
    """
    条款原文出处指向的那份文件（出处写了页码时只取那一页）；《文件名》对不上任何上传文件时返回 None，
    不拿别的合同当依据（#147 评审）。
    """
    m = _SRC_FILE_RE.search(src)
    f = next((f for f in files if m and f.get("filename") == m.group(1)), None)
    if f is None:
        return None
    pages = f.get("pages") or [{"page": None, "text": f.get("text") or ""}]
    page = _SRC_PAGE_RE.search(src)
    if page:
        pages = [p for p in pages if p.get("page") == int(page.group(1))] or pages
    return pages


def _sub_number_before(pages: list[dict], clause: str) -> str | None:
    """
    条款原文在页里前面紧跟、且位于行首的子项编号（「12.1」）。原文开头须在这些页里只命中一处，
    否则（如 12.1、12.2 开头相同）不判断，返回 None（#147 评审）。
    """
    probe = _compact(clause)[:_PROBE_LEN]
    if len(probe) < 6:
        return None
    hits: list[str | None] = []
    for pg in pages:
        lines = [_compact(line) for line in (pg.get("text") or "").splitlines()]
        flat, starts = "", set()
        for line in lines:
            starts.add(len(flat))
            flat += line
        at = flat.find(probe)
        while at >= 0:
            m = _SUB_AT_LINE_START_RE.search(flat[max(at - 10, 0) : at])
            begin = at - len(m.group(0)) if m else -1
            hits.append(m.group(1).replace("．", ".") if m and begin in starts else None)
            at = flat.find(probe, at + 1)
    return hits[0] if len(hits) == 1 else None


def _uses_arabic(pages: list[dict], n: int) -> bool:
    """同一份合同自己用阿拉伯数字写这一条：行首有「n.1」这样的子项，或正文写着「第n条」。"""
    sub = re.compile(rf"(?m)^\s*(?:\|\s*)?{n}[.．]\d")
    art = re.compile(rf"第\s*{n}\s*条")
    return any(sub.search(p.get("text") or "") or art.search(p.get("text") or "") for p in pages)


# 「第十四条第14.1条」：上级条号 + 子项编号（子项可再分级「14.1.2」）
_PARENT_AND_SUB_RE = re.compile(
    r"第\s*([一二三四五六七八九十百两零〇\d]{1,4})\s*条\s*第\s*(\d{1,3})[.．](\d{1,3}(?:[.．]\d{1,3})*)\s*条"
)


def _finest_segments(raw: str) -> str:
    """
    「第十四条第14.1条」→「第14.1条」：上级条号（中文或阿拉伯数字）与子项编号的首段是同一条时去掉上级，
    只写最细一级（确认单（五）第 13 题）。逐段替换，组合位置「第十四条第14.1条及第六条第6.3条」、
    战略合同转引「第二条第2.1条及战略合同第十条第10.1条」各段分别处理；两级对不上（「第十四条第13.1条」）、
    写成款 / 项（「第二条第2.2款」）的不改。违约句用的 finest_clause_no 不要求上下级同号、款 / 项也改成条，
    比这里宽，两处口径的统一见 #292。
    """

    def repl(m: re.Match[str]) -> str:
        if _cn_int(m.group(1)) != int(m.group(2)):
            return m.group(0)
        return f"第{m.group(2)}.{m.group(3).replace('．', '.')}条"

    return _PARENT_AND_SUB_RE.sub(repl, raw)


_AMBIGUOUS_MAIN_NOTE = "主合同不止一份写有「争议按战略合同执行」，条款号写法未改，请律师核对"


def _refine_strategic_combo(loc: dict, raw: str, files: list[dict]) -> None:
    """
    「第二条及战略合同第10条」：前半是主合同转引句所在条款。锁定写有转引句的那份主合同（只认一份；
    不止一份时不改、提示核对，#178 评审），它的转引句条款号原文就写作阿拉伯数字「2」时改为「第2条」。
    条款号是按扫描页列表顺序推算的（原文没有编号）、或原文写的是「第二条」时不改。
    """
    m = _STRATEGIC_COMBO_RE.match(raw)
    n = _cn_int(m.group(1)) if m else None
    if not n:
        return
    refs = strategic_ref_numbers(files)
    if len(refs) > 1:
        if _AMBIGUOUS_MAIN_NOTE not in str(loc.get("src") or ""):
            loc["src"] = f"{loc.get('src') or ''}（{_AMBIGUOUS_MAIN_NOTE}）"
        return
    if not refs:
        return
    filename, no, guessed = refs[0]
    if guessed or not no or not no.isdigit() or int(no) != n:
        return
    loc["value"] = f"第{n}条{m.group(2)}"
    loc["src"] = f"{loc.get('src') or ''}（原写作「{raw}」，《{filename}》转引条款写作「{no}」，按代码核对改写）"
    loc.pop("anchor", None)
    loc.pop("anchor_literal", None)


def refine_clause_locations(fields: dict, files: list[dict]) -> None:
    """
    争议条款、付款条款的位置按文件头的规则统一写法（complaint-rules「条款号写法兜底」），改了的在出处写原值、不标待核实。
    「只写最细一级」逐段做，不看条款原文：原文没读到、出处对不上上传文件时也照做。
    细化到子项和中文数字改阿拉伯数字，只对整个位置就是一个「第X条」的做：「第六条及第七条」「第六条（付款方式）」
    「第六条第（一）款」照旧；是否用阿拉伯数字编号只看这一条自己（`_uses_arabic`），别的条写「7.1」不影响「第六条」；
    条款原文没读到、出处对不上上传文件时，这两步不做。转引战略合同的组合位置（「第二条及战略合同第10条」）
    前半改阿拉伯数字另见 `_refine_strategic_combo`。
    """
    for loc_key, text_key, label in CLAUSE_PAIRS:
        loc = fields.get(loc_key)
        if not isinstance(loc, dict) or is_lawyer_confirmed(loc):
            continue
        raw = str(loc.get("value") or "").strip()
        finest = _finest_segments(raw)
        if finest != raw:
            loc["value"] = finest
            loc["src"] = f"{loc.get('src') or ''}（原写作「{raw}」，上级条号与子项编号是同一条，只写最细一级，按代码核对改写）"
            loc.pop("anchor", None)
            loc.pop("anchor_literal", None)
            raw = finest
        text = fields.get(text_key)
        if not (isinstance(text, dict) and text.get("value")):
            continue
        if loc_key == "dispute_clause_location" and _STRATEGIC_COMBO_RE.match(raw):
            _refine_strategic_combo(loc, raw, files)
            continue
        m = _ARTICLE_RE.match(raw)
        n = _cn_int(m.group(1)) if m else None
        if not n:
            continue
        src = str(text.get("src") or "")
        pages = _source_pages(files, src)
        if pages is None:
            continue  # 出处对不上上传文件：不确定，不改
        sub = _sub_number_before(pages, str(text["value"]))
        whole = _source_pages(files, re.sub(r"》第\d+页", "》", src)) or pages
        if sub and int(sub.split(".")[0]) == n:
            value, why = f"第{sub}条", f"{label}原文前的子项编号为「{sub}」"
        elif not m.group(1).isdigit() and _uses_arabic(whole, n):
            value, why = f"第{n}条", "合同用阿拉伯数字编条款"
        else:
            continue
        if value == raw:
            continue
        loc["value"] = value
        loc["src"] = f"{loc.get('src') or ''}（原写作「{raw}」，{why}，按代码核对改写）"
        loc.pop("anchor", None)
        loc.pop("anchor_literal", None)
