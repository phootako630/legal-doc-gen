# 按需读取时战略合同条款的取舍，由 agent/nodes.ocr_augment_node 调用，只改字段，不做 OCR / LLM：
# 争议条款先从补充协议读到、战略合作合同原文还没读的，把补充协议的先放到一边，接着读原文；原文里没读到再放回来（#375）。
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from app.services.clause_absence import cited_names
from app.services.derived_fields import OCR_BUDGET_HINT
from app.services.extraction import is_missing, is_strategic_supplement
from app.services.page_reads import fully_read

DISPUTE_KEYS = ("dispute_clause_text", "dispute_clause_location", "arbitration_institution")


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
