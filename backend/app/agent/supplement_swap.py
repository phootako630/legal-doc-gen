# 补充材料（#598）、改选本案合同（#640）换好之后的收尾：换案件快照，删去掉的材料的暂存文件和旧的分析结果。
#
# 换结果是一条 UPDATE（checkpoint.swap_in_supplement），之后的几步可能出错、被重启打断，所以要用的都登记在 supplements 表里，全做完
# 才删登记：没做完的由每小时与启动时的清理、下一次生成、作答或补充补上。收尾随时可能与新的一次补充同时进行，只动读到的那条登记
# 写明的旧 thread 和文件。
from __future__ import annotations

import asyncio
from weakref import WeakValueDictionary

from app.agent import checkpoint
from app.agent.graph import get_graph
from app.services import case_snapshot, file_store, run_log

# 会话编号 → 收尾用的锁；没有人拿着、等着时自动去掉
_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


async def settle(run_id: str) -> None:
    """
    收尾；没有换好的补充时什么也不做。换快照只做一次：之后的作答、生成都记在换好的那份里，再换会冲掉。
    快照没写成、删除出错都不挡住律师，留着登记下次再做。

    同一案件一次只有一处在收尾，拿到锁才读登记：每小时的清理与作答、生成同时进来，都读到「快照还没换」的话，后换的会冲掉
    前一处换好之后记进去的答案。
    """
    async with _locks.setdefault(run_id, asyncio.Lock()):
        await _settle(run_id)


async def _settle(run_id: str) -> None:
    done = await checkpoint.load_swapped(run_id)
    if done is None:
        return
    saved = done.snapshot_saved
    if not saved and (saved := case_snapshot.supplement(run_id, done.files, done.applied)):
        await checkpoint.mark_snapshot_saved(run_id, done.thread)
    if await _delete_replaced(done) and saved:
        await checkpoint.drop_supplement(run_id, done.thread)


async def _delete_replaced(done: checkpoint.Supplement) -> bool:
    """删旧的分析结果和去掉的材料，返回是否都删了。别的案件读不出来、不知道文件有没有人用的，不删。"""
    errors: list[Exception] = []
    try:
        await checkpoint.delete_thread(done.replaces)
        record = await checkpoint.load_run(done.run_id)
        if record is None:
            return True  # 案件刚到期清除，登记与文件随它清
        used = await used_elsewhere(record, done.unused)
        for file_id in done.unused:
            if file_id not in used:
                try:
                    file_store.remove(file_id)
                except OSError as exc:
                    errors.append(exc)
    except Exception as exc:  # noqa: BLE001 — 尽力而为，见 settle
        errors.append(exc)
    if errors:
        run_log.log_event("supplement_settle_error", run_id=done.run_id, error=type(errors[0]).__name__)
    return not errors


async def used_elsewhere(record: checkpoint.RunRecord, file_ids: list[str]) -> set[str]:
    """
    这些暂存文件里，同一账号的别的案件也在用的：开始分析的响应丢了、律师改了材料类型再点一次，会用同一批上传发起两个案件。
    只看同一账号的，暂存编号别的账号拿不到。有案件读不出来时照常抛出，由调用方按「都可能在用」处理。
    """
    wanted, used = set(file_ids), set()
    if not wanted:
        return used
    graph = await get_graph()
    for other in await checkpoint.all_runs():
        if other.run_id == record.run_id or (None not in (other.owner, record.owner) and other.owner != record.owner):
            continue
        snapshot = await graph.aget_state(checkpoint.thread_config(other.thread))
        files = list(snapshot.values.get("files") or [])
        if other.supplement_thread and (attempt := await checkpoint.load_supplement(other.run_id)):
            files += attempt.files
        used |= wanted & {f.get("file_id") for f in files}
    return used
