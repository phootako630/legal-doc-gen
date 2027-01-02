# 按需读取时战略合同条款的取舍，由 agent/nodes.ocr_augment_node 调用，只改字段，不做 OCR / LLM：
# 初次抽取就取自战略合同的条款先置缺，从主合同里读；主合同没写的再放回来（`InitialStrategicClauses`，#285）。
# 每读一份战略合同，已有条款原文的整组不补，不混用两份合同的字段（`written_keys`、`make_room`）。
# 争议条款先从补充协议读到、战略合作合同原文还没读的，把补充协议的先放到一边，接着读原文；原文里没读到再放回来（#375）。
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field

from app.services.clause_absence import BREACH_KEYS, cited_names
from app.services.clause_source import DISPUTE_KEYS, is_quoted, named_source
from app.services.derived_fields import OCR_BUDGET_HINT, only_plaintiff_breach
from app.services.doc_search import STRATEGIC_MENTION_RE, dispute_source
from app.services.extraction import (
    STRATEGIC_LABEL,
    from_files,
    is_missing,
    is_strategic_supplement,
)
from app.services.page_reads import fully_read

# 同一条款的字段，要么都取自主合同，要么都取自战略合同
_GROUPS: dict[str, tuple[str, ...]] = {
    "payment": ("payment_clause_text", "payment_clause_location", "payment_clause_summary"),
    "breach": BREACH_KEYS,
    "dispute": DISPUTE_KEYS,
    "warranty": ("warranty_period",),
    "retention": ("retention_ratio", "retention_clause_text"),
}
# 转给战略合同的只是其他事项。「付款、违约等其他事项」列出来的也一起转了，不在内
_REST_REF_RE = re.compile(r"(?<![等及和与、])(?:其他|其它|其余|未尽|未约定|未明确)")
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


def _text_key(group: str) -> str:
    """这一组条款原文所在的字段；质保期没有原文字段，用它自己。"""
    return {"retention": "retention_clause_text"}.get(group, _GROUPS[group][0])


def _own_terms(text: str) -> bool:
    """
    主合同这一条写的是自己的约定：没提战略合同，或按战略合同执行的只是其他事项。其余提到战略合同的，写没写比例、天数都不细分，
    不判断哪份优先。
    """
    parts = [part for part in re.split(r"[。；;，,：:\n]", text) if part.strip()]
    refs = [part for part in parts if STRATEGIC_MENTION_RE.search(part)]
    return not refs or (len(refs) < len(parts) and all(_REST_REF_RE.search(part) for part in refs))


def _states_breach(fields: dict) -> bool:
    """违约条款写了甲方逾期付款要付什么，或读到了费率。只写乙方违约责任、只说工期顺延的不算。"""
    text = str((fields.get("breach_clause_text") or {}).get("value") or "")
    return not only_plaintiff_breach(fields) and bool(
        not is_missing(fields, "breach_interest_rate_text") or _PENALTY_RE.search(text)
    )


def written_keys(fields: dict, files: list[dict]) -> set[str]:
    """
    读一份战略合同之前调用，返回不从它补的字段。已有条款原文的组（违约有费率、质保金有比例也算），整组都不补，缺的条款号、费率、
    仲裁机构留空。主合同那一条提到战略合同、又不只是其他事项的例外（`_own_terms`）：原文和条款号留主合同的（没有条款号就留空），
    费率、归纳句从战略合同补，由 `InitialStrategicClauses.mark_unsure` 标待核实。
    争议条款转引战略合同的原文是空的，不在内；原文已取自战略合同的，仲裁机构仍可以从下一份战略合同补（写在附录、补充协议里）。
    取自审批表引述的组由 clause_source 处理。
    """
    strategic = {f.get("filename") for f in files if f.get("identified_type") == "战略合同"}
    written: set[str] = set()
    for group, keys in _GROUPS.items():
        if any(is_quoted(fields.get(key)) for key in keys):
            continue
        text_key = _text_key(group)
        text = "" if is_missing(fields, text_key) else str(fields[text_key]["value"])
        if (
            text and group != "dispute" and named_source(fields[text_key]) not in strategic and not _own_terms(text)
            and not (group == "breach" and only_plaintiff_breach(fields))
        ):
            written |= {key for key in keys if key.endswith("_location") or not is_missing(fields, key)}
            continue
        if group == "breach":
            full = _states_breach(fields)
        elif group == "retention":
            full = any(not is_missing(fields, key) for key in keys)
        else:
            full = not is_missing(fields, keys[0])
        if full:
            own = group != "dispute" or named_source(fields[keys[0]]) not in strategic
            written |= set(keys) if own else set(keys[:2])
    return written


def make_room(fields: dict, extracted: dict, barred: set[str]) -> set[str]:
    """
    把从一份战略合同读出的 extracted 并进字段之前调用。付款、违约条款只有条款号、归纳句（或违约条款只写了乙方责任）而没有原文的：
    战略合同读到了原文就先清掉，整组取它的；没读到的整组都不从它补，返回不补的字段。
    """
    kept: set[str] = set()
    extracted = {key: node for key, node in extracted.items() if isinstance(node, dict)}
    for group in ("payment", "breach"):
        keys = _GROUPS[group]
        present = [key for key in keys if not is_missing(fields, key)]
        if not present or barred & set(keys) or any(is_quoted(fields.get(key)) for key in keys):
            continue
        if _states_breach(extracted) if group == "breach" else not is_missing(extracted, keys[0]):
            for key in present:
                fields.pop(key)
        else:
            kept |= set(keys)
    return kept


def _unread_reason(f: dict, failed: str | None, hit_limit: bool) -> str | None:
    """这份合同没有读全的原因：识别失败的页（failed 是 page_failure_note 写的），或没有全部识别；读全了返回 None。"""
    if failed:
        return failed
    if not f.get("is_scanned") or fully_read(f):
        return None
    return f"{cited_names([f])}没有全部识别{f'（{OCR_BUDGET_HINT}）' if hit_limit else ''}"


@dataclass
class SupplementDispute:
    """取自补充协议、先放到一边的争议条款（条款原文、位置、仲裁机构整组）。"""

    held: dict = field(default_factory=dict)
    originals: list[dict] = field(default_factory=list)  # 放到一边之后要读的战略合同
    failed: set[str] = field(default_factory=set)  # 其中抽取条款时模型调用失败的文件名

    def put_off(self, fields: dict, before: dict, f: dict, rest: list[dict]) -> None:
        """
        读完一份战略合同 f 后调用；before 是读它之前的争议条款一组，rest 是排在后面、还没读的材料。扫描件读之前没有正文，文件名
        看不出是补充协议的可能排在原文前面：f 的正文显示是补充协议、争议条款取自它、后面还有不是补充协议的战略合同时，把这一组
        记下、恢复成读它之前的样子，主合同的转引条款号因此保留。已经记下一组的，后面的补充协议一律不取；原文的争议条款也只是转引
        别的战略合同、自己没写怎么解决的，按没读到处理。
        """
        if not is_strategic_supplement(f):
            if self.held and dispute_source((fields.get(DISPUTE_KEYS[0]) or {}).get("value")) == "strategic":
                put_back(fields, DISPUTE_KEYS, before)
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

    def note_originals(self, fields: dict, failures: dict[str, str], hit_limit: bool) -> None:
        """
        换回补充协议的条款后，在出处写明原文读到什么程度。failures 是各份文件（按文件名）的 page_failure_note。补充材料的提醒和
        「待核实」由 mark_strategic_supplement 标。在最后一次锚定之后调用：锚定会把出处里的页码改成命中的那一页。
        """
        notes = [
            (f"读取{cited_names([f])}的条款时失败" if f.get("filename") in self.failed else None)
            or _unread_reason(f, failures.get(f.get("filename", "合同")), hit_limit) or f"{cited_names([f])}已全部读过"
            for f in self.originals if not is_strategic_supplement(f)
        ]
        if notes:
            node = fields[DISPUTE_KEYS[0]]
            node["src"] = f"{node.get('src') or ''}；战略合作合同原文里没有读到争议条款（{'；'.join(notes)}），待核实"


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
    restored: set[str] = field(default_factory=set)  # 主合同没写、放回（或没动）战略合同的组
    doubts: dict[str, str] = field(default_factory=dict)  # 拿不准该用哪一份的组：原因
    contracts: set[str] = field(default_factory=set)  # 材料里的各份「合同」，取自它们的值不标「暂用战略合同的」
    strategic: set[str] = field(default_factory=set)  # 各份战略合同
    absent: dict[str, set[str]] = field(default_factory=dict)  # 组名 → 置缺后没有值的字段
    reread_failed: bool = False  # 为这些条款重读文字版主合同时，模型调用失败
    settled: bool = False

    @classmethod
    def hold(cls, fields: dict, files: list[dict], main: dict | None, why: str | None = None) -> InitialStrategicClauses:
        """
        取自战略合同的组先置缺。来源按锚定后的结果看；同一个值两份合同里都有、说不清的，看出处写的是哪份：写的是战略合同就
        照样从主合同重读，条款号两份不一定相同。main 是认准的本案合同；有几份、认不准的，why 是原因：值不动、哪份都不重读，只由
        `mark_unsure` 标待核实。没有主合同的不处理。下列各组也不处理：
        - 有字段取自审批表引述的，由 clause_source 处理；
        - 已经认出主合同争议转引战略合同的；
        - 条款原文的出处两份合同都写了的：模型把主合同的转引句和战略合同的条款拼在了一起，主合同那一条已经看过。
        不按关键词先判断主合同有没有这一条：「协商不成的，向甲方所在地起诉」里没有「争议」。最多多读一次主合同。
        """
        self = cls(main=main, contracts={f.get("filename", "合同") for f in files if f.get("identified_type") == "合同"})
        names = {f["filename"] for f in files if f.get("identified_type") == "战略合同" and f.get("filename")}
        self.strategic = names
        if not names or (main is None and not why):
            return self
        for group, keys in _GROUPS.items():
            present = [key for key in keys if not is_missing(fields, key)]
            taken = [key for key in present if named_source(fields[key]) in names]
            if not taken or any(is_quoted(fields.get(key)) for key in keys):
                continue
            leader = fields.get(keys[0]) or {}
            if group == "dispute" and leader.get("strategic_ref"):
                continue
            if keys[0] in present and keys[0] not in taken and from_files(leader, list(names)):
                continue
            # 付款归纳句的出处由模型写，没写文件名的随同组的条款
            taken += [key for key in present if key not in taken and not named_source(fields[key])]
            self.before[group] = snapshot(fields, keys)
            self.held[group] = snapshot(fields, tuple(taken))
            if main is None:  # 哪份都不重读，值照旧，只标待核实
                self.restored.add(group)
                self.doubts[group] = f"有几份合同，认不准哪份是本案的（{why}），不能确定本案合同有没有写这一条"
                continue
            for key in taken:
                fields[key] = {"value": None, "src": f"《{main.get('filename', '合同')}》的这一条里没有读到，不取战略合同的"}
            self.absent[group] = {key for key in keys if is_missing(fields, key)}
        return self

    @property
    def keys(self) -> set[str]:
        """要从主合同里重新取的字段：置缺的各组里的全部字段。认不准本案合同的没有置缺，不取。"""
        return {key for group in self.held for key in _GROUPS[group]} if self.main else set()

    def settle(self, fields: dict) -> None:
        """
        主合同读过后调用，重复调用没有影响：主合同写了的组用主合同的；没写的整组换回原值。主合同的争议条款只是转引战略合同的，
        等按需读取从战略合同里读，见 `fall_back`。
        """
        if self.settled or not self.main:
            return
        self.settled = True
        for group in self.held:
            if group == "dispute" and (fields.get(DISPUTE_KEYS[0]) or {}).get("strategic_ref"):
                continue
            wrote, doubt = self._read_in_main(group, fields)
            if doubt:
                self.doubts[group] = doubt
            if wrote:
                self.given.add(group)
                continue
            self._put_back_strategic(group, fields)
            self.restored.add(group)

    def _put_back_strategic(self, group: str, fields: dict) -> None:
        """
        主合同这一条没写或看不准的，放回战略合同的原值。争议条款的位置可以是主合同的转引条款号，整组放回。初次没从战略合同取到
        原文、主合同那一条又提到战略合同的，原文和条款号留主合同的，只放回费率、归纳句。其余的只留战略合同的，不和主合同的混用。
        """
        keys, text_key = _GROUPS[group], _text_key(group)
        text = fields.get(text_key) or {}
        if group == "dispute":
            put_back(fields, keys, self.before[group])
        elif text_key not in self.held[group] and text.get("value") and not _own_terms(str(text["value"])):
            fields.update({key: node for key, node in self.held[group].items() if not key.endswith("_location")})
        else:
            put_back(fields, keys, self.held[group])

    def _theirs(self, group: str) -> str:
        """初次抽取从战略合同取到的这一条怎么写进出处；没取到原文的写明只有条款号。"""
        values = {key: str(node["value"]) for key, node in self.held[group].items()}
        if text := values.get(_text_key(group)):
            return f"战略合同写的是「{text}」"
        if where := next((value for key, value in values.items() if key.endswith("_location")), ""):
            return f"战略合同的条款号是{where.removeprefix(STRATEGIC_LABEL)}，没有读到原文"
        return f"从战略合同读到的是「{next(iter(values.values()))}」，没有读到条款原文"

    def _read_in_main(self, group: str, fields: dict) -> tuple[bool, str]:
        """
        主合同这一条能不能直接用，和拿不准的原因（没有则为空串）。提到战略合同、又不只是其他事项的不用，原因里引主合同原文；争议条款
        看不出是不是也转引的，留主合同的，原因里引战略合同的。违约条款没写甲方逾期付款要付什么的，不算写了。
        """
        keys = _GROUPS[group]
        values = {key: str(fields[key]["value"]) for key in keys if not is_missing(fields, key)}
        name = cited_names([self.main or {}])
        # 条款原文所在的字段：质保金的比例和原文有一项就算
        texts = [values[key] for key in (keys if group in ("warranty", "retention") else keys[:1]) if key in values]
        if group != "dispute" and (said := next((text for text in texts if not _own_terms(text)), None)):
            return False, f"{name}的这一条写的是「{said}」，提到了战略合同，看不出该用哪一份"
        if group == "breach" and values:
            if _states_breach(fields):
                return True, ""
        elif texts:
            if group == "dispute" and dispute_source(texts[0]) == "unclear":  # 出处的提醒由 apply_strategic_guards 写，这里补上战略合同的原文
                return True, self._theirs(group)
            return True, ""
        # 只读出条款号、归纳句（不含初次抽取就有的），没有原文
        if not texts and (got := [key for key in keys if key in values and key in self.absent[group]]):
            where = next((values[key] for key in got if key.endswith("_location")), "")
            return False, f"{name}{where}可能写了这一条，没有读出原文，不能确定本案合同有没有写这一条"
        return False, ""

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

    def mark_unsure(self, fields: dict, failures: dict[str, str], hit_limit: bool) -> bool:
        """
        拿不准该用哪一份的，标待核实、写明原因，标了返回 True：
        - 用了战略合同的条款、而主合同可能写了这一条的：没有重读成、没有全部识别、读出来了看不准，或认不准哪份是本案合同；
        - 争议条款留了主合同的、但看不出是不是也转引战略合同的；
        - 主合同的条款提到战略合同的（`_mark_referring`）。
        看的是这一组现在有的值，不是初次抽取的值：放回之后可能又被按需读到的战略合同条款整组替换。在最后一次锚定之后调用，理由同
        `SupplementDispute.note_originals`。
        """
        unread = None
        if self.main:
            unread = _unread_reason(self.main, failures.get(self.main.get("filename", "合同")), hit_limit)
        if self.reread_failed:
            unread = f"重新读取{cited_names([self.main])}的条款时失败"
        if unread:
            unread += "，不能确定本案合同有没有写这一条"
        marked = False
        for group in self.restored | self.given:
            kept = group in self.given
            why = self.doubts.get(group) if kept else "；".join(filter(None, (self.doubts.get(group), unread)))
            if not why:
                continue
            for key in _GROUPS[group]:
                if is_missing(fields, key) or (not kept and named_source(fields[key]) in self.contracts):
                    continue
                fields[key]["src"] = f"{fields[key].get('src') or ''}（{why}，暂用{'本案' if kept else '战略'}合同的，待核实）"
                marked = True
        return self._mark_referring(fields) or marked

    def _mark_referring(self, fields: dict) -> bool:
        """
        付款、违约等条款原文取自主合同、提到战略合同又不只是其他事项的（`_own_terms`）：从战略合同补的费率、归纳句标待核实，引主合同
        原文；什么都没从战略合同补到的，标在原文上，免得律师以为战略合同没有约定。标了返回 True。
        """
        marked = False
        for group in _GROUPS.keys() - {"dispute"} if self.strategic else ():
            text = fields.get(_text_key(group)) or {}
            if not text.get("value") or named_source(text) not in self.contracts or _own_terms(str(text["value"])):
                continue
            taken = [key for key in _GROUPS[group] if not is_missing(fields, key) and named_source(fields[key]) in self.strategic]
            for key in taken if group not in self.restored else ():  # 放回的已经标过
                fields[key]["src"] = f"{fields[key].get('src') or ''}（本案合同的这一条写的是「{text['value']}」，这一项取自战略合同，待核实）"
            if not taken:
                text["src"] = f"{text.get('src') or ''}（这一条提到了战略合同，请对照战略合同的约定，待核实）"
            marked = True
        return marked
