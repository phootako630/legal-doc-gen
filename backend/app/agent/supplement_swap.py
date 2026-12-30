# 补充材料换好之后的收尾（#598）：换案件快照，删去掉的材料的暂存文件和旧的分析结果。
#
# 换结果是一条 UPDATE（checkpoint.swap_in_supplement），之后的几步可能被重启打断，所以要用的都登记在 supplements 表里，
# 每一步重做一遍结果不变，最后才删登记：没做完的由每小时的清理、下一次生成或作答补上。
from __future__ import annotations

from app.agent import checkpoint
from app.agent.graph import get_graph
from app.services import case_snapshot, file_store


async def settle(run_id: str) -> None:
    """收尾；没有换好的补充时什么也不做。"""
    record = await checkpoint.load_run(run_id)
    if record is None or record.supplement_thread is None or record.supplement_unfinished:
        return
    done = await checkpoint.load_supplement(run_id)
    if done is None:
        return
    case_snapshot.supplement(run_id, done.files, done.applied)
    used = await used_elsewhere(record, done.unused)
    for file_id in done.unused:
        if file_id not in used:
            file_store.remove(file_id)
    await checkpoint.delete_thread(done.replaces)
    await checkpoint.drop_supplement(run_id, done.thread)


async def used_elsewhere(record: checkpoint.RunRecord, file_ids: list[str]) -> set[str]:
    """
    这些暂存文件里，同一账号的别的案件也在用的：开始分析的响应丢了、律师改了材料类型再点一次，会用同一批上传发起两个案件。
    只看同一账号的，暂存编号别的账号拿不到。
    """
    wanted, used = set(file_ids), set()
    if not wanted:
        return used
    graph = await get_graph()
    for other in await checkpoint.all_runs():
        if other.run_id == record.run_id or (None not in (other.owner, record.owner) and other.owner != record.owner):
            continue
        snapshot = await graph.aget_state({"configurable": {"thread_id": other.thread}})
        files = list(snapshot.values.get("files") or [])
        if other.supplement_thread and (attempt := await checkpoint.load_supplement(other.run_id)):
            files += attempt.files
        used |= wanted & {f.get("file_id") for f in files}
    return used
