# 补充材料（#598，docs/adr/0004-supplement-reruns-whole-case.md）：律师在分析过的案件里增加、去掉材料或改材料类型后，把改动后的
# 全部材料从头单独重跑一遍，结果等于一次传齐。成功（跑完，或跑到要律师重新回答的断点）才换掉原来的结果，失败时原案件不变。
#
# 从头跑用的是最初上传的样子：第一次分析会把识别出的文字、「哪份是本案合同」等结论写回材料，不能带进来。已识别的页另外带上，
# 识别到那一页才取用（services/ocr_reuse）。
# 分析在后台跑，与首次分析共用登记、名额和进度（runner.start_work）；换好之后的收尾见 supplement_swap.py。
# 没成功的那一次留在 supplements 表里：再试时列出那次的材料，不用重新上传，已识别的页也接着用。
#
# 改选本案合同（#640，rechoose）走同一套：材料不动，换掉「本案是哪份合同」的答案，把当前的全部材料从头重跑。先选好再重跑：
# 停在断点上再问的话，那时原来的结果已经换掉，律师反悔就退不回去了。
from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from typing import Any

from langgraph.types import StateSnapshot
from pydantic import BaseModel

from app.agent import checkpoint, runner, supplement_swap
from app.agent.graph import get_graph
from app.services import case_snapshot, file_store, ocr_reuse, run_log
from app.services.breakpoint_answers import with_answer
from app.services.contract_choice import (
    CONTRACT_CHOICE_KEY,
    answer_error,
    chosen_contracts,
    last_answer,
    listed_contracts,
    normalized,
    rechosen_pending,
)
from app.services.doc_types import DocType
from app.services.error_category import error_types
from app.services.file_names import unique_filenames
from app.services.pdf_split import MergedOrigin


class CaseMaterial(BaseModel):
    """案件里已有的一份材料，补充页据此列出。"""

    id: str  # 不透明编号，提交时按它说明保留哪几份
    filename: str
    identified_type: DocType
    detected_type: DocType | None
    is_handover_list: bool  # 标题写明是移交清单，补充页据此不叫律师选类型；旧案件的状态里没有这一项，按 False
    is_scanned: bool
    page_count: int
    origin: MergedOrigin | None  # 从合并文件拆出的，合并文件名与每页的原页码
    in_case: bool  # 案件当前结果用的材料；False 是上次补充没有成功的那次加的
    included: bool  # 默认是否保留：上次补充没有成功、那次去掉了的为 False


class CaseMaterials(BaseModel):
    version: int
    expires_at: float
    materials: list[CaseMaterial]


@dataclass(frozen=True)
class _Known:
    """已有的一份材料：最初上传时的样子（上次没成功的那次改过类型的，用改后的），带 source_id。"""

    file: dict
    in_case: bool
    included: bool


def _material_id(run_id: str, f: dict) -> str:
    """
    一份材料的编号：同一份的编号不随案件怎么改而变，看不出暂存编号。Word 没有暂存编号，靠文件名分：同一案件里文件名不重复，
    去掉一份、又加进同名的另一份时靠文字分。
    """
    raw = "\0".join([run_id, f.get("filename") or "", f.get("file_id") or "", f.get("text") or ""])
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


async def _first_state(thread: str) -> StateSnapshot:
    """这次分析的第一份状态：材料还是最初上传的样子（第 0 步是图的输入写下之后、第一个节点之前）。"""
    graph = await get_graph()
    async for snapshot in graph.aget_state_history(checkpoint.thread_config(thread), filter={"step": 0}):
        return snapshot
    raise runner.CannotContinue("这个案件最初上传的材料没有保存下来，不能补充材料，请新建案件")


async def _uploaded(record: checkpoint.RunRecord) -> tuple[list[dict], bool]:
    """案件当前结果所用的材料（最初上传的样子，带 source_id）与联网开关。"""
    values = (await _first_state(record.thread)).values
    source_ids = values.get("source_ids")
    if source_ids is None:
        source_ids = _source_ids_before_upgrade(record, values["files"])
    files = [{**f, "source_id": source_id} for f, source_id in zip(values["files"], source_ids)]
    return files, bool(values.get("internet_allowed", True))


def _source_ids_before_upgrade(record: checkpoint.RunRecord, files: list[dict]) -> list[str | None]:
    """
    升级前开始的分析，source_id 只记在案件快照里，按文件名对。补充过的当作没有：快照可能没换成（写失败、开关关过），还是补充前
    那次的，同名的已是另一份，当成内容相同会丢材料。
    """
    snapshot = {}
    if record.thread == record.run_id:  # 没补充过
        try:
            snapshot = case_snapshot.load(record.run_id) or {}
        except (OSError, ValueError):  # 读不出就当没有：认不出相同的、新快照找不到原件，不影响分析
            pass
    sources = {f["filename"]: f.get("source_id") for f in snapshot.get("files") or []}
    return [sources.get(f.get("filename")) for f in files]


def _known(run_id: str, uploaded: list[dict], attempt: checkpoint.Supplement | None) -> dict[str, _Known]:
    """
    可以保留的材料，编号 → 材料，原有的在前（原来的顺序）、上次没成功的那次加的在后。有上次没成功的，类型与是否保留按那次的。
    """
    tried = {_material_id(run_id, f): f for f in attempt.files} if attempt else None
    known = {}
    for f in uploaded:
        ref = _material_id(run_id, f)
        included = tried is None or ref in tried
        if tried and ref in tried:
            # 登记里只取改过的类型：旧版代码登记的 source_id 是按文件名从快照取的，可能是同名的另一份的
            f = {**f, "identified_type": tried[ref]["identified_type"]}
        known[ref] = _Known(f, in_case=True, included=included)
    for ref, f in (tried or {}).items():
        known.setdefault(ref, _Known(f, in_case=False, included=True))
    return known


async def _open(
    run_id: str, user: str | None, what: str = "补充材料"
) -> tuple[checkpoint.RunRecord, StateSnapshot]:
    """
    能不能补充（或改选，what 写进原因里），能的返回登记与案件停在哪。不存在或不是该账号的抛 KeyError，到期抛 CaseExpired，正在分析
    抛 CaseChanged，第一次分析就没成功的抛 CannotContinue。
    """
    record = await checkpoint.load_run(run_id)
    if record is None or not await checkpoint.can_access(run_id, user):
        raise KeyError(run_id)
    if await checkpoint.is_expired(run_id):
        raise runner.CaseExpired(run_id)
    if runner.is_running(run_id):
        raise runner.CaseChanged(run_id)
    snapshot, status = await runner.read_case(record)
    if status == "analyzing":
        raise runner.CaseChanged(run_id)
    if status == "failed":
        raise runner.CannotContinue(f"这个案件还没有分析成功，不能{what}")
    return record, snapshot


async def _last_attempt(record: checkpoint.RunRecord) -> checkpoint.Supplement | None:
    """上次没有成功的那次补充（或改选）。"""
    return await checkpoint.load_supplement(record.run_id) if record.supplement_unfinished else None


async def case_materials(run_id: str, user: str | None) -> CaseMaterials:
    """补充页列出的已有材料。不能补充的，抛的异常同 _open。"""
    record, _ = await _open(run_id, user)
    uploaded, _ = await _uploaded(record)
    known = _known(run_id, uploaded, await _last_attempt(record))
    return CaseMaterials(
        version=record.version,
        expires_at=record.expires_at,
        materials=[
            CaseMaterial(
                id=ref,
                filename=m.file.get("filename") or "",
                identified_type=m.file.get("identified_type") or "未知",
                detected_type=m.file.get("detected_type"),
                is_handover_list=bool(m.file.get("is_handover_list")),
                is_scanned=bool(m.file.get("is_scanned")),
                page_count=m.file.get("page_count") or 0,
                origin=m.file.get("origin"),
                in_case=m.in_case,
                included=m.included,
            )
            for ref, m in known.items()
        ],
    )


def _check_staged(new: list[dict]) -> None:
    """
    新增的暂存文件已经没有的不收：没收到答复的那次其实分析成功了，或加的材料在别处又去掉了，文件已经删掉，页面上选好的却还在。
    照收的话，审核时打不开原件。拆分出来的在页面上不能单独移除，叫律师移除整个文件。
    """
    for f in new:
        if f.get("file_id") and file_store.path(f["file_id"]) is None:
            advice = "请移除后重新上传"
            if origin := f.get("origin"):
                advice = f"请移除整个文件《{origin['filename']}》，重新上传并拆分后"
            raise runner.CannotContinue(f"新增的《{f['filename']}》已不在系统里，{advice}，再点「重新分析」")


def _check_scans(files: list[dict], where: str = "") -> None:
    """扫描件原件取不到就不开跑：识别那几步会当成没有文字接着往下走，用更差的结果换掉好的。where 写明在哪里去掉、重新上传。"""
    for f in files:
        if f.get("is_scanned") and f.get("file_id") and file_store.path(f["file_id"]) is None:
            raise runner.CannotContinue(f"《{f.get('filename')}》的扫描件已到期清除，请{where}去掉这一份、重新上传后再分析")


def _same_content(a: dict, b: dict) -> bool:
    """两份材料的原件一字不差：比 source_id（原件内容的 sha256）；没存下原件的比暂存编号，都没有的认不出，算不同。不看文件名。"""
    if a.get("source_id") and b.get("source_id"):
        return a["source_id"] == b["source_id"]
    return bool(a.get("file_id")) and a["file_id"] == b.get("file_id")


def _not_in_kept(added: list[dict], kept: list[dict]) -> list[dict]:
    """
    新增的里去掉和保留的内容完全相同的，用案件里那份：上次提交没收到答复、又原样提交的，不存两份。
    选的类型和内容相同的哪一份都不一样时，系统不替律师定，抛 CannotContinue。
    """
    new = []
    for f in added:
        same = [k for k in kept if _same_content(k, f)]
        if not same:
            new.append(f)
        elif f["identified_type"] not in {k["identified_type"] for k in same}:
            raise runner.CannotContinue(
                f"新增的《{f['filename']}》和案件里的《{same[0]['filename']}》内容完全相同，选的材料类型却不同，"
                "请去掉其中一份，或改成同一个类型，再点「重新分析」"
            )
    return new


async def _read_pages(thread: str, uploaded: list[dict]) -> ocr_reuse.DonePages:
    """这个 thread 的分析已识别的页，包括它开始时带来的。"""
    graph = await get_graph()
    values = (await graph.aget_state(checkpoint.thread_config(thread))).values
    return ocr_reuse.collect_done(values.get("files") or [], uploaded, values.get("ocr_done"))


async def start(
    run_id: str,
    user: str | None,
    version: int,
    kept: dict[str, DocType],
    added: list[dict],
    seen: list[str] | None,
) -> None:
    """
    受理一次补充并放到后台，受理后返回。kept 是保留的材料（编号 → 类型），added 是新上传的，seen 是律师看到的全部已有材料的编号，
    None 是请求里没有（升级前打开的页面），不核对。不能补充的抛的异常同 _open；版本不是最新、编号对不上、已有的材料和律师看到的
    不同抛 CaseChanged；原有材料一份都没留、扫描件或新增的原件取不到、内容相同的两份类型不同抛 CannotContinue；另有名额已满、
    服务准备重启（runner.start_work）。材料没有任何改动也受理：律师可能只是想让没读到的页再识别一次。
    """
    record, _ = await _open(run_id, user)
    if version != record.version:
        raise runner.CaseChanged(run_id)
    await supplement_swap.settle(run_id)  # 上次换好没收尾的先补上：登记这次的会换掉那次的登记
    uploaded, internet_allowed = await _uploaded(record)
    last = await checkpoint.load_supplement(run_id)
    attempt = last if record.supplement_unfinished else None
    known = _known(run_id, uploaded, attempt)
    # 没列在 kept 里的会被删掉：律师没看到过的不能当作他去掉的。看完到登记之间又变了的，由 _rerun 拦住
    if kept.keys() - known.keys() or (seen is not None and set(seen) != known.keys()):
        raise runner.CaseChanged(run_id)
    if not any(known[ref].in_case for ref in kept):
        raise runner.CannotContinue("原有的材料至少要保留一份；材料要全部换掉的，请新建案件")
    files = [{**m.file, "identified_type": kept[ref]} for ref, m in known.items() if ref in kept]
    new = _not_in_kept(added, files)
    _check_staged(new)
    files += new
    # 保留的在前，名字不变；新加的与它们同名才编号
    names = unique_filenames([f.get("filename") or "" for f in files])
    files = [{**f, "filename": name} for f, name in zip(files, names)]
    _check_scans(files)
    maybe_unused = [f.get("file_id") for f in (*(m.file for m in known.values()), *added)]
    rerun = _attempt(record, files, maybe_unused, last)
    originals = {_material_id(run_id, f): f.get("identified_type") for f in uploaded}
    stays = originals.keys() & kept.keys()
    counts = {  # 上次没成功的那次加的，仍算这次新增
        "kept": len(stays),
        "added": len(files) - len(stays),
        "removed": len(originals) - len(stays),
        "retyped": sum(kept[ref] != originals[ref] for ref in stays),
    }
    await _accept(partial(_rerun, record, rerun, attempt, uploaded, internet_allowed, counts), run_id, user)


async def rechoose(run_id: str, user: str | None, version: int, answer: object) -> None:
    """
    改选本案合同（#640）：受理后放到后台，受理后返回。用的是案件当前结果的材料。不能改选的抛的异常同 start；选择不合要求抛
    InvalidAnswer；没问过这一题、和原来的选择相同、上次补充的材料没有成功的抛 CannotContinue。

    上次补充的材料没有成功时不受理：只按案件现在的材料跑，登记一换，那次上传的就丢了；带上那次的材料跑，律师又是对着现在的几份
    合同选的。那次没有改动（材料相同的重试、没成功的改选）的没有东西可丢，照常受理。
    """
    record, snapshot = await _open(run_id, user, "改选本案合同")
    if version != record.version:
        raise runner.CaseChanged(run_id)
    current = runner.current_choice(snapshot.values, record)
    if current is None:
        raise runner.CannotContinue("系统按现在的材料没有问过本案是哪份合同，不能改选")
    await supplement_swap.settle(run_id)
    files, internet_allowed = await _uploaded(record)
    contracts = listed_contracts(files, [f["source_id"] for f in files])
    if error := answer_error({"contracts": contracts}, answer):
        raise runner.InvalidAnswer(error)
    choice = normalized(answer, contracts)
    if choice == normalized(current, contracts):
        raise runner.CannotContinue("和原来的选择相同，没有重新分析")
    last = await checkpoint.load_supplement(run_id)
    attempt = last if record.supplement_unfinished else None
    if attempt and _as_submitted(run_id, attempt.files) != _as_submitted(run_id, files):
        raise runner.CannotContinue(
            "上次补充的材料还没有分析成功，现在改选会丢掉那次的改动。请先到「补充材料」里重新分析（不要的改动可以改回来），成功后再改选"
        )
    _check_scans(files, "在「补充材料」里")
    rerun = _attempt(record, files, [], last, choice)
    counts = {"kept": len(files), "added": 0, "removed": 0, "retyped": 0}
    await _accept(partial(_rerun, record, rerun, attempt, files, internet_allowed, counts), run_id, user)


def _as_submitted(run_id: str, files: list[dict]) -> set[tuple[str, str | None]]:
    """这组材料是哪几份、各是什么类型。"""
    return {(_material_id(run_id, f), f.get("identified_type")) for f in files}


def _attempt(
    record: checkpoint.RunRecord,
    files: list[dict],
    maybe_unused: list[str | None],
    last: checkpoint.Supplement | None,
    choice: dict[str, Any] | None = None,
) -> checkpoint.Supplement:
    """要登记的这一次。maybe_unused 里这次没用的暂存文件，连同上一次登记里等着删的，成功后删掉。"""
    in_use = {f.get("file_id") for f in files}
    unused = dict.fromkeys([*maybe_unused, *(last.unused if last else [])])
    return checkpoint.Supplement(
        run_id=record.run_id,
        thread=uuid.uuid4().hex,
        replaces=record.thread,
        files=files,
        unused=[file_id for file_id in unused if file_id and file_id not in in_use],
        choice=choice,
    )


async def _accept(work: runner.Work, run_id: str, user: str | None) -> None:
    """放到后台，等到受理。"""
    entry = runner.start_work(run_id, work, user, supplementing=True)
    await asyncio.shield(entry.accepted)


async def _rerun(
    record_before: checkpoint.RunRecord,
    rerun: checkpoint.Supplement,
    attempt: checkpoint.Supplement | None,
    uploaded: list[dict],
    internet_allowed: bool,
    counts: dict[str, int],
    accepted: Callable[[], None],
) -> None:
    """从头跑一遍，成功就换进去。record_before 是受理前看到的登记，attempt 是上次没成功的那次，counts 只进日志。"""
    run_id = rerun.run_id
    # 登记之后再看一次：受理前看完到登记之间，别处可能改过、已经又补充过
    record = await checkpoint.load_run(run_id)
    before = (record_before.version, record_before.unfinished_thread)
    if record is None or (record.version, record.unfinished_thread) != before:
        raise runner.CaseChanged(run_id)
    done = await _read_pages(record.thread, uploaded)
    if attempt:
        done = ocr_reuse.merge_done(done, await _read_pages(attempt.thread, attempt.files))
    kept_ids = {f.get("file_id") for f in rerun.files}
    done = {file_id: pages for file_id, pages in done.items() if file_id in kept_ids}

    staged = [f["file_id"] for f in rerun.files if f.get("file_id")] + rerun.unused
    try:
        shared = await supplement_swap.used_elsewhere(record, staged)
    except Exception as exc:  # noqa: BLE001 — 别的案件读不出来：当作都在用，不改期限
        run_log.log_event("supplement_shared_error", error=type(exc).__name__)
        shared = set(staged)

    await checkpoint.register_supplement(rerun)
    # 补充的文件随案件一起到期，不从各自上传时起另算 7 天；没用上、换好后才删的也一样
    for file_id in staged:
        if file_id not in shared:
            file_store.set_time(file_id, record.created_at)
    accepted()
    if attempt:
        await checkpoint.delete_thread(attempt.thread)
    run_log.log_event("supplement", files=len(rerun.files), **counts, **({"rechosen": True} if rerun.choice else {}))

    given = runner.graph_input(rerun.files, internet_allowed)
    if done:
        given["ocr_done"] = done
    answers = runner.prior_answers(record)
    if rerun.choice:
        contracts = listed_contracts(rerun.files, [f["source_id"] for f in rerun.files])
        answers = with_answer(answers, rechosen_pending(contracts), {CONTRACT_CHOICE_KEY: rerun.choice})
    if chosen := chosen_contracts(answers):
        given["chosen_contracts"] = chosen
    with ocr_reuse.tally_pages() as tally:
        try:
            applied = await runner.run_graph(rerun.thread, given, answers)
            if rerun.choice and last_answer(applied) != rerun.choice:
                raise RuntimeError("改选的本案合同没有用上")  # 换进去的话，律师会以为结果是按新选择来的
            swapped = await _swap(rerun, answers, applied)
        except BaseException as exc:
            _log_done("failed", tally, **error_types(exc))
            raise
        _log_done("ok" if swapped else "expired", tally)


def _log_done(result: str, tally: ocr_reuse.PageTally, **more: str | None) -> None:
    run_log.log_event("supplement_done", result=result, ocr_sent=tally.sent, ocr_reused=tally.reused, **more)


async def _swap(
    rerun: checkpoint.Supplement,
    answers: runner.Answers,
    applied: runner.Answers,
) -> bool:
    """换成当前结果并收尾。重跑期间案件到期了的不换，丢弃新结果，返回 False。"""
    old_fields, finished = await runner.system_result(rerun.run_id)
    if not await checkpoint.swap_in_supplement(rerun, old_fields, finished, answers, applied):
        await checkpoint.drop_supplement(rerun.run_id, rerun.thread)
        await checkpoint.delete_thread(rerun.thread)
        return False
    try:
        await supplement_swap.settle(rerun.run_id)
    except Exception as exc:  # noqa: BLE001 — 结果已经换好，收尾没做完不算没成功，由每小时的清理补上
        run_log.log_event("supplement_settle_error", error=type(exc).__name__)
    return True
