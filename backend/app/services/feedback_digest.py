# 每日反馈汇总（#324）：每日小结写好后，把小结与律师反馈拼成一封纯文本邮件发给维护者，并记录发送状态。
#
# 磁盘上的小结文件内容不变（仍不含任何反馈原文）；邮件在发送时拼接，依次为：
#   一、需要关注：小结原有的告警 + 还没发出的日期；
#   二、运行小结：小结文件全文；
#   三、当天（北京时间）的意见反馈，含说明原文；
#   四、当天的字段反馈：只列字段 key、分类、会话号前 8 位，不含说明（说明可能有当事人名称、金额，不离开服务器）；
#   五、近 7 天字段反馈统计：字段 × 分类 的不同会话数，由代码计算（同一会话反复提交只算一次）。
#
# 发送状态与小结文件分开记录：小结目录旁的 <小结目录>_mail/YYYY-MM-DD.json（目录 0700、文件 0600），
# 记首次尝试时间、已发送时间、失败次数、首次失败时间、是否已放弃。发信前先记一条「待发」状态：文件写好后、
# 发信途中进程被杀，下一轮也能从状态看到这一天并补发（#326 第 1 轮评审）。没有状态记录的日期从不补发
# （刚配好邮箱、从备份恢复时不把之前几个月的小结一口气发出去）。没发出的日期每轮重试，从首次尝试起满 24 小时放弃，
# 并写进下一封邮件的「需要关注」。语义是「至少发一次」：进程恰在 SMTP 服务器收下邮件后、记下已发送前被杀，
# 下一轮会再发一封。日志只记日期、次数和异常类型，不记邮件内容和账号密码。
from __future__ import annotations

import contextlib
import json
import logging
import os
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

from app import config
from app.services import feedback_records
from app.services.mailer import Mailer

logger = logging.getLogger(__name__)

# 与 daily_summary.BEIJING 相同（中国不实行夏令时，固定 UTC+8）；不导入它，免得两个模块互相导入
BEIJING = timezone(timedelta(hours=8))
SUBJECT_PREFIX = "[起诉状系统反馈]"
GIVE_UP_AFTER = timedelta(hours=24)
STATS_DAYS = 7
# daily_summary.render 写「需要关注」的标题；改那边的格式时同步这里（test_feedback_digest 守着）
_SUMMARY_ALERT_HEADING = "## ⚠️ 需要关注"


def subject(day: date) -> str:
    return f"{SUBJECT_PREFIX} 每日反馈汇总 {day.isoformat()}"


def _day_start(day: date) -> float:
    return datetime.combine(day, time(0), BEIJING).timestamp()


def _clock(ts: float) -> str:
    return datetime.fromtimestamp(ts, BEIJING).strftime("%H:%M")


def summary_alerts(summary_text: str) -> list[str]:
    """小结文件开头「需要关注」下列出的告警（没有则为空）。"""
    lines = summary_text.splitlines()
    if _SUMMARY_ALERT_HEADING not in lines:
        return []
    out = []
    for line in lines[lines.index(_SUMMARY_ALERT_HEADING) + 1:]:
        if not line.startswith("- "):
            break
        out.append(line[2:])
    return out


def _general_section(day: date, db_path: str | None) -> list[str]:
    start = _day_start(day)
    rows = feedback_records.general_feedback(start, start + 86400, db_path)
    lines = [f"三、意见反馈（{day.isoformat()}，共 {len(rows)} 条，含律师原文）"]
    if not rows:
        return lines + ["- 无"]
    labels, steps = feedback_records.GENERAL_CATEGORY_LABELS, feedback_records.STEP_LABELS
    for r in rows:
        lines.append(
            f"- {_clock(r.created_at)} [{labels.get(r.category, r.category)}] "
            f"步骤：{steps.get(r.step, r.step)}；账号：{r.username or '（未登录）'}；"
            f"会话：{r.run_id or '无'}"
        )
        # 原文逐行缩进：律师写的换行、「- 」开头的行不会被看成新的一条
        lines += [f"    {line}" for line in r.comment.splitlines()]
    return lines


def _field_section(day: date, db_path: str | None) -> list[str]:
    start = _day_start(day)
    rows = feedback_records.field_feedback(start, start + 86400, db_path=db_path)
    lines = [f"四、字段反馈（{day.isoformat()}，共 {len(rows)} 条；说明原文不发出，需要时上服务器用 list_feedback.py 查看）"]
    if not rows:
        return lines + ["- 无"]
    labels = feedback_records.FIELD_CATEGORY_LABELS
    for r in rows:
        lines.append(
            f"- {_clock(r.created_at)} {r.field_key or '（整体）'} "
            f"[{labels.get(r.category, r.category)}] 会话 {r.run_id[:8]}"
        )
    return lines


def field_stats(day: date, db_path: str | None = None) -> dict[tuple[str, str], int]:
    """截至 day（含）近 7 天的字段反馈：(字段 key 或「（整体）」, 分类) → 不同会话数。"""
    since = _day_start(day - timedelta(days=STATS_DAYS - 1))
    rows = feedback_records.field_feedback(since, _day_start(day) + 86400, db_path=db_path)
    runs: dict[tuple[str, str], set[str]] = defaultdict(set)
    for r in rows:
        runs[(r.field_key or "（整体）", r.category)].add(r.run_id)
    return {k: len(v) for k, v in runs.items()}


def _stats_section(day: date, db_path: str | None) -> list[str]:
    first = day - timedelta(days=STATS_DAYS - 1)
    lines = [f"五、近 {STATS_DAYS} 天字段反馈统计（{first.isoformat()} 至 {day.isoformat()}，按不同会话计）"]
    stats = field_stats(day, db_path)
    if not stats:
        return lines + ["- 无"]
    labels = feedback_records.FIELD_CATEGORY_LABELS
    lines.append("字段 | 分类 | 会话数")
    for (field, category), n in sorted(stats.items(), key=lambda kv: (-kv[1], kv[0])):
        lines.append(f"{field} | {labels.get(category, category)} | {n}")
    return lines


def compose(day: date, summary_text: str, unsent: list[str], db_path: str | None = None) -> str:
    """拼出 day 的每日反馈汇总邮件正文（纯文本）。unsent：还没发出的其他日期的说明。"""
    attention = summary_alerts(summary_text) + unsent
    parts = [
        [f"每日反馈汇总 {day.isoformat()}（北京时间）"],
        ["一、需要关注", *([f"- {a}" for a in attention] or ["- 无"])],
        ["二、运行小结", summary_text.rstrip("\n")],
        _general_section(day, db_path),
        _field_section(day, db_path),
        _stats_section(day, db_path),
    ]
    return "\n\n".join("\n".join(p) for p in parts) + "\n"


# ── 发送状态 ─────────────────────────────────────────────────────────────────


def state_dir(summary_dir: str | None = None) -> str:
    """发送状态目录：小结目录旁的 <小结目录>_mail。"""
    return os.path.normpath(summary_dir or config.DAILY_SUMMARY_DIR) + "_mail"


def _state_path(day: date, summary_dir: str | None) -> str:
    return os.path.join(state_dir(summary_dir), f"{day.isoformat()}.json")


def _load(day: date, summary_dir: str | None) -> dict | None:
    try:
        with open(_state_path(day, summary_dir), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _save(day: date, state: dict, summary_dir: str | None) -> None:
    """原子写（目录 0700、文件 0600）：写一半失败不留残缺的状态文件。"""
    path = _state_path(day, summary_dir)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = f"{path}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def _states(summary_dir: str | None) -> dict[date, dict]:
    directory = state_dir(summary_dir)
    out = {}
    for name in sorted(os.listdir(directory)) if os.path.isdir(directory) else []:
        if not name.endswith(".json"):
            continue
        with contextlib.suppress(ValueError):
            day = date.fromisoformat(name[:-5])
            state = _load(day, summary_dir)
            if state is not None:
                out[day] = state
    return out


def _unsent_notes(day: date, summary_dir: str | None) -> tuple[list[str], list[date]]:
    """其他日期里还没发出、也还没在已发出的邮件里提过的；返回（说明, 其中已放弃的日期）。
    失败次数为 0 的是发信途中被打断（进程被杀等）、不知道发没发出的。"""
    notes, gave_up = [], []
    for other, state in _states(summary_dir).items():
        if other == day or state.get("sent_at") or state.get("reported"):
            continue
        failures = state.get("failures", 0)
        what = f"{other.isoformat()} 的每日反馈汇总"
        if state.get("gave_up_at"):
            if failures:
                notes.append(f"{what} 24 小时内没能发出，已放弃重试（服务器上的小结文件仍在）")
            else:
                notes.append(f"{what}发送中断、未确认发出，24 小时内没能补发，已放弃重试（服务器上的小结文件仍在）")
            gave_up.append(other)
        elif failures:
            notes.append(f"{what}还没发出（已失败 {failures} 次，仍在重试）")
        else:
            notes.append(f"{what}发送中断、未确认发出，仍在重试")
    return notes, gave_up


def _try_save(day: date, state: dict, summary_dir: str | None, what: str) -> bool:
    """记发送状态；写不下（磁盘满、权限）只记警告，不让发信影响小结。"""
    try:
        _save(day, state, summary_dir)
        return True
    except OSError as exc:
        logger.warning("每日反馈汇总 %s 记录%s失败：%s", day.isoformat(), what, type(exc).__name__)
        return False


def send_day(day: date, mailer: Mailer, now: datetime, summary_dir: str | None = None) -> bool:
    """读 day 的小结文件、拼邮件、发送，并记录结果；返回是否发出。除进程被杀（BaseException）外不抛异常。"""
    path = os.path.join(summary_dir or config.DAILY_SUMMARY_DIR, f"{day.isoformat()}.md")
    state = _load(day, summary_dir)
    if state and state.get("sent_at"):
        return True
    if state is None:
        # 先记「待发」：发信途中进程被杀，下一轮 retry_unsent 能看到这一天
        state = {"failures": 0, "attempted_at": now.isoformat()}
        _try_save(day, state, summary_dir, "待发状态")
    try:
        with open(path, encoding="utf-8") as f:
            summary_text = f.read()
        unsent, gave_up = _unsent_notes(day, summary_dir)
        mailer.send(subject(day), compose(day, summary_text, unsent))
    except Exception as exc:  # noqa: BLE001 — 只记异常类型：原文可能带邮件地址或服务器回显
        state["failures"] = state.get("failures", 0) + 1
        state["first_failure_at"] = state.get("first_failure_at") or now.isoformat()
        logger.warning(
            "每日反馈汇总 %s 发送失败（第 %d 次）：%s", day.isoformat(), state["failures"], type(exc).__name__
        )
        _try_save(day, state, summary_dir, "失败状态")
        return False
    logger.info("每日反馈汇总 %s 已发送", day.isoformat())
    # 记不下「已发送」时下一轮可能重发一封：宁可重复，不丢
    _try_save(day, {**state, "sent_at": now.isoformat()}, summary_dir, "已发送状态")
    # 已放弃的日期在这封邮件的「需要关注」里提过了，以后不再重复
    for other in gave_up:
        other_state = _load(other, summary_dir)
        if other_state is not None:
            _try_save(other, {**other_state, "reported": True}, summary_dir, "已提醒状态")
    return True


def _started_at(state: dict) -> datetime:
    """24 小时的计时起点：首次尝试（旧状态没有 attempted_at 时用首次失败）。"""
    return datetime.fromisoformat(state.get("attempted_at") or state["first_failure_at"])


def retry_unsent(now: datetime, mailer: Mailer, summary_dir: str | None = None) -> None:
    """对没发出的日期重试；从首次尝试起满 24 小时的放弃（留给下一封邮件的「需要关注」）。
    每天单独兜底：某天的状态坏了不影响其他日期。"""
    for day, state in _states(summary_dir).items():
        if state.get("sent_at") or state.get("gave_up_at"):
            continue
        try:
            if now - _started_at(state) >= GIVE_UP_AFTER:
                _save(day, {**state, "gave_up_at": now.isoformat()}, summary_dir)
                logger.warning("每日反馈汇总 %s 24 小时内没能发出，已放弃重试", day.isoformat())
                continue
            send_day(day, mailer, now, summary_dir)
        except Exception as exc:  # noqa: BLE001 — 一天出错不中断其余日期
            logger.warning("每日反馈汇总 %s 重试出错：%s", day.isoformat(), type(exc).__name__)


def was_sent(day: date, summary_dir: str | None = None) -> bool:
    """day 的每日反馈汇总是否已发出（手动脚本据此提示结果）。"""
    state = _load(day, summary_dir)
    return bool(state and state.get("sent_at"))


def purge_old(today: date, summary_dir: str | None = None) -> int:
    """发送状态与小结同一保留期（RUN_LOG_RETENTION_DAYS）。"""
    cutoff = today - timedelta(days=config.RUN_LOG_RETENTION_DAYS)
    old = [day for day in _states(summary_dir) if day < cutoff]
    for day in old:
        os.remove(_state_path(day, summary_dir))
    return len(old)
