# 把案件的几项信息（合同编号、被告、工程地点、经办账号、开始与生成时间）抄进起诉登记库（#392）。
#
# 不在分析、保存、生成的流程里写登记库：打开登记表、读取左侧导航的件数、律师读取分给自己的登记、
# 读取待补传定稿的案件时，以及每小时清除到期案件之前，从会话登记里抄一遍。
# 登记库出问题因此挡不住律师，漏抄的下一次自动补上。案件清除后，登记表靠抄下来的这几项显示状态。
# 失败只记异常类型：内容含当事人名称，不进运行日志。
from __future__ import annotations

import asyncio

from app import config
from app.agent import checkpoint
from app.agent.graph import get_graph
from app.services import register_store, run_log
from app.services.register_store import SyncedCase


async def _read(record: checkpoint.RunRecord, unchanged: bool) -> SyncedCase:
    synced = SyncedCase(
        run_id=record.run_id,
        owner=record.owner,
        contract_no=None,
        defendant=None,
        project_site=None,
        started_at=record.created_at,
        expires_at=record.expires_at,
        generated_at=record.first_generated_at,
        case_version=record.version,
        settled=unchanged,
    )
    if unchanged:
        return synced
    graph = await get_graph()
    snapshot = await graph.aget_state({"configurable": {"thread_id": record.run_id}})
    if snapshot.values:  # 为空：刚登记还没写下第一份 checkpoint，或读的途中被清除，保留已抄的
        fields = snapshot.values.get("extracted_fields") or {}
        # 读到了、只是没有值的写成空串：律师清空了合同编号，不能还留着旧的
        synced.contract_no = record.shown(fields, "contract_no") or ""
        synced.defendant = record.shown(fields, "defendant_name") or ""
        synced.project_site = record.shown(fields, "project_site") or ""
        synced.settled = not snapshot.tasks
    return synced


async def sync() -> bool:
    """抄一遍上线后开始的案件，返回是否全部抄成。一个案件读不出来，不影响其余的。"""
    ok = True
    try:
        since = await asyncio.to_thread(register_store.launched_at)
        settled = await asyncio.to_thread(register_store.settled_versions)
        cases = []
        for record in await checkpoint.all_runs():
            # 开启登录时没有账号记录的是旧会话，不知道是谁的
            if record.created_at < since or (config.AUTH_ENABLED and record.owner is None):
                continue
            try:
                cases.append(await _read(record, settled.get(record.run_id) == record.version))
            except Exception as exc:  # noqa: BLE001
                run_log.log_event("register_sync_error", run_id=record.run_id, error=type(exc).__name__)
                ok = False
        await asyncio.to_thread(register_store.save_cases, cases)
    except Exception as exc:  # noqa: BLE001 — 登记库写不了时，案件照常清除、登记表照常打开
        run_log.log_event("register_sync_error", error=type(exc).__name__)
        return False
    return ok


async def purge() -> None:
    try:
        entries, cases = await asyncio.to_thread(register_store.purge)
        run_log.log_event("purge_register", entries=entries, cases=cases)
    except Exception as exc:  # noqa: BLE001 — 清理是尽力而为
        run_log.log_event("purge_register_error", error=type(exc).__name__)
