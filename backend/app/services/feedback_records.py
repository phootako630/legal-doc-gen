# 只读读取案件库里的两种律师反馈：字段反馈（feedback 表）与意见反馈（general_feedback 表，#324）。
#
# 给每日反馈汇总（在后台线程里同步读）和 scripts/list_feedback.py 用：以只读方式另开连接，
# 不经 agent/checkpoint 的写连接，与运行中的服务互不阻塞（库是 WAL 模式，读不挡写）。
# 表由 agent/checkpoint.get_saver 建；库或表还不存在（服务没以新版本启动过）时按「没有反馈」处理。
from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass

from app import config

# 两种反馈说明原文的字数上限（routers/feedback 与 routers/general_feedback 共用，前端 lib/general-feedback 同值）
COMMENT_MAX_LENGTH = 1000
# 以下三组显示文字与前端逐项相同，由 tests/test_repo_rules.py「前后端字段契约」守住（#347）
# 字段反馈分类（routers/feedback.FeedbackCategory）→ 中文，前端 components/review/FeedbackDialog.tsx
FIELD_CATEGORY_LABELS = {
    "wrong_value": "取值错误",
    "missing": "缺失或未抽取",
    "wrong_source": "来源或页码错误",
    "other": "其他",
}
# 意见反馈分类（routers/general_feedback.GeneralFeedbackCategory）→ 中文，前端 lib/general-feedback.ts
GENERAL_CATEGORY_LABELS = {
    "bug": "功能异常",
    "hard_to_use": "使用不便",
    "suggestion": "改进建议",
}
# 所在步骤（routers/client_errors.ClientStep）→ 中文，前端步骤条 components/layout/Stepper.tsx（没有 other）
STEP_LABELS = {
    "upload": "上传材料",
    "processing": "智能分析",
    "review": "审核确认",
    "preview": "预览下载",
    "other": "其他",
}


@dataclass(frozen=True)
class FieldFeedback:
    run_id: str
    field_key: str | None  # None 表示整体反馈
    category: str
    comment: str | None
    created_at: float


@dataclass(frozen=True)
class GeneralFeedback:
    category: str
    step: str
    username: str | None
    run_id: str | None
    comment: str
    created_at: float


def _query(sql: str, params: tuple, db_path: str | None) -> list[tuple]:
    path = db_path or config.CHECKPOINT_DB_PATH
    if path == ":memory:" or not os.path.exists(path):
        return []
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            return []
        raise
    finally:
        conn.close()


def _range(since: float | None, until: float | None) -> tuple[str, tuple]:
    clauses, params = [], []
    if since is not None:
        clauses.append("created_at >= ?")
        params.append(since)
    if until is not None:
        clauses.append("created_at < ?")
        params.append(until)
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), tuple(params)


def field_feedback(
    since: float | None = None,
    until: float | None = None,
    run_id: str | None = None,
    db_path: str | None = None,
) -> list[FieldFeedback]:
    """按时间顺序列出 [since, until) 内的字段反馈（时间为 Unix 秒）；给 run_id 时只列该会话的。"""
    where, params = _range(since, until)
    if run_id is not None:
        where += (" AND" if where else " WHERE") + " run_id = ?"
        params += (run_id,)
    rows = _query(
        "SELECT run_id, field_key, category, comment, created_at FROM feedback"
        f"{where} ORDER BY created_at, id",
        params,
        db_path,
    )
    return [FieldFeedback(*row) for row in rows]


def general_feedback(
    since: float | None = None, until: float | None = None, db_path: str | None = None
) -> list[GeneralFeedback]:
    """按时间顺序列出 [since, until) 内的意见反馈。"""
    where, params = _range(since, until)
    rows = _query(
        "SELECT category, step, username, run_id, comment, created_at FROM general_feedback"
        f"{where} ORDER BY created_at, id",
        params,
        db_path,
    )
    return [GeneralFeedback(*row) for row in rows]
