# 合同条款出自哪份材料（#366）：审批表的沟通说明常引述合同里的一条，合同是扫描件、抽取时还没正文时，模型会把这一条
# 当成合同条款全文填进来；字段有了值，按需 OCR 就不再从合同里补，起诉状引用的也不是合同原文。抽取并锚定之后按来源把关
# （`drop_quoted_clauses`），由 extract_node 调用；取自引述的字段随后由按需读取从合同里重新取。
from __future__ import annotations

import re

from app.services.clause_absence import BREACH_KEYS, cited_names
from app.services.derived_fields import CLAUSE_QUOTED_HINT
from app.services.extraction import field_source_file, is_missing, is_registry_file

_DISPUTE_KEYS = ("dispute_clause_text", "dispute_clause_location", "arbitration_institution")
# 一组条款字段：（判断整组来源的原文字段, 随它一起去留的字段）。这几组写进「依据合同第X条约定」、诉请计付标准或定
# 管辖，不是合同原文就清空。合同正文约定的总价同样清空：有补充协议时它写成原合同总价，不拿审批表合同总额顶替
# （确认单（五）第 8 题）
_CLAUSE_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("payment_clause_text", ("payment_clause_location", "payment_clause_summary")),
    (BREACH_KEYS[0], BREACH_KEYS[1:]),
    (_DISPUTE_KEYS[0], _DISPUTE_KEYS[1:]),
    ("contract_total_in_contract", ()),
)
# 引述的值留着供律师参考、标待核实，按需读取读到合同后以合同为准。利率、仲裁机构只在同组条款原文取自合同时轮到这里
# （否则已随原文清空）：清空仲裁机构可能把文书类型变成民事起诉状
_REPLACEABLE_KEYS = (
    "warranty_period", "retention_ratio", "retention_clause_text", "delivery_place", "handover_clause_text",
    "contract_sign_place", "contract_sign_place_cover", "breach_interest_rate_text", "arbitration_institution",
)
# 不是合同、只会引述合同条款的材料。「未知」「补充协议」「战略合同」不算：前者说不清，后两者本身就是约定
_QUOTING_TYPES = frozenset({"审批表", "验收报告"})
_APPROVAL_FIRST_RE = re.compile(r"《?[^《》]*审批表")
_REPLACEABLE_NOTE = "（不是取自合同原文，待核实）"


def _quoted_from(node: object, files: list[dict]) -> str | None:
    """
    字段取自哪份引述材料，返回出处说明；取自合同、或说不清时返回 None。按锚定后的来源判断（没命中原文的看模型写的
    出处）。模型说取自合同、但那份合同抽取时一个字都没有（扫描件还没识别），也不可能是合同原文。
    """
    if not isinstance(node, dict) or node.get("value") in (None, ""):
        return None
    src = str(node.get("src") or "")
    # 命中几份材料（source_file 为 None）时按出处写的那份算；模型有时照提示词的材料标题写成《文件名｜审批表》
    name = (field_source_file(node) or field_source_file({"src": src}) or "").split("｜")[0]
    cited = next((f for f in files if f.get("filename") == name), None)
    if cited is None:
        return "审批表" if _APPROVAL_FIRST_RE.match(src) else None  # 没写完整文件名：「审批表沟通说明引述合同第3.5条」
    if cited.get("identified_type") in _QUOTING_TYPES:
        return f"《{name}》"
    has_text = (cited.get("text") or "").strip() or any((p.get("text") or "").strip() for p in cited.get("pages") or [])
    return None if has_text else f"其他材料（《{name}》抽取时还没识别出文字）"


def is_quoted(node: object) -> bool:
    """这个字段（或它清空前的值）取自审批表等材料的引述，读到合同原文后要以合同为准。"""
    return isinstance(node, dict) and bool(node.get("quoted"))


def reread_keys(fields: dict) -> set[str]:
    """要从合同里重新取的字段：取自引述的，加上同组里本来就缺的（争议条款取自引述时，仲裁机构可能只写在合同附录里）。"""
    keys = {key for key, node in fields.items() if is_quoted(node)}
    for leader, followers in _CLAUSE_GROUPS:
        group = (leader, *followers)
        if keys & set(group):
            keys |= {key for key in group if is_missing(fields, key)}
    return keys


def quote_ambiguous(files: list[dict]) -> bool:
    """
    主合同不止一份（如买卖、安装各一份）：分不清引述的是哪一份，取自引述的字段（`reread_keys`）不从任何一份里补，
    免得把另一份合同的条款写进起诉状。
    """
    return sum(f.get("identified_type") == "合同" for f in files) > 1


def barred_from_strategic(fields: dict, keys: set[str]) -> set[str]:
    """
    keys（`reread_keys` 的结果）里不从战略合同补的字段：审批表引述了某一条，说明主合同里多半有、只是没读到，拿战略合同的
    条款顶上会改掉付款依据、违约金费率甚至文书类型。主合同写明争议按战略合同执行（`strategic_ref`）的，争议条款一组放开。
    """
    released = (fields.get("dispute_clause_text") or {}).get("strategic_ref")
    return keys - set(_DISPUTE_KEYS) if released else keys


def mark_unknown_materials(fields: dict, files: list[dict], keys: set[str]) -> None:
    """
    另有类型不明的材料时，从合同重新取到的字段（keys 是 `reread_keys` 的结果）标待核实：本案合同可能就是那份类型不明的，
    取到的是另一份合同的条款。代码分不清扫描的催款函和扫描的合同，所以照常重读、只作提醒；工商登记材料不算。
    重新锚定会改写出处，在其后调用。
    """
    unknown = [f for f in files if f.get("identified_type") == "未知" and not is_registry_file(f)]
    if not unknown:
        return
    note = f"（另有类型不明的材料{cited_names(unknown)}，请核对条款出自的是不是本案合同，待核实）"
    for key in keys:
        if not is_missing(fields, key) and not is_quoted(fields[key]):
            fields[key]["src"] = f"{fields[key].get('src') or ''}{note}"


def drop_quoted_clauses(fields: dict, files: list[dict]) -> None:
    """
    付款 / 违约 / 争议条款和合同正文约定的总价取自审批表等材料的引述时清空，出处照抄引述供律师参考；质保期等其他合同约定
    保留、标待核实。同组字段随条款原文一起清空，自身取自合同的在出处写明原出处。
    两者都带上 `quoted`，按需读取据此从合同里重新取；有多份合同时不取（`quote_ambiguous`），出处写明原因。
    没有上传合同时一律不清空、只标待核实：审批表之外没有别的依据，且整案合并成一份、被认成审批表的材料里可能就是
    合同正文。只在抽取节点的锚定之后调用：按需读取后再锚定，合同条款位置「第3.5条」可能只在审批表里逐字出现，
    那时再判断会误清空。
    """
    has_contract = any(f.get("identified_type") == "合同" for f in files)
    ask = "材料里有多份合同，分不清引述的是哪一份，请查看本案合同" if quote_ambiguous(files) else "请查看合同"
    for leader, followers in _CLAUSE_GROUPS:
        quoted = _quoted_from(fields.get(leader), files)
        if quoted is None and not is_missing(fields, leader):
            # 原文取自合同：位置、归纳随它；只有明写取自引述的才处理（归纳不锚定，出处是模型写的）
            followers = tuple(k for k in followers if k == "payment_clause_summary")
        for key in (leader, *followers):
            own = _quoted_from(fields.get(key), files)
            if own is None and (quoted is None or is_missing(fields, key)):
                continue
            if has_contract:
                value, src = fields[key]["value"], fields[key].get("src") or "未注明"
                kept = f"{own}引述：「{value}」" if own else f"同组的条款原文取自{quoted}引述，一并清空：「{value}」，原出处：{src}"
                fields[key] = {"value": None, "src": f"{kept}。{CLAUSE_QUOTED_HINT}，{ask}", "quoted": True}
            else:
                _mark_replaceable(fields[key])
        # 原文没抽到、只有位置等取自引述：原文出处也写上引述，免得按「合同未约定」处理；转引战略合同的另有处理，不动
        dropped = next((fields[k] for k in followers if is_quoted(fields.get(k)) and is_missing(fields, k)), None)
        node = fields.get(leader) or {}
        if dropped and is_missing(fields, leader) and not (is_quoted(node) or node.get("strategic_ref")):
            fields[leader] = dict(dropped)
    for key in _REPLACEABLE_KEYS:
        if _quoted_from(fields.get(key), files):
            _mark_replaceable(fields[key])


def _mark_replaceable(node: dict) -> None:
    node["quoted"] = True
    if "待核实" not in str(node.get("src") or ""):
        node["src"] = f"{node.get('src') or ''}{_REPLACEABLE_NOTE}"
