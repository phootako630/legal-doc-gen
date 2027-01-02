# 按需读取时战略合同条款的取舍，由 agent/nodes.ocr_augment_node 调用，只改字段，不做 OCR / LLM：
# 初次抽取就取自战略合同的条款先置缺，从主合同里读；主合同没写的再放回来（`InitialStrategicClauses`，#285）。
# 争议条款先从补充协议读到、战略合作合同原文还没读的，把补充协议的先放到一边，接着读原文；原文里没读到再放回来（#375）。
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field

from app.services.clause_absence import BREACH_KEYS, cited_names
from app.services.clause_source import is_quoted, named_source
from app.services.derived_fields import OCR_BUDGET_HINT, only_plaintiff_breach
from app.services.doc_search import CLAUSE_KEYWORDS, STRATEGIC_REF_RE
from app.services.extraction import is_missing, is_strategic_supplement
from app.services.page_reads import fully_read

DISPUTE_KEYS = ("dispute_clause_text", "dispute_clause_location", "arbitration_institution")
# 同一条款的字段，要么都取自主合同，要么都取自战略合同
_GROUPS: dict[str, tuple[str, ...]] = {
    "payment": ("payment_clause_text", "payment_clause_location", "payment_clause_summary"),
    "breach": BREACH_KEYS,
    "dispute": DISPUTE_KEYS,
    "warranty": ("warranty_period",),
    "retention": ("retention_ratio", "retention_clause_text"),
}
# 文字版主合同里一个关键词都没有，就不为这一条再读一遍
_GROUP_WORDS = {**CLAUSE_KEYWORDS, "warranty": ["质保", "保修", "保证期"], "retention": ["质保", "保修", "保留金", "保证金"]}
# 条款写了具体约定（比例、金额、期限）；提到战略合同、又没有具体约定的，只是转引
_CONCRETE_RE = re.compile(r"\d\s*(?:%|％|元|万|个?月|年|日|天)|[百千万]分之|[一二三四五六七八九十百]+个?(?:日|天|月|年)|付清")
_PENALTY_RE = re.compile(r"违约金|利息|滞纳金|赔偿|罚|[百千万]分之|[%％]")


def snapshot(fields: dict, keys: tuple[str, ...]) -> dict:
    """这几个字段现在的值；没有这个字段的不记。"""
    return {key: copy.deepcopy(fields[key]) for key in keys if key in fields}


def put_back(fields: dict, keys: tuple[str, ...], values: dict) -> None:
    """把这几个字段整组换成 values 里的：原来没有的去掉，不留下另一份合同的位置或仲裁机构。"""
    for key in keys:
        if key in values:
            fields[key] = values[key]
        else:
            fields.pop(key, None)


@dataclass
class SupplementDispute:
    """取自补充协议、先放到一边的争议条款（条款原文、位置、仲裁机构整组）。"""

    held: dict = field(default_factory=dict)
    originals: list[dict] = field(default_factory=list)  # 放到一边之后要读的战略合同

    def put_off(self, fields: dict, before: dict, f: dict, rest: list[dict]) -> None:
        """
        读完一份战略合同 f 后调用；before 是读它之前的争议条款一组，rest 是排在后面、还没读的材料。扫描件读之前没有正文，文件名
        看不出是补充协议的可能排在原文前面：f 的正文显示是补充协议、争议条款取自它、后面还有不是补充协议的战略合同时，把这一组
        记下、恢复成读它之前的样子，主合同的转引条款号因此保留。已经记下一组的，后面的补充协议一律不取。
        """
        if not is_strategic_supplement(f):
            return
        originals = [r for r in rest if r.get("identified_type") == "战略合同" and not is_strategic_supplement(r)]
        if not self.held:
            if not originals or not is_missing(before, DISPUTE_KEYS[0]) or is_missing(fields, DISPUTE_KEYS[0]):
                return
            self.held, self.originals = snapshot(fields, DISPUTE_KEYS), originals
        put_back(fields, DISPUTE_KEYS, before)

    def restore(self, fields: dict) -> bool:
        """各份都读过后调用：原文里没读到争议条款的，整组换回补充协议的，返回 True。"""
        if not self.held or not is_missing(fields, DISPUTE_KEYS[0]):
            return False
        put_back(fields, DISPUTE_KEYS, self.held)
        return True

    def note_originals(self, fields: dict, failures: list[str], hit_limit: bool) -> None:
        """
        换回补充协议的条款后，在出处写明原文读到什么程度：全部识别了、有页识别失败（failures 是 page_failure_note 写的），或没有
        全部识别。补充材料的提醒和「待核实」由 mark_strategic_supplement 标。在最后一次锚定之后调用：锚定会把出处里的页码改成命中的那一页。
        """
        notes = []
        for f in self.originals:
            if is_strategic_supplement(f):
                continue
            name = cited_names([f])
            if failed := [why for why in failures if why.startswith(name)]:
                notes += failed
            elif not f.get("is_scanned") or fully_read(f):
                notes.append(f"{name}已全部读过")
            else:
                notes.append(f"{name}没有全部识别{f'（{OCR_BUDGET_HINT}）' if hit_limit else ''}")
        if notes:
            node = fields[DISPUTE_KEYS[0]]
            node["src"] = f"{node.get('src') or ''}；战略合作合同原文里没有读到争议条款（{'；'.join(notes)}），待核实"


def _only_refers(text: str) -> bool:
    return bool(STRATEGIC_REF_RE.search(text)) and not _CONCRETE_RE.search(text)


@dataclass
class InitialStrategicClauses:
    """
    初次抽取时取自战略合同的条款（付款、违约、争议、质保期、质保金，按组判断）。文字版战略合同和主合同一起交给模型，主合同写了的
    条款也可能取成战略合同的；律师规则是战略合同只补主合同缺的（#285）。用法：`hold` 置缺 → 读主合同 → `settle` 逐组定下用哪一份。
    """

    main: dict | None = None  # 本案合同
    held: dict[str, dict] = field(default_factory=dict)  # 组名 → 取自战略合同的字段原值
    before: dict[str, dict] = field(default_factory=dict)  # 组名 → 整组字段原值
    given: set[str] = field(default_factory=set)  # 主合同写了的组
    restored: set[str] = field(default_factory=set)  # 主合同没写、放回战略合同的组
    settled: bool = False

    @classmethod
    def hold(cls, fields: dict, files: list[dict], main: dict | None) -> InitialStrategicClauses:
        """
        取自战略合同的组先置缺。来源按锚定后的结果看；同一个值两份合同里都有、说不清的，看出处写的是哪份：写的是战略合同就
        照样从主合同重读，条款号两份不一定相同。main 是认准的本案合同，没有、或几份认不准的不动。下列各组不动：
        - 有字段取自审批表引述的，由 clause_source 处理；
        - 已经认出主合同争议转引战略合同的；
        - 条款原文的出处两份合同都写了的：模型把主合同的转引句和战略合同的条款拼在了一起，主合同那一条已经看过；
        - 文字版主合同里没有这一条的关键词的。
        """
        self = cls(main=main)
        names = {f["filename"] for f in files if f.get("identified_type") == "战略合同" and f.get("filename")}
        if main is None or not names:
            return self
        body = "" if main.get("is_scanned") else re.sub(r"\s+", "", main.get("text") or "")
        for group, keys in _GROUPS.items():
            present = [key for key in keys if not is_missing(fields, key)]
            taken = [key for key in present if named_source(fields[key]) in names]
            if not taken or any(is_quoted(fields.get(key)) for key in keys):
                continue
            leader = fields.get(keys[0]) or {}
            if group == "dispute" and leader.get("strategic_ref"):
                continue
            if keys[0] in present and keys[0] not in taken and any(name in str(leader.get("src")) for name in names):
                continue
            if not main.get("is_scanned") and not any(word in body for word in _GROUP_WORDS[group]):
                continue
            # 付款归纳句的出处由模型写，没写文件名的随同组的条款
            taken += [key for key in present if key not in taken and not named_source(fields[key])]
            self.before[group] = snapshot(fields, keys)
            self.held[group] = snapshot(fields, tuple(taken))
            for key in taken:
                fields[key] = {"value": None, "src": f"《{main.get('filename', '合同')}》的这一条里没有读到，不取战略合同的"}
        return self

    @property
    def keys(self) -> set[str]:
        """要从主合同里重新取的字段：置缺的各组里的全部字段。"""
        return {key for group in self.held for key in _GROUPS[group]}

    @property
    def barred(self) -> set[str]:
        """主合同已经写了的条款：同组里缺的也不从战略合同补。"""
        return {key for group in self.given for key in _GROUPS[group]}

    def settle(self, fields: dict) -> None:
        """
        主合同读过后调用，重复调用没有影响：主合同写了的组用主合同的；没写的整组换回原值。主合同的争议条款只是转引战略合同的，
        等按需读取从战略合同里读，见 `fall_back`。
        """
        if self.settled:
            return
        self.settled = True
        for group in self.held:
            if group == "dispute" and (fields.get(DISPUTE_KEYS[0]) or {}).get("strategic_ref"):
                continue
            if self._written_in_main(group, fields):
                self.given.add(group)
                continue
            # 争议条款的位置可以是主合同的转引条款号，整组放回；其余的组只留战略合同的，不和主合同的混用
            put_back(fields, _GROUPS[group], self.before[group] if group == "dispute" else self.held[group])
            self.restored.add(group)

    def _written_in_main(self, group: str, fields: dict) -> bool:
        """主合同里有没有这一条。违约条款只写了乙方责任、或没写甲方逾期付款要付什么的，不算有。"""
        values = {key: str(fields[key]["value"]) for key in _GROUPS[group] if not is_missing(fields, key)}
        if group in ("warranty", "retention"):
            return any(not _only_refers(value) for value in values.values())
        text = values.get(_GROUPS[group][0], "")
        if group == "dispute":
            return bool(text)
        if group == "payment":
            return bool(text) and not _only_refers(text)
        if only_plaintiff_breach(fields) or _only_refers(text):
            return False
        return bool(values.get("breach_interest_rate_text") or _PENALTY_RE.search(text))

    def fall_back(self, fields: dict) -> str | None:
        """
        主合同争议条款转引战略合同、按需读取却没从战略合同里读到的：用初次抽取的条款原文和仲裁机构，返回战略合同文件名，位置由
        调用方拼成「主合同第X条及战略合同第Y条」。不是这种情况返回 None。
        """
        taken = self.held.get("dispute", {})
        text = taken.get(DISPUTE_KEYS[0])
        if self.restored & {"dispute"} or self.given & {"dispute"} or not text or not is_missing(fields, DISPUTE_KEYS[0]):
            return None
        for key in (DISPUTE_KEYS[0], DISPUTE_KEYS[2]):
            if key in taken:
                fields[key] = copy.deepcopy(taken[key])
        return named_source(text)

    def mark_unread(self, fields: dict, failures: list[str], hit_limit: bool) -> bool:
        """
        放回战略合同条款的，扫描的主合同没有全部识别时标待核实、写明原因：主合同可能写了、只是没读到。标了返回 True。
        在最后一次锚定之后调用，理由同 `SupplementDispute.note_originals`。
        """
        if not self.restored or not self.main or not self.main.get("is_scanned") or fully_read(self.main):
            return False
        name = cited_names([self.main])
        failed = [why for why in failures if why.startswith(name)]
        why = "；".join(failed) or f"{name}没有全部识别{f'（{OCR_BUDGET_HINT}）' if hit_limit else ''}"
        for group in self.restored:
            for key in self.held[group]:
                node = fields[key]
                node["src"] = f"{node.get('src') or ''}（{why}，不能确定本案合同有没有写这一条，暂用战略合同的，待核实）"
        return True
