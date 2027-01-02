# Agent 运行封装：启动/恢复图，把图状态或 interrupt 收敛成对外的 CaseState。
#
# run_id 是会话编号；LangGraph 的 thread 一般就是它，补充过材料的是换进来的那次重跑的 thread（checkpoint.graph_thread，#598）。
# 分析在后台任务里跑：accept_analysis 受理后立即返回会话编号，run_analyze / run_analyze_once 等到跑完；同一请求编号
# （前端每次上传生成一个）只真正分析一次。reanalyze 让分析失败的案件从中断处接着跑（#373）。
# 补充材料后重新分析见 agent/supplement.py：在这里登记、放进后台（start_work），用同一套跑图的函数（run_graph）。
# read_case 推出案件状态（分析中 / 等您选择 / 失败……）；「我的案件」的列表与保存修改见 agent/cases.py。
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import time
import uuid
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import partial

from langgraph.types import Command, StateSnapshot

from app import config
from app.agent import checkpoint, register_sync, supplement_swap
from app.agent.graph import get_graph
from app.agent.state import (
    CaseState,
    CaseStatus,
    ContractOption,
    ContractUnclear,
    MergedMaterial,
    PendingDecision,
)
from app.services import (
    account_links,
    call_recorder,
    case_snapshot,
    file_store,
    llm_progress,
    run_log,
)
from app.services.breakpoint_answers import (
    Answers,
    kept_answer,
    previous_values,
    with_answer,
)
from app.services.case_contract import case_files, unclear_reason
from app.services.clause_location import refine_clause_locations
from app.services.contract_choice import (
    CONTRACT_CHOICE_KEY,
    PENDING_KIND,
    answer_error,
    choice_in_effect,
    listed_contracts,
)
from app.services.derived_fields import contract_unclear_fields
from app.services.error_category import error_types, lawyer_reason
from app.services.file_names import unique_filenames
from app.services.material_highlight import add_boxes, add_same_hit_boxes
from app.services.material_location import (
    find_material,
    locate_fields,
    locate_noted_fields,
    merged_materials,
)
from app.services.supplement_changes import (
    SupplementChange,
    filled_later,
    supplement_changes,
    system_values,
)
from app.services.word_material import find_word


async def _config(run_id: str) -> dict:
    """案件当前结果所在的 thread。"""
    return checkpoint.thread_config(await checkpoint.graph_thread(run_id))


def _interrupt_payload(snapshot) -> dict | None:
    """从快照的待执行任务里取出 interrupt 抛出的 payload（无则 None）。"""
    for task in snapshot.tasks:
        for intr in task.interrupts or []:
            return intr.value
    return None


def _asks_lawyer(snapshot: StateSnapshot, answers: Answers) -> bool:
    """停在要律师回答的断点上。问题没变、会沿用上次答案的断点（补充材料后）律师没见过，不算。"""
    payload = _interrupt_payload(snapshot)
    return payload is not None and kept_answer(payload["pending"], answers) is None


async def _stopped_at(run_id: str) -> StateSnapshot:
    """
    案件停在哪：正常就是最新的快照；没跑完又没有断点时，退回最近一份带断点的，让律师从那里重新作答。
    质保金、台数断点各在自己的节点里，作答后节点已经跑完，之后的步骤出错或被重启打断，最新快照里就没有断点了；
    只看它，前几分钟的识别会白费。补充材料后律师重新答了一个断点、后面的断点自动沿用上次的答案时出错，同样退回律师答的那个。
    从没停过断点的（首次分析就失败）仍返回最新的那份。
    """
    graph = await get_graph()
    record = await checkpoint.load_run(run_id)
    config = checkpoint.thread_config(record.thread if record else run_id)
    answers = (record.answers if record else None) or []
    snapshot = await graph.aget_state(config)
    if snapshot.tasks and not _asks_lawyer(snapshot, answers):
        async for past in graph.aget_state_history(config):
            if _asks_lawyer(past, answers):
                return past
    return snapshot


def _finished(snapshot: StateSnapshot) -> bool:
    """
    流程跑完了。不能看 snapshot.next：一步的结果已写下、下一份 checkpoint 还没写时被中断，next 是空的，
    但 tasks 还在。登记过却连第一份 checkpoint 都没写下的（进程很早就被杀），values 为空。
    """
    return bool(snapshot.values) and not snapshot.tasks


async def system_result(run_id: str) -> tuple[dict[str, str | None], bool]:
    """
    律师此刻看到的系统值（没跑完的，条款位置先统一写法），与流程是不是已经跑完。按 _stopped_at 取：作答后出错、退回断点的，最新那份快照里有没生效的答案。
    """
    snapshot = await _stopped_at(run_id)
    fields, finished = snapshot.values.get("extracted_fields") or {}, _finished(snapshot)
    if not finished:
        # 条款位置的写法到最后的校验才统一（nodes.validate_node）：不先统一，会把「第五条」与「第5.1条」当成有变化
        fields = copy.deepcopy(fields)
        refine_clause_locations(fields, case_files(snapshot.values.get("files") or []))
    return system_values(fields), finished


def _broken_off(snapshot: StateSnapshot) -> bool:
    """没跑完，也没停在断点上等律师：案件是「分析中」或「分析失败」，看有没有登记为进行中。"""
    return _interrupt_payload(snapshot) is None and not _finished(snapshot)


def _waited_s(snapshot) -> float | None:
    """断点快照写入（即暂停）距今的秒数；时间读不出时为 None。"""
    try:
        paused = datetime.fromisoformat(snapshot.created_at)
    except (TypeError, ValueError):
        return None
    return round((datetime.now(UTC) - paused).total_seconds(), 1)


async def _material_locations(
    run_id: str, values: dict, validations: list[dict], pending: dict | None
) -> dict:
    """
    审核工作区的材料定位（#246）与文字页上的高亮框（#252）。
    断点里带候选的字段按来源列出（#255），断点界面点候选时显示它的来源。
    另加派生字段、多份材料同等命中的字段（#256）。
    """
    fields = values.get("extracted_fields") or {}
    files = values.get("files") or []
    candidates = (pending or {}).get("field_options") or {}
    locations = locate_fields(run_id, fields, files, validations, candidates)
    locations |= locate_noted_fields(run_id, fields, files, validations, set(locations))
    return await _with_boxes(run_id, locations, fields, files)


async def refreshed_locations(
    run_id: str, fields: dict, refreshed: set[str], files: list[dict], validations: list[dict]
) -> dict:
    """
    审核页重算时重新推出的字段（refreshed 是它们的 key，#422）的材料定位，口径与形状同 _material_locations。
    fields 是重算用的全部字段：派生字段沿用的上游字段同等命中几份材料时，要按上游列出全部候选（#354）。
    """
    located = locate_noted_fields(run_id, fields, files, validations, set())
    kept = {key: loc for key, loc in located.items() if key in refreshed}
    return await _with_boxes(run_id, kept, fields, files)


async def _with_boxes(run_id: str, locations: dict, fields: dict, files: list[dict]) -> dict:
    """补高亮框与画框说明，并去掉同等命中候选里内部用的命中片段（add_same_hit_boxes）。"""
    boxed = await add_boxes(run_id, locations, fields, files)
    return await add_same_hit_boxes(run_id, boxed, files)


class CaseExpired(KeyError):
    """案件已过保留期。是 KeyError 的一种：不区分到期的调用方按「不存在」处理。"""


class CaseChanged(Exception):
    """案件在别处改过或断点已回答过：所见版本不是最新，或当前没有等待回答的断点。
    重新分析时表示案件已经不是「分析失败」：别处已在分析，或已经分析完。"""


class InvalidAnswer(Exception):
    """断点的答案不合要求（如没选主合同），没有收下，案件仍停在这个断点。消息是给律师看的原因。"""


class CannotContinue(Exception):
    """分析失败的案件没法从中断处接着跑，只能重新上传。消息是给律师看的原因。"""


@dataclass
class _Running:
    """一次正在进行的分析或断点作答。progress_id 是 llm_progress 里的任务编号。"""

    progress_id: str | None
    done: asyncio.Event = field(default_factory=asyncio.Event)
    # 以下只有首次分析与重新分析才有：后台任务占发起账号的名额。断点作答由请求自己执行，不占名额
    owner: str | None = None
    task: asyncio.Task[None] | None = None
    # 受理后完成；没受理就失败的带着原因
    accepted: asyncio.Future[None] | None = None


# 会话编号 → 正在进行的分析 / 断点作答。单进程部署，进程内字典即可；重启后自然为空，状态改由 `_status` 按图的进度判定。
_running: dict[str, _Running] = {}


# 会话编号 → 上次分析失败的原因，给律师看。只留在内存：重启后没有了，页面照样能重新分析
_failures: dict[str, str] = {}
# 会话编号 → 上次补充材料没有分析成功的原因，另放一份：原案件的结果还在，不算「分析失败」
supplement_failures: dict[str, str] = {}
# 会话编号 → 最近发起的一次是不是补充材料（#625）。跑完不去掉：读案件的途中恰好跑完的仍报「分析中」，要说得出跑的是哪一种
_supplementing: dict[str, bool] = {}


@contextmanager
def _mark_running(run_id: str, progress_id: str | None) -> Iterator[None]:
    """登记为进行中；同一案件同时只能有一处在跑，已有则抛 CaseChanged。查与登记之间没有 await，不会被插队。"""
    if run_id in _running:
        raise CaseChanged(run_id)
    entry = _running[run_id] = _Running(progress_id)
    _supplementing[run_id] = False
    try:
        yield
    finally:
        del _running[run_id]
        entry.done.set()


def is_running(run_id: str) -> bool:
    return run_id in _running


def running_cases() -> frozenset[str]:
    return frozenset(_running)


def _status(run_id: str, snapshot: StateSnapshot, record: checkpoint.RunRecord) -> CaseStatus:
    """
    状态判定，snapshot 来自 _stopped_at。顺序不能换：停在断点的流程也没跑完，断点要先于失败判断，
    作答后处理失败的才仍是「等您选择」。
    """
    if is_running(run_id):
        return "analyzing"
    if _interrupt_payload(snapshot):
        return "pending"
    if not _finished(snapshot):
        return "failed"
    return "review" if record.generated_version is None else "generated"


async def read_case(record: checkpoint.RunRecord) -> tuple[StateSnapshot, CaseStatus]:
    """案件停在哪（见 _stopped_at）与案件状态。"""
    # 读图之前先看一次：读的途中恰好跑完的，读到的是半路的状态，不能当成失败
    running = is_running(record.run_id)
    snapshot = await _stopped_at(record.run_id)
    return snapshot, "analyzing" if running else _status(record.run_id, snapshot, record)


# 这几步之后不再读材料原件：从这里接着跑，不需要暂存的扫描件还在
_STEPS_WITHOUT_ORIGINALS = frozenset({"qty_check", "retention", "validate"})


def _cannot_continue(snapshot: StateSnapshot) -> str | None:
    """
    分析失败的案件为什么没法从中断处接着跑；能接着跑为 None。
    扫描件原件按上传时间清除，可能比案件早几分钟：识别那几步取不到原件会当成没有文字接着往下走，所以先查清楚。
    """
    if snapshot.created_at is None:  # 登记之后、第一份 checkpoint 写下之前就中断了，材料没有存下来
        return "这个案件的材料没有保存下来，不能重新分析，请重新上传材料"
    if all(task.name in _STEPS_WITHOUT_ORIGINALS for task in snapshot.tasks):
        return None
    for f in snapshot.values.get("files") or []:
        if f.get("is_scanned") and f.get("file_id") and file_store.path(f["file_id"]) is None:
            return "这个案件的扫描件已到期清除，不能重新分析，请重新上传材料"
    return None


def can_reanalyze(snapshot: StateSnapshot, status: CaseStatus) -> bool:
    """页面据此区分「重新分析」与「只能重新上传」。"""
    return status == "failed" and _cannot_continue(snapshot) is None


def supplement_state(record: checkpoint.RunRecord, status: CaseStatus) -> dict:
    """补充材料相关的几项，案件详情与「我的案件」共用。"""
    failed = record.supplement_unfinished and status != "analyzing"
    return {
        "can_supplement": status in ("pending", "review", "generated"),
        "supplementing": status == "analyzing" and _supplementing.get(record.run_id, False),
        "supplement_failed": failed,
        "supplement_failure": supplement_failures.get(record.run_id) if failed else None,
        "failed_contract_choice": record.supplement_choice if failed else None,
        "generated_before_supplement": record.generated_before_supplement,
    }


def _contract_unclear(values: dict) -> ContractUnclear | None:
    """分不清本案合同时，是哪几份、为什么、影响哪些字段。"""
    files = values.get("files") or []
    reason = unclear_reason(files)
    if not reason:
        return None
    return ContractUnclear(
        contracts=[f.get("filename") or "" for f in files if f.get("identified_type") == "合同"],
        reason=reason,
        fields=contract_unclear_fields(values.get("extracted_fields") or {}),
    )


def current_choice(values: dict, record: checkpoint.RunRecord) -> dict | None:
    """当前的结果按律师的哪种选择认本案合同，见 contract_choice.choice_in_effect。"""
    return choice_in_effect(values.get("files") or [], values.get("source_ids"), record.answers or [])


def _contract_choice(values: dict, record: checkpoint.RunRecord) -> dict:
    """本案合同选的是什么、改选时可选哪几份，以及改选之前律师改过、要核对的字段。"""
    choice = current_choice(values, record)
    contracts = listed_contracts(values.get("files") or [], values.get("source_ids")) if choice else []
    before = record.before_supplement or {}
    return {
        "contract_choice": choice,
        "contract_options": [ContractOption(**c) for c in contracts],
        "edits_before_choice": before.get("edits_before_choice", {}) if record.generated_version is None else {},
    }


def _pending_decision(pending: dict, record: checkpoint.RunRecord) -> PendingDecision:
    """补充材料后重新问的断点，附上律师之前给这几栏定的值。"""
    previous = (
        previous_values(pending.get("field_keys") or [], record.edits, record.answers or [])
        if record.before_supplement
        else {}
    )
    return PendingDecision(**pending, previous_values=previous)


def _changes(record: checkpoint.RunRecord, status: CaseStatus, fields: dict) -> list[SupplementChange]:
    """「补充材料后有变化」。停在断点时派生字段还没算出来，跑完才列。"""
    before = record.before_supplement
    if before is None or status not in ("review", "generated"):
        return []
    later = None if before["finished"] else filled_later(fields)
    return supplement_changes(before["fields"], system_values(fields), before["edits"], later)


async def _collect(run_id: str) -> CaseState:
    was_running = is_running(run_id)
    # 登记先于图读出：中途别处改过时，交出去的是旧版本号配新内容，下次提交会被拒绝；反过来则会放过旧内容
    record = await checkpoint.load_run(run_id)
    if record is None:
        raise KeyError(run_id)
    snapshot, status = await read_case(record)
    if was_running:  # 读登记的途中恰好跑完：登记是旧的，补充材料的会被当成没成功。这次仍算分析中，页面稍后再取
        status = "analyzing"
    base = {
        "run_id": run_id,
        "status": status,
        "edits": record.edits,
        "version": record.version,
        "generated_version": record.generated_version,
        "expires_at": record.expires_at,
        "can_reanalyze": can_reanalyze(snapshot, status),
        "failure": _failures.get(run_id) if status == "failed" else None,
        **supplement_state(record, status),
    }
    if status in ("analyzing", "failed"):
        return CaseState(**base)
    values = snapshot.values
    # interrupt 发生在校验节点内部，节点未返回，校验结果、就绪度与断点取自 payload；材料定位与案件结果共用
    payload = _interrupt_payload(snapshot)
    source = payload or values
    pending = source.get("pending")
    validations = source.get("validations") or []
    case = CaseState(
        **base,
        extracted_fields=values.get("extracted_fields") or {},
        validations=validations,
        contract_unclear=_contract_unclear(values),
        **_contract_choice(values, record),
        readiness=source.get("readiness") or 0,
        pending=_pending_decision(pending, record) if pending else None,
        supplement_changes=_changes(record, status, values.get("extracted_fields") or {}),
        material_locations=await _material_locations(run_id, values, validations, pending),
        merged_materials=[
            MergedMaterial(**m) for m in merged_materials(run_id, values.get("files") or [])
        ],
    )
    run_log.log_event(
        "run_state",
        run_id=run_id,
        pending_kind=case.pending.kind if case.pending else None,
        readiness=case.readiness,
        conflicts=sum(1 for v in case.validations if v.get("is_conflict")),
        **run_log.field_summary(case.extracted_fields),
    )
    return case


# 保留期是对客户机密的承诺，不能依赖"恰好有新案件进来"才清理：
# 由服务启动时起的后台循环定时执行（见 main.py lifespan），resume 时也会单独拒绝过期会话。
_PURGE_INTERVAL_S = 3600


async def purge_expired_cases() -> None:
    """清除过期的 checkpoint 与上传文件。清理失败只记日志，不影响服务。"""
    try:
        await _log_abandoned()
    except Exception as exc:  # noqa: BLE001 — 统计失败不能挡住保留期清理
        run_log.log_event("abandoned_scan_error", error=type(exc).__name__)
    await _settle_supplements()
    # 起诉登记表（#392）：先抄下到期案件最后的状态，再清除案件；抄不下来也照常清除，保留期优先
    await register_sync.sync()
    try:
        runs = await checkpoint.purge_expired()
        files = await asyncio.to_thread(file_store.purge_expired)
        logs = await asyncio.to_thread(run_log.purge_old)
        # 线上案件快照（#157）：调用录制与案件快照，保留期 SNAPSHOT_RETENTION_DAYS
        calls = await asyncio.to_thread(call_recorder.purge_old)
        snapshots = await asyncio.to_thread(case_snapshot.purge_old, in_use=await checkpoint.supplement_sources())
        run_log.log_event("purge", runs=runs, files=files, logs=logs, calls=calls, snapshots=snapshots)
    except Exception as exc:  # noqa: BLE001 — 清理是尽力而为
        run_log.log_event("purge_error", error=type(exc).__name__)
    await register_sync.purge()


async def _settle_supplements() -> None:
    """补充材料换好之后没收尾完的，在这里补上。"""
    try:
        unsettled = await checkpoint.unsettled_supplements()
    except Exception as exc:  # noqa: BLE001 — 不能挡住保留期清理，下一次再补
        run_log.log_event("supplement_settle_error", error=type(exc).__name__)
        return
    for run_id in unsettled:
        try:
            await supplement_swap.settle(run_id)
        except Exception as exc:  # noqa: BLE001 — 一个案件出错不影响其余的
            run_log.log_event("supplement_settle_error", run_id=run_id, error=type(exc).__name__)


async def purge_account_links() -> None:
    """删除过期已久的邀请 / 重设链接。未开启登录时没有账号库，不为清理凭空建一个。"""
    if not config.AUTH_ENABLED:
        return
    try:
        links = await asyncio.to_thread(account_links.purge_old)
        run_log.log_event("purge_links", links=links)
    except Exception as exc:  # noqa: BLE001 — 清理是尽力而为
        run_log.log_event("purge_links_error", error=type(exc).__name__)


async def _log_abandoned() -> None:
    """过期时仍停在断点（含作答后没处理成功、等重新作答的）的会话记 abandoned（统计放弃率）；只记断点类型。
    单个会话读不出状态时跳过它（记一条 abandoned_scan_error），不影响其余会话和随后的清理。"""
    for run_id in await checkpoint.expired_run_ids():
        try:
            payload = _interrupt_payload(await _stopped_at(run_id))
        except Exception as exc:  # noqa: BLE001
            run_log.log_event("abandoned_scan_error", run_id=run_id, error=type(exc).__name__)
            continue
        if payload:
            pending = payload.get("pending") if isinstance(payload, dict) else None
            kind = pending.get("kind") if isinstance(pending, dict) else None
            run_log.log_event("abandoned", run_id=run_id, pending_kind=kind)


async def retention_loop(interval_s: float = _PURGE_INTERVAL_S) -> None:
    """启动时立即清理一次，之后每隔 interval_s 清理一次；随服务关闭被取消。"""
    while True:
        await purge_expired_cases()
        await purge_account_links()
        await asyncio.sleep(interval_s)


# ── 部署排空 ──────────────────────────────────────────────────────────────────
# 部署脚本重启前先 POST /drain：此后不再接新的分析 / 断点恢复（503「系统正在更新」），
# 再轮询 GET /busy 等进行中的归零才重启。先关入口再等归零，避免「读到 0 后又有人开始分析、
# 随即被重启打断」（#86 评审）。重启后是新进程，自然恢复接单。
_active_runs = 0
_draining = False


class Draining(Exception):
    """服务准备重启，暂不接新的分析 / 断点恢复。"""


def active_runs() -> int:
    return _active_runs


def is_draining() -> bool:
    return _draining


def start_draining() -> None:
    global _draining
    _draining = True


def _begin_run() -> None:
    """登记一个运行；排空中拒绝。与 _end_run 成对。"""
    global _active_runs
    if _draining:
        raise Draining()
    _active_runs += 1


def _end_run() -> None:
    global _active_runs
    _active_runs -= 1


# ── 发起分析 ──────────────────────────────────────────────────────────────────
# 首次分析、重新分析与补充材料都由 start_work 登记、放进后台任务：请求断开、律师离开页面都不影响它。
# 每个账号同时最多两个，免得一人占满模型与 OCR；断点作答不占名额。未开启登录（本地开发、eval）没有账号，不限制。
MAX_ANALYSES_PER_USER = 2


class TooManyAnalyses(Exception):
    """这个账号同时进行的分析已到上限。"""


# 分析的内容：完成登记、核对后调用收到的函数，表示已受理，接着跑到断点或跑完
Work = Callable[[Callable[[], None]], Awaitable[None]]


def start_work(
    run_id: str,
    work: Work,
    owner: str | None,
    progress_id: str | None = None,
    supplementing: bool = False,
) -> _Running:
    """
    查排空、名额、是否已在跑，登记并放到后台执行；没成功时记下给律师看的原因，补充材料的（supplementing）另放一份。
    整个函数没有 await：查与登记之间不会被插队，/busy 也不会漏掉刚受理的。
    """
    if run_id in _running:
        raise CaseChanged(run_id)
    mine = [e for e in _running.values() if e.task is not None and e.owner == owner]
    if owner is not None and len(mine) >= MAX_ANALYSES_PER_USER:
        raise TooManyAnalyses()
    _begin_run()
    failures = supplement_failures if supplementing else _failures
    failures.pop(run_id, None)
    accepted: asyncio.Future[None] = asyncio.get_running_loop().create_future()
    entry = _running[run_id] = _Running(progress_id or run_id, owner=owner, accepted=accepted)
    _supplementing[run_id] = supplementing

    async def run() -> None:
        run_log.set_run_id(run_id)
        with llm_progress.track(entry.progress_id, total_stages=3):
            await work(lambda: accepted.done() or accepted.set_result(None))

    def finished(task: asyncio.Task[None]) -> None:
        del _running[run_id]
        entry.done.set()
        _end_run()
        exc = asyncio.CancelledError() if task.cancelled() else task.exception()
        if exc is None:
            return
        if reason := lawyer_reason(exc):
            failures[run_id] = reason
        if accepted.done():
            # 发起的页面可能早已离开，没有人收到这个错误；写进度库失败这类不在节点里的，也没有节点的出错记录
            run_log.log_event("analyze_failed", run_id=run_id, **error_types(exc))
        elif task.cancelled():
            accepted.cancel()
        else:
            accepted.set_exception(exc)
            accepted.exception()  # 发起的请求已断开时没有人取，免得报「从未取出」

    entry.task = asyncio.create_task(run())
    # 最先登记的回调最先执行：等这个任务的人醒来时，登记已经注销
    entry.task.add_done_callback(finished)
    return entry


def _first_analysis(
    run_id: str,
    files: list[dict],
    internet_allowed: bool,
    owner: str | None,
    request: tuple[str, str] | None = None,
) -> Work:
    """从头分析一组材料。request 是（请求编号，请求摘要），与会话同时登记：失败后同一编号再来，认得出是同一个案件。"""

    async def work(accepted: Callable[[], None]) -> None:
        await checkpoint.record_run(run_id, owner, request)
        accepted()
        # 上传接口已给同名材料编号；直接调用分析接口的旧客户端、eval 也在这里兜底（#121）
        names = unique_filenames([f.get("filename", "") for f in files])
        named = [{**f, "filename": name} for f, name in zip(files, names)]
        case_snapshot.start(run_id, named, internet_allowed, owner)
        run_log.log_event(
            "run_start",
            files=len(named),
            scanned=sum(bool(f.get("is_scanned")) for f in named),
            internet_allowed=internet_allowed,
        )
        await run_graph(run_id, graph_input(named, internet_allowed), [])

    return work


def graph_input(files: list[dict], internet_allowed: bool) -> dict:
    """
    从头分析一组材料时，图的初始状态。source_id 从材料里取出来单放一项：留在材料里的话，提示词与 eval 回放时不同，录下的调用
    对不上。补充材料时据此认内容相同的（supplement._uploaded）。
    """
    return {
        "files": [{k: v for k, v in f.items() if k != "source_id"} for f in files],
        "source_ids": [f.get("source_id") for f in files],
        "internet_allowed": internet_allowed,
        "scanned_filenames": [f["filename"] for f in files if f.get("is_scanned")],
        "pending": None,
    }


async def run_graph(thread: str, given: dict | Command | None, answers: Answers) -> Answers:
    """
    跑到要律师回答的断点或跑完；given 为 None 是从中断处接着跑。途中的断点，问题与候选值和上次（answers）一样的，沿用上次
    的答案接着跑；返回沿用了的，按先后。
    """
    t0 = time.monotonic()
    graph = await get_graph()
    config = checkpoint.thread_config(thread)
    await graph.ainvoke(given, config)
    applied: Answers = []
    while payload := _interrupt_payload(await graph.aget_state(config)):
        kept = kept_answer(payload["pending"], answers)
        if kept is None:
            break
        await graph.ainvoke(Command(resume=kept), config)
        applied.append({"pending": payload["pending"], "answers": kept})
    run_log.log_event("run_pass", duration_ms=round((time.monotonic() - t0) * 1000))
    return applied


async def run_analyze(
    files: list[dict], internet_allowed: bool, owner: str | None = None
) -> CaseState:
    """启动一次 agent 会话，等到结果（可能带 pending 断点）。owner 为发起的登录账号。"""
    run_id = uuid.uuid4().hex
    entry = start_work(run_id, _first_analysis(run_id, files, internet_allowed, owner), owner)
    await asyncio.shield(entry.task)  # 请求断开时只放弃等待，分析照常跑完
    return await _collect(run_id)


async def _failed_at(run_id: str) -> StateSnapshot:
    """分析失败的案件停在哪；已经不是失败的抛 CaseChanged。不看是否登记为进行中：重新分析自己也登记了。"""
    snapshot = await _stopped_at(run_id)
    if not _broken_off(snapshot):
        raise CaseChanged(run_id)
    return snapshot


async def _continue_analysis(run_id: str, accepted: Callable[[], None]) -> None:
    """
    从中断处接着跑：已完成的步骤不重做，中断的那一步整个重来。会话编号、发起时间、归属不变，不新建案件快照；
    运行日志不再记 run_start（统计以它计分析次数、定分析开始的时间）。
    """
    snapshot = await _failed_at(run_id)  # 登记之后再看一次：受理前的那次看完到登记之间，别处可能已经分析完
    accepted()
    run_log.log_event("reanalyze", step=[task.name for task in snapshot.tasks])
    await run_graph(await checkpoint.graph_thread(run_id), None, [])


async def reanalyze(run_id: str, user: str | None = None) -> None:
    """
    重新分析一个「分析失败」的案件，受理后返回。不存在或不是该账号的抛 KeyError，到期抛 CaseExpired，
    别处已在分析或已不是失败的抛 CaseChanged，接不下去的抛 CannotContinue。
    """
    if not await checkpoint.run_exists(run_id) or not await checkpoint.can_access(run_id, user):
        raise KeyError(run_id)
    if await checkpoint.is_expired(run_id):
        raise CaseExpired(run_id)
    if is_running(run_id):
        raise CaseChanged(run_id)
    if reason := _cannot_continue(await _failed_at(run_id)):
        raise CannotContinue(reason)
    entry = start_work(run_id, partial(_continue_analysis, run_id), user)
    await asyncio.shield(entry.accepted)


async def run_resume(
    run_id: str,
    decisions: dict,
    user: str | None = None,
    version: int | None = None,
    progress_id: str | None = None,
) -> CaseState:
    """
    在断点处提交律师决定并恢复 agent。run_id 未知，或不是该账号发起的会话，抛 KeyError
    （按「不存在」处理，不透露别人的会话是否存在）。

    version 是律师看到的版本；已不是最新、提交的不是当前断点问的字段或别处正在处理，抛 CaseChanged。处理要跑很久，
    「核对版本」与「版本加一」不能放进一个数据库事务，改由 _mark_running 独占这个案件：两处同时作答，后到的
    直接被拒。处理成功才加一，失败时版本不变，本人可以用同一版本重新作答，答案也可以换。

    「本案是哪份合同」断点的答案不合要求抛 InvalidAnswer，在恢复之前就查，案件原样停在断点。

    version 为空是升级前就开着的旧页面：不核对版本；断点已回答过的，不重复提交，直接返回最新结果。
    """
    if not await checkpoint.can_access(run_id, user):
        raise KeyError(run_id)
    _begin_run()
    try:
        while version is None and is_running(run_id):  # 旧页面认不出冲突，等别处处理完再给它最新结果
            await _running[run_id].done.wait()
        progress_id = progress_id or f"resume-{run_id}"  # 从列表打开这个案件的页面据此显示进度
        with _mark_running(run_id, progress_id), llm_progress.track(progress_id, total_stages=3):
            await _answer(run_id, decisions, version)
        return await _collect(run_id)
    finally:
        _end_run()


def _already_answered(snapshot: StateSnapshot, decisions: dict) -> bool:
    """
    提交的是已回答过的断点：流程已跑完，或当前断点问的是别的字段。旧页面不带版本号，只能这样认；带版本号的
    也要核对：上一次回答已处理完、版本却没来得及加一时（写库失败、进程被杀），版本对得上，问题已经换了。
    页面留空的字段也以空值提交，所以一个字段都对不上，就不是在回答当前断点。
    """
    payload = _interrupt_payload(snapshot)
    if payload is None:
        return _finished(snapshot)
    return not decisions.keys() & set(payload["pending"]["field_keys"])


async def _answer(run_id: str, decisions: dict, version: int | None) -> None:
    """
    把答案交给断点，跑到下一个断点或跑完。先把断点那份快照原样复制成最新的一份，再从它恢复：
    - 作答失败过的断点，上次的答案还记在那份快照名下，直接恢复会沿用上次的，律师换的答案不起作用；
    - 也不能从中断处接着跑：断点已经过去，换的答案同样不起作用，还可能被后面的冲突断点当成自己的回答。
    """
    if await checkpoint.is_expired(run_id):
        await purge_expired_cases()  # 过期会话当场清除，再按"会话不存在"处理
        raise CaseExpired(run_id)
    record = await checkpoint.load_run(run_id)
    if record is None:
        raise KeyError(run_id)
    await supplement_swap.settle(run_id)  # 断点答案要记进换好之后的那份案件快照
    snapshot = await _stopped_at(run_id)
    answered = _already_answered(snapshot, decisions)
    if version is None and answered:
        return
    payload = _interrupt_payload(snapshot)
    if payload is None or answered or version not in (None, record.version):
        raise CaseChanged(run_id)
    pending = payload["pending"]
    if pending["kind"] == PENDING_KIND and (error := answer_error(pending, decisions.get(CONTRACT_CHOICE_KEY))):
        raise InvalidAnswer(error)
    run_log.set_run_id(run_id)
    # 只记律师本次决定了哪些字段，不记取值；wait_s = 停在断点到律师作答的秒数（#75）
    run_log.log_event("resume", decided_keys=sorted(decisions), wait_s=_waited_s(snapshot))
    graph = await get_graph()
    await graph.aupdate_state(snapshot.config, None, as_node="__copy__")
    answers = with_answer(prior_answers(record), payload["pending"], decisions)
    applied = await run_graph(record.thread, Command(resume=decisions), answers)
    await checkpoint.bump_version(run_id, answers, decisions)
    # 恢复成功才记入快照：失败重试不留下没被 agent 接受的回答（#159 评审）；
    # 连同这一轮断点当时问的问题与候选项，统计律师选了哪个候选（#74）
    case_snapshot.add_decisions(run_id, decisions, payload.get("pending"))
    for entry in applied:  # 补充材料后，律师答完这一个、后面没变的断点沿用了上次的答案
        case_snapshot.add_decisions(run_id, entry["answers"], entry["pending"])


def prior_answers(record: checkpoint.RunRecord) -> Answers:
    """律师以前在断点处的答案。登记里还没有的（升级前答的）退回看案件快照，形状相同；没开快照的取不到，断点会重新问。"""
    if record.answers is not None:
        return record.answers
    try:
        case = case_snapshot.load(record.run_id) or {}
    except (OSError, ValueError):  # 读不出就当没有：多问一次，不影响作答
        return []
    return [
        {"pending": d["pending"], "answers": d.get("answers") or {}} for d in case.get("decisions") or [] if d.get("pending")
    ]


# ── 幂等：同一请求编号只分析一次 ──────────────────────────────────────────────
#
# 一次分析要 2–3 分钟（OCR + 多次 LLM）。请求中途断开（网络抖动、反向代理超时）时，
# 后端其实还在跑；律师点「重试」若再起一次完整分析，就是双倍耗时和费用，前一次结果也白费。
# 前端每次上传生成一个请求编号（Idempotency-Key），同一编号的请求：
#   1. 正在分析 → 不另起，接上正在跑的这次，也不另占名额；
#   2. 已经分析完 → 直接返回该会话的当前状态；
#   3. 分析失败 → 同一个案件从中断处接着跑（等于重新分析，占名额），不多出一个案件；
#   4. 编号相同但材料不同 → 拒绝（IdempotencyConflict），避免把 A 案的结果当成 B 案返回。
# 编号在受理时就和会话一起登记（analyze_keys 表，落盘，重启后仍有效）；登记写完之前的一小段由 _inflight 接住。


class IdempotencyConflict(Exception):
    """同一请求编号被用于另一组材料。"""


# 请求编号 → (请求摘要, 会话编号)，正在跑的分析：首次的，和凭编号接着跑的。单进程部署，进程内字典即可
_inflight: dict[str, tuple[str, str]] = {}


def request_fingerprint(
    files: list[dict], internet_allowed: bool, owner: str | None = None
) -> str:
    """请求内容的摘要：材料（含全文）、联网开关与发起账号任一不同，摘要就不同。"""
    raw = json.dumps(
        {"files": files, "internet_allowed": internet_allowed, "owner": owner},
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _legacy_fingerprint(files: list[dict], internet_allowed: bool) -> str:
    """按账号隔离之前的摘要格式（不含账号）：升级前已落盘的请求编号用它比对（#93 评审）。"""
    raw = json.dumps(
        {"files": files, "internet_allowed": internet_allowed},
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


async def get_case(run_id: str, user: str | None = None) -> CaseState | None:
    """
    已有会话的当前状态（含律师之后在断点处的决定与审核页的修改）；会话已过期、不存在或不是该账号发起的则 None。
    分析中、失败的案件也返回，只有状态、没有字段。幂等重放、刷新页面与从「我的案件」打开共用。
    """
    return await _collect(run_id) if await checkpoint.accessible(run_id, user) else None


async def case_progress(run_id: str, user: str | None = None) -> dict | None:
    """从「我的案件」打开分析中的案件时轮询：active 表示还在跑，另带当前阶段。打不开的案件返回 None。"""
    if not await checkpoint.accessible(run_id, user):
        return None
    entry = _running.get(run_id)
    return llm_progress.snapshot(entry.progress_id if entry else None) | {"active": entry is not None}


async def delivered_state(run_id: str, user: str | None = None) -> dict | None:
    """
    交给律师审核时的状态：fields（checkpoint 里的 extracted_fields；律师在断点处的决定已并入）、
    validations（确定性校验结论，审核页据此把字段标为冲突）、readiness（起诉状就绪度）。
    generate 时据此统计律师在审核页的改动、记入案件快照。会话过期 / 不存在则 None。
    落在 checkpoint 里，服务重启后仍可对比，随会话一起过期清除。不是该账号的会话也返回 None。
    """
    if await checkpoint.is_expired(run_id) or not await checkpoint.can_access(run_id, user):
        return None
    snapshot = await _stopped_at(run_id)
    values = snapshot.values or {}
    fields = values.get("extracted_fields")
    if not isinstance(fields, dict):
        return None
    # 停在断点时，校验结论与就绪度在 interrupt 的 payload 里（同 _collect，审核页看到的就是它）
    source = _interrupt_payload(snapshot) or values
    validations = source.get("validations")
    return {
        "fields": fields,
        "validations": validations if isinstance(validations, list) else [],
        "readiness": source.get("readiness"),
    }


async def review_materials(run_id: str, user: str | None = None) -> tuple[list[dict], dict | None] | None:
    """
    审核页重算校验（/api/validate，#216）要读的会话材料：(上传材料 files, 材料清点结论 checklist)。
    会话过期 / 不存在 / 不是该账号发起的则 None，调用方只算字段级校验。
    """
    if await checkpoint.is_expired(run_id) or not await checkpoint.can_access(run_id, user):
        return None
    graph = await get_graph()
    snapshot = await graph.aget_state(await _config(run_id))
    values = snapshot.values or {}
    files = values.get("files")
    if not isinstance(files, list):
        return None
    checklist = values.get("checklist")
    return files, checklist if isinstance(checklist, dict) else None


async def delivered_fields(run_id: str, user: str | None = None) -> dict | None:
    """交给律师审核时的字段（见 delivered_state）。"""
    state = await delivered_state(run_id, user)
    return state["fields"] if state else None


async def case_material(run_id: str, ref: str, user: str | None = None) -> str | None:
    """
    材料下载接口（#246）用：本会话材料里与不透明引用 ref 对应的暂存编号。只在本会话的材料里比对，
    客户端传不进暂存编号，借别的会话的引用也对不上。会话过期、不存在、不是该账号发起的，或对不上任何材料，返回 None。
    """
    if await checkpoint.is_expired(run_id) or not await checkpoint.can_access(run_id, user):
        return None
    graph = await get_graph()
    snapshot = await graph.aget_state(await _config(run_id))
    return find_material(run_id, ref, (snapshot.values or {}).get("files") or [])


async def case_word_text(run_id: str, ref: str, user: str | None = None) -> str | None:
    """
    取 Word 文字接口（#247）用：本会话 Word 材料里与引用 ref 对应的那份的解析文字。访问口径同 case_material：
    会话过期、不存在、不是该账号发起的，或对不上本会话的任何 Word，返回 None。
    """
    if await checkpoint.is_expired(run_id) or not await checkpoint.can_access(run_id, user):
        return None
    graph = await get_graph()
    snapshot = await graph.aget_state(await _config(run_id))
    return find_word(run_id, ref, (snapshot.values or {}).get("files") or [])


async def analyze_result(key: str, user: str | None = None) -> CaseState | None:
    """
    按请求编号取分析结果（升级前打开的处理页刷新后接回）：还在跑就等它跑完，已跑完返回会话当前状态；
    没有这次分析（失败、服务重启、已过期）或不是该账号发起的，返回 None。
    不比对材料：编号是前端随机生成的，与 run_id 一样只有发起的标签页知道。
    """
    found = _inflight.get(key) or await checkpoint.find_analyze_key(key)
    if found is None:
        return None
    run_id = found[1]
    entry = _running.get(run_id)
    if entry is not None and entry.task is not None:
        if None not in (user, entry.owner) and entry.owner != user:
            return None
        try:
            await asyncio.shield(entry.task)
            return await _collect(run_id)
        except Exception:  # noqa: BLE001 — 接上的分析失败：与「找不到」同样处理（404，重新上传）
            return None
    case = await get_case(run_id, user)
    return None if case is None or case.status == "failed" else case


async def _known_run(
    key: str, fingerprint: str, files: list[dict], internet_allowed: bool, owner: str | None
) -> str | None:
    """这个编号已经登记过的会话；没有、或会话已到期清除为 None。编号对应别的请求抛 IdempotencyConflict。"""
    saved = await checkpoint.find_analyze_key(key)
    if saved is None:
        return None
    saved_fp, run_id = saved
    # 升级前落盘的编号用旧摘要（不含账号）：材料一致、会话也允许当前账号访问（旧会话没记账号）
    # 时照常接回，否则处理页「重试」会一直 409
    legacy_ok = saved_fp == _legacy_fingerprint(
        files, internet_allowed
    ) and await checkpoint.can_access(run_id, owner)
    if saved_fp != fingerprint and not legacy_ok:
        raise IdempotencyConflict(key)
    if await checkpoint.accessible(run_id, owner):
        return run_id
    await checkpoint.forget_analyze_key(key)  # 会话已清除：按新请求处理
    return None


async def _accept(
    key: str, files: list[dict], internet_allowed: bool, owner: str | None
) -> tuple[str, asyncio.Task[None] | None]:
    """受理一次带请求编号的分析，返回会话编号与正在跑的任务；早已跑完的没有任务。"""
    fingerprint = request_fingerprint(files, internet_allowed, owner)
    run_id = await _known_run(key, fingerprint, files, internet_allowed, owner)
    known = run_id is not None and not is_running(run_id)
    snapshot = await _stopped_at(run_id) if known else None

    # 上面有 await，期间同编号的另一个请求可能已经受理：再查一次。从这里到 start_work 登记完没有 await，不会再被插队
    if key in _inflight:
        inflight_fp, run_id = _inflight[key]
        if inflight_fp != fingerprint:
            raise IdempotencyConflict(key)
    if entry := _running.get(run_id or ""):
        run_log.log_event("analyze_join", run_id=run_id)
        return await _registered(run_id, entry)
    if snapshot is not None and not _broken_off(snapshot):
        run_log.log_event("analyze_replay", run_id=run_id)
        return run_id, None
    # 连第一份 checkpoint 都没写下的，这次请求又带来了材料：在同一个案件上从头跑
    if snapshot is None or snapshot.created_at is None:
        run_id = run_id or uuid.uuid4().hex
        work = _first_analysis(run_id, files, internet_allowed, owner, (key, fingerprint))
    elif reason := _cannot_continue(snapshot):
        raise CannotContinue(reason)
    else:
        work = partial(_continue_analysis, run_id)
    # 进度以请求编号为 id：升级前打开的处理页按它查
    entry = start_work(run_id, work, owner, progress_id=key)
    _inflight[key] = (fingerprint, run_id)
    entry.task.add_done_callback(lambda _: _inflight.pop(key, None))
    return await _registered(run_id, entry)


async def _registered(run_id: str, entry: _Running) -> tuple[str, asyncio.Task[None] | None]:
    """等到登记写完再交出会话编号：早一点，页面会查不到这个案件。登记失败的，等着的请求都收到原因。"""
    if entry.accepted is not None:  # 断点作答没有登记这一步
        try:
            await asyncio.shield(entry.accepted)
        except CaseChanged:  # 看状态到登记之间，别处已经把它分析完
            return run_id, None
    return run_id, entry.task


async def accept_analysis(
    key: str, files: list[dict], internet_allowed: bool, owner: str | None = None
) -> str:
    """受理分析并立即返回会话编号，不等结果：页面之后按会话编号查进度、取结果，离开页面不影响分析。"""
    return (await _accept(key, files, internet_allowed, owner))[0]


async def run_analyze_once(
    key: str, files: list[dict], internet_allowed: bool, owner: str | None = None
) -> CaseState:
    """
    带请求编号的分析，等到结果：重复请求复用正在运行的任务或已完成的会话，不重复消耗 OCR / LLM。
    发起账号算在请求摘要里：别的账号用同一编号按「编号对应别的请求」拒绝，接不上别人的分析。
    """
    run_id, task = await _accept(key, files, internet_allowed, owner)
    if task is not None:
        await asyncio.shield(task)  # 请求断开时只放弃等待，之后同编号的重试还能接上
    return await _collect(run_id)
