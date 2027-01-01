# 线上案件快照 → 抽取质量信号（#74 第 2 步）。快照的写法见 app/services/case_snapshot.py。
#
# 律师导出过起诉状的案件，比对「交给律师审核时的字段」与「律师最终确认的字段」，回答：
#   - 哪些字段最常被律师改（补填 / 清空 / 修改）
#   - 静默错误：审核页标「正常」、律师却改了的字段（比缺失危险得多）
#   - 审核页状态、来源通道、confidence 分段与改动率的对照（confidence 权重是凭经验定的，用数据检验）
#   - 断点处律师选了第几个候选还是自填（几乎总选同一个的断点，可以考虑改成规则少问一次）
#   - 交付时与导出时的起诉状就绪度
#   - 审核时长、点开材料后是否修改（#244；审核工作区 #243 上线后按选中字段计，口径见下文「审核时长与点开材料」）
#   - 哪些字段系统和律师都没填上；定稿收到多少、哪些字段可能在 Word 里改过（#455，口径见 unfilled_fields、draft_summary）
# 只输出字段 key、类别与计数，不输出任何取值：报告可以贴到 issue（只放汇总数字）。
#
# 字段状态按审核页口径还原（前端 lib/build-review-fields.ts）：值为空 → 缺失；出处写着冲突 / 不一致 → 冲突；
# 出处含 OCR / 扫描 / 待核实 → 待核实；其余正常；确定性校验判为冲突的字段一律冲突（优先级最高）。
# 校验结论来自快照的 delivered_review（#162 起才记）；更早的快照还原不出冲突，不计入静默错误，单独计数。
# 只统计审核页实际展示的字段（REVIEW_FIELD_KEYS，与前端 reviewFieldKeys 同步）：律师导出时提交的是完整字段，
# 里面还有审核页不显示的中间字段（三源台数、联网状态等），算进来会稀释改动率（#163 评审）。
from __future__ import annotations

import json
import os
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app import config
from app.services import case_snapshot, final_draft, run_log
from app.services.complaint_readiness import conflict_keys, readiness
from app.services.contract_choice import choice_label
from app.services.ocr_source import is_ocr_src
from app.services.validators import run_all_checks
from scripts.case_eval.draft_export import edited_in_word
from scripts.case_eval.scoring import (
    _TO_FILL,
    REVIEW_FIELD_KEYS,
    _contacts_text,
    _norm_text,
)
from scripts.case_eval.scoring import (
    _blank as _unfilled,  # 比下面的 _blank 宽：还带着【待补充】的也算没填上
)

STATUS_LABELS = {"normal": "正常", "ocr_uncertain": "待核实", "missing": "缺失", "conflict": "冲突"}
CHANNEL_LABELS = {"text": "文字", "ocr": "OCR"}
CONF_BUCKETS = ("0–59", "60–79", "80–100")
EDIT_KINDS = ("补填", "清空", "修改")
CUSTOM = "自填"
# 断点「几乎总选同一个」：至少这么多次作答、同一选择占比不低于这个比例
SAME_CHOICE_MIN, SAME_CHOICE_SHARE = 3, 0.9


@dataclass(frozen=True)
class FieldObs:
    """一个案件里一个字段：交付时的状态 / 通道 / confidence，与律师的改动（None 为没改）。"""

    run_id: str
    key: str
    status: str | None  # None：旧快照没有校验结论，还原不出审核页状态
    channel: str | None
    confidence: int | None
    delivered_blank: bool
    edit: str | None


def load_cases(snapshot_dir: str) -> tuple[list[dict[str, Any]], int]:
    """生成过起诉状的案件快照，按开始时间排序；以及读不出、内容损坏而跳过的件数。"""
    config.SNAPSHOT_DIR = snapshot_dir
    folder = os.path.join(snapshot_dir, "cases")
    cases, unreadable = [], 0
    for run_id in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        try:
            case = case_snapshot.load(run_id)
            if case and case.get("final"):
                _check(case, run_id)
                cases.append(case)
        except Exception:  # noqa: BLE001 — 一件损坏不影响其余；异常原文可能带取值，只计件数
            unreadable += 1
    return sorted(cases, key=lambda c: c.get("started_at") or 0), unreadable


def _check(case: dict[str, Any], run_id: str) -> None:
    """单独统计一遍，内容损坏的在这里就抛出：整件跳过，不能只算进一部分表，也不能让整份报告中断。"""
    if case["run_id"] != run_id or not isinstance(case.get("started_at") or 0, (int, float)):
        raise ValueError
    field_summary([case], {})


def _value(node: Any) -> Any:
    if isinstance(node, list):  # 联系人：按审核页的汇总写法
        return _contacts_text(node)
    return node.get("value") if isinstance(node, dict) else node


def _blank(raw: Any) -> bool:
    return raw is None or (isinstance(raw, str) and not raw.strip())


def _same(a: Any, b: Any) -> bool:
    """全角半角、空白、数字写法（1000 / 1000.0 / 1,000）不算差异。"""
    x, y = _norm_text(a), _norm_text(b)
    if x == y:
        return True
    try:
        return float(x.replace(",", "")) == float(y.replace(",", ""))
    except ValueError:
        return False


def edit_kind(before: Any, after: Any) -> str | None:
    """律师相对交付值的改动：补填 / 清空 / 修改；没改为 None。"""
    if _blank(before) and _blank(after):
        return None
    if _blank(before):
        return "补填"
    if _blank(after):
        return "清空"
    return None if _same(before, after) else "修改"


def review_status(node: Any, conflicts: set[str], key: str) -> str:
    """审核页上这个字段的状态（同前端 buildReviewFields / inferStatus）。"""
    if key in conflicts:
        return "conflict"
    if isinstance(node, list):
        return "normal" if _contacts_text(node) else "missing"
    node = node if isinstance(node, dict) else {}
    if node.get("value") is None:
        return "missing"
    src = str(node.get("src") or "").lower()
    if "冲突" in src or "不一致" in src:
        return "conflict"
    if is_ocr_src(src) or "待核实" in src:
        return "ocr_uncertain"
    return "normal"


def field_observations(case: dict[str, Any]) -> list[FieldObs]:
    delivered, final = case["delivered"], case["final"]
    review = case.get("delivered_review")
    conflicts = conflict_keys(review.get("validations") or []) if isinstance(review, dict) else None
    out = []
    for key in REVIEW_FIELD_KEYS:
        if key not in delivered or key not in final:
            continue
        node, after = delivered[key], final[key]
        if not (isinstance(node, list) or (isinstance(node, dict) and "value" in node)):
            continue
        before = _value(node)
        meta = node if isinstance(node, dict) else {}
        conf = meta.get("confidence")
        out.append(FieldObs(
            run_id=case.get("run_id") or "",
            key=key,
            status=review_status(node, conflicts, key) if conflicts is not None else None,
            channel=meta.get("channel"),
            confidence=conf if isinstance(conf, int) and not isinstance(conf, bool) else None,
            delivered_blank=_blank(before),
            edit=edit_kind(before, _value(after)),
        ))
    return out


def unfilled_fields(case: dict[str, Any]) -> dict[str, str]:
    """
    系统和律师都没填上的字段 → 属于哪一种：
      - blank：两边都空，与改动分类（edit_kind）同一个判断；
      - absent：两边都空，而且快照里没有这一项。改动分类略过它们，这里要算：模型没返回的，审核页连这一行都没有
        （联系人除外），律师也没法填，略过的话恰好漏掉长期抽不到的；
      - to_fill：至少一边还带着【待补充】，另一边也没填上（同样带着，或空着）。
    合起来就是导出标准答案时按 scoring._blank 略过的那些。
    """
    delivered, final = case["delivered"], case["final"]
    out = {}
    for key in REVIEW_FIELD_KEYS:
        before, after = _value(delivered.get(key)), _value(final.get(key))
        if _blank(before) and _blank(after):
            out[key] = "blank" if key in delivered else "absent"
        elif _unfilled(before) and _unfilled(after):
            out[key] = "to_fill"
    return out


def is_silent_error(o: FieldObs) -> bool:
    """静默错误：审核页标「正常」、律师却修改 / 清空了（补填不算：交付时就是空的）。"""
    return o.status == "normal" and o.edit in ("修改", "清空")


def _options(pending: dict[str, Any], key: str) -> list[Any]:
    per_field = (pending.get("field_options") or {}).get(key)
    if per_field:
        return [o.get("value") if isinstance(o, dict) else o for o in per_field]
    return list(pending.get("options") or [])


def decision_choices(case: dict[str, Any]) -> tuple[list[tuple[str, str, str]], int]:
    """每轮断点里每个字段律师选了第几个候选（「候选 N」）还是自填；返回 (列表, 没记候选项的旧轮次数)。"""
    choices, old_rounds = [], 0
    for rnd in case.get("decisions") or []:
        pending = rnd.get("pending")
        if not isinstance(pending, dict):
            old_rounds += 1
            continue
        kind = str(pending.get("kind") or "未知")
        for key, answer in (rnd.get("answers") or {}).items():
            if label := choice_label(answer):  # 本案是哪份合同（#635）：只记选了哪一种，不记合同名称
                choices.append((kind, key, label))
                continue
            options = _options(pending, key)
            hit = next((i for i, opt in enumerate(options, 1) if not _blank(opt) and _same(opt, answer)), None)
            choices.append((kind, key, f"候选 {hit}" if hit else CUSTOM))
    return choices, old_rounds


def _conf_bucket(conf: int | None) -> str:
    if conf is None:
        return "无"
    return CONF_BUCKETS[0] if conf < 60 else CONF_BUCKETS[1] if conf < 80 else CONF_BUCKETS[2]


def final_readiness(final: dict[str, Any]) -> int | None:
    """
    律师导出时的就绪度：对律师导出的字段重新跑确定性校验，再用 agent 同一个就绪度函数
    （services/complaint_readiness.readiness）——停在断点直接导出、没解决的冲突照样不算就绪（#163 评审）。
    """
    try:
        return readiness(final, run_all_checks(final))
    except Exception:  # noqa: BLE001 — 旧快照字段不全时不让整份报告失败
        return None


# ── 审核时长与点开材料（#244）──────────────────────────────────────────────────
# 快照只记了分析开始（started_at）与最后一次导出（generated_at），没有「交到审核页」的时间；
# checkpoint 的 run_meta.created_at 也是分析开始时间，且随案件 7 天清除。所以时间点与点开记录
# 都按 run_id 从运行日志（services/run_log.py）读，不另加埋点、不加前端心跳：
#   - 交到审核页：该 run_id 最早一条 run_state。runner._collect 每次把案件状态返回前端前记一条，
#     分析完成、停在断点都记；停在断点时前端同样已进入审核页（App.tsx 处理页 onDone 一律进审核步），
#     律师在审核页的 PendingResolver 里作答，所以断点作答算在审核时长里。之后刷新（GET /case、
#     /analyze/result）、续审（resume）也会再记 run_state，取最早一条，不重新计时。
#   - 生成起诉状：该 run_id 最早一条 lawyer_edits / lawyer_edits_unavailable（routers/generate.py
#     每次生成记其中一条）。取第一次生成：律师第一次审完；之后从预览页返回再导出多半是小改或重新下载，
#     中间可能隔夜，算进来会把审核时长拉长。
#   - 点开：field_material_view 且 field 是字段 key（routers/material.py，#246）。审核工作区每次选中字段记一条，
#     键盘上下切换要停留约 1 秒才记（#258）；会话过期、别的账号返回 404、不记。不合规的 key 记为 null，不算。
#     兼容旧日志：审核工作区上线前的 source_page_view（已删除的旧「材料第 N 页」接口）只算 outcome=ok——
#     其余结果（not_found、同名歧义、文字版、页码越界）律师只看到一条报错，不算点开。
#     只算律师最后一次导出（快照 generated_at）之前的点开：之后再点开影响不到 final。
# 运行日志保留 RUN_LOG_RETENTION_DAYS（默认 90 天），短于快照（180 天），也可能被 RUN_LOG_ENABLED=0 关掉。
# 日志完整以 run_start 为锚：它只在分析开始时记一次（runner._first_analysis；重新分析记 reanalyze、补充材料记 supplement），早于第一条 run_state。
# 日志按 UTC 天切分、从最旧的一天整天删起，读到 run_start 就说明之后的记录（交付、点开、生成）都在；
# 读不到时，刷新、续审留下的 run_state 会被误当成交到审核页（#244 评审），所以不能只看有没有 run_state。
# 前提是中途没有关闭过运行日志（RUN_LOG_ENABLED=0）：关闭期间的缺口识别不了。
# 读不到 run_start、交付或生成任一条，或时长无效（生成早于交付，如时钟回拨）的案件算「读不到日志」，
# 单独计数：不计入审核时长，也不当作「没点开」。
GENERATE_EVENTS = ("lawyer_edits", "lawyer_edits_unavailable")


@dataclass
class ReviewLog:
    """一个案件在运行日志里的审核记录：只有时间与字段 key。"""

    started: bool = False  # 读到了分析开始（run_start）：之后的记录都在
    delivered_at: float | None = None  # 第一次交到审核页
    generated_at: float | None = None  # 第一次生成起诉状
    views: list[tuple[float, str]] = field(default_factory=list)  # (时间, 字段 key)，见 _is_view

    @property
    def complete(self) -> bool:
        return self.started and self.delivered_at is not None and self.generated_at is not None


def _earliest(current: float | None, ts: float) -> float:
    return ts if current is None else min(current, ts)


def _is_view(event: Any, rec: dict) -> bool:
    """律师看到了某个字段的材料：审核工作区选中字段，或旧日志里成功打开的「材料第 N 页」。"""
    if not isinstance(rec.get("field"), str):
        return False
    return event == "field_material_view" or (event == "source_page_view" and rec.get("outcome") == "ok")


def review_logs(lines: Iterable[str], run_ids: set[str]) -> dict[str, ReviewLog]:
    """从运行日志行里取出这些案件的审核记录；坏行、别的案件跳过。"""
    logs: dict[str, ReviewLog] = {}
    for line in lines:
        try:
            rec = json.loads(line)
            ts = datetime.fromisoformat(rec["ts"]).timestamp()
            run_id, event = rec.get("run_id"), rec.get("event")
        except (ValueError, KeyError, TypeError):
            continue
        if run_id not in run_ids:
            continue
        log = logs.setdefault(run_id, ReviewLog())
        if event == "run_start":
            log.started = True
        elif event == "run_state":
            log.delivered_at = _earliest(log.delivered_at, ts)
        elif event in GENERATE_EVENTS:
            log.generated_at = _earliest(log.generated_at, ts)
        elif _is_view(event, rec):
            log.views.append((ts, rec["field"]))
    return logs


def load_review_logs(run_ids: set[str], path: str | None = None) -> dict[str, ReviewLog]:
    """读运行日志（path 缺省为 RUN_LOG_PATH，按天切分出的旧日志一并读）里这些案件的审核记录。"""
    def lines() -> Iterable[str]:
        for file in run_log.log_files(path):
            with open(file, encoding="utf-8") as fh:
                yield from fh
    return review_logs(lines(), run_ids)


def review_seconds(log: ReviewLog | None) -> float | None:
    """交到审核页到第一次生成起诉状的秒数；日志不全或生成早于交付为 None。"""
    if log is None or not log.complete:
        return None
    seconds = log.generated_at - log.delivered_at  # type: ignore[operator]
    return seconds if seconds >= 0 else None


def opened_fields(case: dict[str, Any], log: ReviewLog) -> Counter:
    """律师最后一次导出前点开过材料页的字段 → 点开次数。"""
    until = case.get("generated_at")
    return Counter(key for ts, key in log.views if not isinstance(until, (int, float)) or ts <= until)


def percentile(values: list[float], q: float) -> float:
    """线性插值的分位数（与 numpy 默认相同），q=0.5 即中位数。"""
    xs = sorted(values)
    pos = (len(xs) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def review_summary(cases: list[dict[str, Any]], logs: dict[str, ReviewLog]) -> dict[str, Any]:
    """审核时长、按字段的「点开 / 点开后修改」、静默错误中点开过的；读不到日志的案件单独计数。"""
    durations: list[float] = []
    opened: dict[str, Counter] = defaultdict(Counter)
    silent: Counter = Counter()
    no_log = 0
    for case in cases:
        log = logs.get(case.get("run_id") or "")
        obs = field_observations(case)
        seconds = review_seconds(log)
        if log is None or seconds is None:  # 日志不全或时长无效：点开记录同样不可信
            no_log += 1
            silent["no_log"] += sum(1 for o in obs if is_silent_error(o))
            continue
        durations.append(seconds)
        views = opened_fields(case, log)
        for o in obs:
            if views[o.key]:
                opened[o.key]["cases"] += 1
                opened[o.key]["views"] += views[o.key]
                opened[o.key]["edited"] += bool(o.edit)
            if is_silent_error(o):
                silent["logged"] += 1
                silent["opened"] += bool(views[o.key])
    return {"durations": durations, "no_log": no_log, "opened": opened, "silent_views": silent}


def _load_draft(run_id: str) -> tuple[dict[str, Any], bytes | None] | None:
    """定稿的记录与文件内容，没交过为 None。记录完好、只是文件读不到的，内容为 None，记录里的 kind 仍是上传。"""
    for _ in range(2):  # 读到记录之后、读文件之前，律师恰好重新上传，旧文件就不在了：再读一次
        try:
            return final_draft.load_draft(run_id)
        except OSError:
            continue
    record = final_draft._load_record(run_id)
    return None if record is None else (record, None)


def draft_summary(cases: list[dict[str, Any]]) -> dict[str, Any]:
    """
    定稿的收集情况，与上传的定稿里各字段「可能在 Word 里改过」的件数。一件案件只留一份定稿，按现在这一份算。
    交过之后又重新生成的仍算已交：记录里存着交上时对应的字段与全文，照那一份比。
    记录读不出的，不知道交的是什么，不算已交；记录完好、只是比不了的（文件不见了、损坏、数字长得离谱）仍算已交。
    """
    count: Counter = Counter()
    edited: Counter = Counter()
    for case in cases:
        try:
            draft = _load_draft(case["run_id"])
            if draft is None:
                continue
            record, content = draft
            unmodified = record["kind"] == "unmodified"
            outdated, no_text = record["generated_at"] != case["generated_at"], record.get("system_text") is None
        except Exception:  # noqa: BLE001 — 一件出错不影响其余；异常原文可能带文件名、取值，只计件数
            count["unreadable"] += 1
            continue
        count["submitted"] += 1
        count["outdated"] += outdated
        if unmodified:
            count["unmodified"] += 1
            continue
        if content is None:
            count["failed"] += 1
            continue
        try:
            keys = edited_in_word(case, record, content)
        except Exception:  # noqa: BLE001 — 同上
            count["failed"] += 1
            continue
        count["compared"] += 1
        count["rendered"] += no_text
        edited.update(keys)
    return {"generated": len(cases), "drafts": count, "edited_in_word": edited}


def summarize(
    cases: list[dict[str, Any]], logs: dict[str, ReviewLog] | None = None, unreadable: int = 0
) -> dict[str, Any]:
    """logs 是 load_review_logs 读出的审核记录；不给时所有案件都算读不到运行日志。unreadable 是读不出的快照件数。"""
    return {**field_summary(cases, logs or {}), **draft_summary(cases), "unreadable": unreadable}


def field_summary(cases: list[dict[str, Any]], logs: dict[str, ReviewLog]) -> dict[str, Any]:
    """
    系统交付的字段与律师最终确认的字段对照出的各项统计。生成时没取到系统交付字段的案件，比不了律师改了什么，
    不在内，只算进定稿的统计。
    """
    cases = [c for c in cases if isinstance(c.get("delivered"), dict)]
    obs = [o for c in cases for o in field_observations(c)]
    per_key: dict[str, Counter] = defaultdict(Counter)
    for o in obs:
        per_key[o.key]["cases"] += 1
        if o.edit:
            per_key[o.key][o.edit] += 1
    unfilled: dict[str, Counter] = defaultdict(Counter)
    for c in cases:
        for key, kind in unfilled_fields(c).items():
            unfilled[key][kind] += 1
    # 有交付值的字段：律师改（修改 / 清空）的比例，分别按状态、通道、confidence 分段
    by_status: dict[str, Counter] = defaultdict(Counter)
    by_channel: dict[str, Counter] = defaultdict(Counter)
    by_conf: dict[str, Counter] = defaultdict(Counter)
    silent: Counter = Counter()
    for o in obs:
        if o.status is not None:
            by_status[o.status]["n"] += 1
            by_status[o.status]["edited"] += bool(o.edit)
            if is_silent_error(o):
                silent[o.key] += 1
        if o.delivered_blank:
            continue
        changed = o.edit in ("修改", "清空")
        for table, label in ((by_channel, CHANNEL_LABELS.get(o.channel or "", "未知")),
                             (by_conf, _conf_bucket(o.confidence))):
            table[label]["n"] += 1
            table[label]["edited"] += changed
    choices: dict[tuple[str, str], Counter] = defaultdict(Counter)
    old_rounds = 0
    for c in cases:
        picked, old = decision_choices(c)
        old_rounds += old
        for kind, key, choice in picked:
            choices[(kind, key)][choice] += 1
    delivered_ready = [r for c in cases
                       if isinstance(r := (c.get("delivered_review") or {}).get("readiness"), int)]
    final_ready = [r for c in cases if (r := final_readiness(c["final"])) is not None]
    edits_per_case = [sum(1 for o in field_observations(c) if o.edit) for c in cases]
    return {
        **review_summary(cases, logs),
        # 整体修改率：审核页展示的字段里律师改了（补填 / 清空 / 修改）的比例，上线前后对比用
        "fields": len(obs),
        "edited_fields": sum(1 for o in obs if o.edit),
        "cases": len(cases),
        "with_review": sum(1 for c in cases if isinstance(c.get("delivered_review"), dict)),
        "edits_per_case": edits_per_case,
        "per_key": per_key,
        "unfilled": unfilled,
        "silent": silent,
        "by_status": by_status,
        "by_channel": by_channel,
        "by_conf": by_conf,
        "choices": choices,
        "old_rounds": old_rounds,
        "delivered_ready": delivered_ready,
        "final_ready": final_ready,
    }


def _pct(part: int, whole: int) -> str:
    return f"{part / whole:.0%}" if whole else "—"


def _rate_table(title: str, table: dict[str, Counter], order: list[str]) -> list[str]:
    lines = [f"| {title} | 字段数 | 律师改了 | 改动率 |", "|---|---|---|---|"]
    for label in order + sorted(k for k in table if k not in order):
        if label in table:
            n, e = table[label]["n"], table[label]["edited"]
            lines.append(f"| {label} | {n} | {e} | {_pct(e, n)} |")
    return lines


def _ready_line(name: str, values: list[int]) -> str:
    if not values:
        return f"- {name}：无数据"
    full = sum(1 for v in values if v == 100)
    return (f"- {name}：平均 {sum(values) / len(values):.0f}%，最低 {min(values)}%，"
            f"100% 的 {full}/{len(values)} 个案件")


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:.1f} 分钟"


def _no_log_note(s: dict[str, Any]) -> str:
    return (f"另有 {s['no_log']} 个案件读不到完整的运行日志（超过运行日志保留期、日志未开启或时间对不上），"
            "不计入审核时长，也不当作「没点开」。") if s["no_log"] else ""


def _comparison_lines(s: dict[str, Any]) -> list[str]:
    """上线前后对比只用这三项（#244）。"""
    durations = s["durations"]
    duration = (f"中位数 {_minutes(percentile(durations, 0.5))}，P90 {_minutes(percentile(durations, 0.9))}"
                f"（{len(durations)} 个案件）" if durations else "无数据")
    lines = [
        "## 上线前后对比（审核工作区 #243）",
        "",
        "上线前后只比这三项；「点开材料后是否修改」不比（见该节说明）。",
        "",
        (f"- 整体修改率：审核页字段 {s['fields']} 个，律师改了（补填 / 清空 / 修改）{s['edited_fields']} 个，"
        f"{_pct(s['edited_fields'], s['fields'])}"),
        f"- 被抓到的静默错误：{sum(s['silent'].values())} 个（{s['with_review']} 个记了校验结论的案件，明细见下文）",
        f"- 审核时长：{duration}",
        "",
        ("审核时长 = 案件第一次交到审核页（分析完成或停在断点，律师都已在审核页上）到律师第一次生成起诉状；"
        "刷新、续审不重新计时。律师可能开着标签页去做别的事，所以只给中位数和 P90，不给平均数。"),
    ]
    if note := _no_log_note(s):
        lines.append(note)
    return lines


def _opened_lines(s: dict[str, Any]) -> list[str]:
    """按字段的「点开材料页 / 点开后修改」与静默错误中点开过的占比。"""
    lines = [
        "## 点开材料后是否修改（仅作字段级参考，界面改版前后不可比）",
        "",
        ("审核工作区上线前，只有出处是扫描件的字段有「材料第 N 页」按钮，要律师主动点开；上线后律师选中字段就在右侧"
        "显示材料，点开次数会暴涨。本节只用来看律师最不信任哪些字段，不做上线前后对比。"),
        ("点开 = 律师最后一次生成起诉状前在审核工作区选中了这个字段（键盘上下切换停留约 1 秒才算）；上线前的旧记录"
        "算成功打开「材料第 N 页」的（打开失败、只看到报错的不算）。修改 = 补填 / 清空 / 修改。"),
        "",
    ]
    opened = s["opened"]
    if opened:
        lines += ["| 字段 | 点开过的案件数 | 点开次数 | 点开后修改 | 点开后修改率 |", "|---|---|---|---|---|"]
        for key, c in sorted(opened.items(), key=lambda kc: (-kc[1]["cases"], kc[0])):
            lines.append(f"| `{key}` | {c['cases']} | {c['views']} | {c['edited']} | {_pct(c['edited'], c['cases'])} |")
    else:
        lines.append("律师没有点开过任何字段的材料页。")
    sv = s["silent_views"]
    lines += ["", f"- 静默错误中律师点开过材料页的：{sv['opened']} / {sv['logged']} 个（{_pct(sv['opened'], sv['logged'])}）"]
    if s["no_log"]:
        lines.append(f"- 另有 {s['no_log']} 个案件读不到完整的运行日志，未计入本节（其中静默错误 {sv['no_log']} 个），"
                     "不当作「没点开」。")
    return lines


def _unfilled_lines(s: dict[str, Any]) -> list[str]:
    lines = [
        "## 系统和律师都没填上的字段",
        "",
        (f"共 {s['cases']} 个案件。审核页上的字段都看，本来就该空的也在内（起诉状里的仲裁机构、没有补充协议时的补充协议句等），"
        "高不等于抽取有问题；审核页不显示的中间字段不列。"),
        "「快照里没有」指模型没返回这一项，或分析时还没有这个字段：除联系人外，审核页上没有这一行，律师也没法填。",
        (f"「还带着{_TO_FILL}」指两边的值里都还有（如「{_TO_FILL}人民法院」），或一边有、另一边空着；"
        "不算进「两边都空」。按两者合计从多到少排。"),
        "",
    ]
    rows = [(key, c["blank"] + c["absent"], c["absent"], c["to_fill"]) for key, c in s["unfilled"].items()]
    if not rows:
        return lines + ["没有。"]
    lines += [f"| 字段 | 两边都空的案件数 | 占比 | 其中快照里没有 | 还带着{_TO_FILL}的案件数 |", "|---|---|---|---|---|"]
    for key, empty, absent, to_fill in sorted(rows, key=lambda r: (-(r[1] + r[3]), r[0])):
        lines.append(f"| `{key}` | {empty} | {_pct(empty, s['cases'])} | {absent} | {to_fill} |")
    return lines


def _draft_lines(s: dict[str, Any]) -> list[str]:
    """定稿收集情况（#451：看结论时要连同收集率一起看），与可能在 Word 里改过的字段。"""
    d, generated = s["drafts"], s["generated"]
    only_here = generated - s["cases"]
    lines = [
        "## 定稿收集情况",
        "",
        f"- 已生成：{generated} 件" + (
            f"，其中 {only_here} 件没记到系统交付的字段，不在开头的案件数里，只算进本节和下一节" if only_here else ""),
        (f"- 已交定稿：{d['submitted']} 件（{_pct(d['submitted'], generated)}），"
        f"其中上传 Word 文件的 {d['submitted'] - d['unmodified']} 件，标记「未修改」的 {d['unmodified']} 件"),
        f"- 交过之后又重新生成的：{d['outdated']} 件，仍算在已交里",
    ]
    if d["unreadable"]:
        lines.append(f"- 另有 {d['unreadable']} 件的定稿记录读不出，不知道交的是哪种，没算进已交")
    lines += [
        "",
        ("已生成 = 律师生成过起诉状或仲裁申请书、快照还没到期清除的。每件只算一次：重新上传、改了标记的按最后一次，"
        "撤回了的算没交。律师自愿交，交的可能多是改动大的，也可能相反，看下一节时要连同收集率一起看。"),
        "",
        "## 可能在 Word 里改过的字段",
        "",
        (f"共比对 {d['compared']} 件上传的 Word 文件；标记「未修改」的没有文件可比，不在内。判断与导出 eval 案卷时的提示相同："
        "律师最终确认的取值写在系统全文里，定稿里却没有了。代码按文字比，会漏也会多报。"
        "交过之后又重新生成的，按交上时对应的那一次比。"),
    ]
    if d["rendered"]:
        lines.append(f"其中 {d['rendered']} 件没存当时的系统全文，按现在的模板重新生成后再比（当时的原告信息表也不在的，用现在那份），可能多报。")
    if d["failed"]:
        lines.append(f"另有 {d['failed']} 件上传的文件读不到或比对时出错，没算进本节。")
    lines.append("")
    if not s["edited_in_word"]:
        return lines + ["没有。"]
    lines += ["| 字段 | 可能改过的件数 |", "|---|---|"]
    return lines + [f"| `{k}` | {v} |" for k, v in sorted(s["edited_in_word"].items(), key=lambda kv: (-kv[1], kv[0]))]


def render(s: dict[str, Any]) -> str:
    """中文 Markdown 报告：只有字段 key、类别与计数。"""
    n = s["cases"]
    lines = ["# 抽取质量信号（线上案件快照）", ""]
    if s["unreadable"]:
        lines += [f"> ⚠️ 另有 {s['unreadable']} 件的快照读不出或内容损坏，以下都没有统计（不分开始日期）。", ""]
    if not s["generated"]:
        return "\n".join(lines + ["还没有生成过起诉状的案件。", ""])
    if not n:
        return "\n".join(lines + ["生成过的案件都没记到系统交付的字段，只能统计定稿。", "", *_draft_lines(s), ""])
    edits = s["edits_per_case"]
    lines += [
        f"- 案件：{n} 个（生成过起诉状、且记到了系统交付的字段）；其中 {s['with_review']} 个记了交付时的校验结论，能还原审核页状态",
        (f"- 每个案件律师改的字段：平均 {sum(edits) / n:.1f} 个，最多 {max(edits)} 个，"
        f"一个都没改的 {sum(1 for e in edits if not e)} 个"),
        "",
        *_comparison_lines(s),
        "",
        "## 律师改得最多的字段",
        "",
        "| 字段 | 案件数 | 补填 | 清空 | 修改 | 改动率 |",
        "|---|---|---|---|---|---|",
    ]
    ranked = sorted(((k, c) for k, c in s["per_key"].items() if any(c[e] for e in EDIT_KINDS)),
                    key=lambda kc: (-sum(kc[1][e] for e in EDIT_KINDS) / kc[1]["cases"], kc[0]))
    for key, c in ranked:
        total = sum(c[e] for e in EDIT_KINDS)
        lines.append(f"| `{key}` | {c['cases']} | {c['补填']} | {c['清空']} | {c['修改']} | {_pct(total, c['cases'])} |")
    if not ranked:
        lines.append("| （律师没改过任何字段） | | | | | |")

    lines += ["", *_unfilled_lines(s)]

    lines += ["", "## 静默错误：审核页标「正常」、律师却改了（修改 / 清空）", ""]
    if s["silent"]:
        lines += ["| 字段 | 案件数 |", "|---|---|"]
        lines += [f"| `{k}` | {v} |" for k, v in sorted(s["silent"].items(), key=lambda kv: (-kv[1], kv[0]))]
    else:
        lines.append("没有。")
    if s["with_review"] < n:
        lines.append(f"\n另有 {n - s['with_review']} 个旧快照没记校验结论，还原不出审核页状态，未计入本节和下一节。")

    lines += ["", *_opened_lines(s)]

    lines += ["", "## 审核页状态与改动率", ""]
    lines += _rate_table("状态", {STATUS_LABELS.get(k, k): v for k, v in s["by_status"].items()},
                         list(STATUS_LABELS.values()))
    lines += ["", "以下两节只算交付时有值的字段（律师「修改 / 清空」才算改）。", "", "## 来源通道与改动率", ""]
    lines += _rate_table("通道", s["by_channel"], list(CHANNEL_LABELS.values()))
    lines += ["", "## confidence 分段与改动率", ""]
    lines += _rate_table("confidence", s["by_conf"], list(CONF_BUCKETS))
    lines.append("\n分数越高、改动率应越低；不是这样，说明 confidence 的权重需要调整。")

    lines += ["", "## 断点：律师选了第几个候选", ""]
    if s["choices"]:
        lines += ["| 断点类型 | 字段 | 作答次数 | 选择分布 | 提示 |", "|---|---|---|---|---|"]
        for (kind, key), c in sorted(s["choices"].items()):
            total = sum(c.values())
            dist = "、".join(f"{k} {v}" for k, v in sorted(c.items(), key=lambda kv: (-kv[1], kv[0])))
            top = max(c.values())
            hint = "几乎总选同一个，可考虑改成规则" if total >= SAME_CHOICE_MIN and top / total >= SAME_CHOICE_SHARE else ""
            lines.append(f"| {kind} | `{key}` | {total} | {dist} | {hint} |")
    else:
        lines.append("没有记了候选项的断点作答。")
    if s["old_rounds"]:
        lines.append(f"\n另有 {s['old_rounds']} 轮作答来自旧快照，没记候选项，未计入。")

    lines += ["", "## 起诉状就绪度", "", _ready_line("交给律师时", s["delivered_ready"]),
              _ready_line("律师生成时", s["final_ready"]),
              "", "生成时的就绪度对律师最终确认的字段重新校验：没解决的冲突同样不算就绪。"]
    lines += ["", *_draft_lines(s), ""]
    return "\n".join(lines)
