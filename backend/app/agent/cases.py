# 我的案件（#359）：列出本人的案件、到期后待补传定稿的案件，保存律师的修改、记下生成过起诉状。
#
# 案件就是一次分析会话，登记与修改存在 checkpoint 库的 run_meta（见 checkpoint.py），状态由 runner.read_case 推出。
# 提交时都带所见版本，不是最新的抛 CaseChanged，由路由返回冲突和最新内容；内容含当事人名称，一律不进运行日志。
from __future__ import annotations

import asyncio

from app.agent import checkpoint, register_sync, runner, supplement_swap
from app.agent.state import CaseSummary
from app.services import final_draft, register_store, run_log
from app.services.register_store import ExpiredCase


async def _summary(record: checkpoint.RunRecord, was_running: bool) -> CaseSummary:
    summary = CaseSummary(
        run_id=record.run_id,
        status="unreadable",
        created_at=record.created_at,
        expires_at=record.expires_at,
        changed_since_generated=record.changed_since_generated,
    )
    try:
        snapshot, summary.status = await runner.read_case(record)
    except Exception as exc:  # noqa: BLE001 — 一个案件读不出来（多半是一时的），不能让其余案件都打不开
        run_log.log_event("case_unreadable", run_id=record.run_id, error=type(exc).__name__)
        return summary
    if was_running:  # 列登记的途中恰好跑完的，登记是旧的，见 runner._collect
        summary.status = "analyzing"
    summary.can_reanalyze = runner.can_reanalyze(snapshot, summary.status)
    summary = summary.model_copy(update=runner.supplement_state(record, summary.status))
    fields = snapshot.values.get("extracted_fields") or {}
    files = snapshot.values.get("files") or []
    summary.defendant_name = record.shown(fields, "defendant_name")
    summary.project_site = record.shown(fields, "project_site")
    summary.first_file = files[0].get("filename") if files else None
    return summary


async def list_cases(user: str | None) -> list[CaseSummary]:
    """该账号发起、还没到期的案件，最新的在前。"""
    running = runner.running_cases()
    cases = [await _summary(record, record.run_id in running) for record in await checkpoint.list_runs(user)]
    if final_draft.enabled():
        # 每个案件读两个小文件，用默认线程池
        await asyncio.to_thread(_add_final_drafts, cases, user)
    return cases


def _add_final_drafts(cases: list[CaseSummary], user: str | None) -> None:
    for case in cases:
        case.final_draft = final_draft.state(case.run_id, user)


async def pending_final_drafts(user: str | None) -> tuple[list[ExpiredCase], bool]:
    """
    该账号已到期、还能补传定稿的案件（#453），按第一次生成的时间排，晚的在前。显示的几项只取自登记库；快照只用来判断是谁的、
    生成过没有、交过没有、还在不在，不拿里面的内容给律师看（律所同意的用途只限评测与统计）。
    第二项是有没有列全：本人有案件还没抄进登记库、或快照一时读不出，这次列不出来时为 False。
    """
    # 刚到期、还没等到每小时一次清理的案件，登记库里可能没有，或还是生成之前抄的：先抄一遍
    synced = await register_sync.sync()
    # 没抄成的可能是别人的案件，或本人之前已抄过的：只看本人有没有真列不出来的，免得没有要补传的律师也看到提示
    expired = [] if synced else await checkpoint.expired_run_ids()

    def load() -> tuple[list[ExpiredCase], bool]:
        rows, unread = [], False
        for case in register_store.expired_cases(user):
            pending = final_draft.is_pending(case.run_id, user)
            if pending:
                rows.append(case)
            elif pending is None and case.generated_at is not None:
                # 登记库里没有生成时间的不算：多半没生成过，本来就不列；也可能生成过、还没抄到，这里分不出来
                unread = True
        # 没抄进登记库、快照又读不出的，不知道是谁的，不提示
        missing = set(expired) - {c.run_id for c in rows}
        uncopied = any(final_draft.is_pending(run_id, user) for run_id in missing)
        return rows, not (unread or uncopied)

    return await asyncio.to_thread(load)


async def _reject(run_id: str, user: str | None) -> None:
    """没写进去：查明原因并抛出。别人的案件与不存在的同样处理。"""
    record = await checkpoint.load_run(run_id)
    if record is None or not await checkpoint.can_access(run_id, user):
        raise KeyError(run_id)
    if await checkpoint.is_expired(run_id):
        raise runner.CaseExpired(run_id)
    raise runner.CaseChanged(run_id)


async def save_edits(run_id: str, user: str | None, version: int, edits: dict[str, str]) -> int:
    """存下律师在审核页的全部修改，返回新版本号。"""
    if runner.is_running(run_id) or not await checkpoint.save_edits(run_id, user, version, edits):
        await _reject(run_id, user)
    return version + 1


async def mark_generated(run_id: str, user: str | None, version: int | None) -> None:
    """
    记下用这个版本生成了起诉状。version 为空是升级前就开着的旧页面：记不上也照常生成，不报错。
    案件正在分析时（补充材料、改选本案合同后重跑、断点作答还在处理）一律不能生成，旧页面也一样。
    """
    if await checkpoint.can_access(run_id, user):
        if runner.is_running(run_id):
            raise runner.CaseChanged(run_id)
        await supplement_swap.settle(run_id)  # 起诉状要记进换好之后的那份案件快照
        # 收尾的途中可能刚受理了一次补充（或改选）。从这里到 UPDATE 排进数据库线程之间不会让出（checkpoint 的连接已打开、锁没人占），
        # 之后才受理的，读写都排在它后面，等于先生成、再补充
        if runner.is_running(run_id):
            raise runner.CaseChanged(run_id)
    if not await checkpoint.mark_generated(run_id, user, version) and version is not None:
        await _reject(run_id, user)
