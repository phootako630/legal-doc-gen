# 定稿（#452）：
# POST /api/case/{run_id}/final-draft：上传定稿（.docx），重新上传即替换；confirmed 是律师已确认这是本案的文件
# POST /api/case/{run_id}/final-draft/unmodified：标记「未修改，直接使用」
# DELETE /api/case/{run_id}/final-draft：撤回
# GET /api/final-drafts/pending：本人已到期、还没交定稿的案件（#453），到期后仍用上面的接口补传，带 late
# POST /api/case/{run_id}/final-draft/dismiss：从待补传里去掉
#
# 前三个都返回最新的定稿状态。功能没开、不是本人的、不存在、已清除、没生成过起诉状的一律 404，不说是哪一种。
# 文件不能用 400；认不出是本案的 409（reason 为 needs_confirmation），不保存，律师确认后带 confirmed 再传一次。
# 带 late 而已经交过的也是 409（reason 为 already_submitted），已交的不动。
import asyncio
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Literal, TypeVar

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.agent import cases
from app.services import final_draft, run_log
from app.services.docx_check import MAX_BYTES
from app.services.error_category import UnsupportedFileError
from app.services.final_draft import FinalDraft
from app.services.register_store import ExpiredCase

logger = logging.getLogger(__name__)

NOT_FOUND = "这个案件现在不能交定稿：案件不存在或已清除，或还没有生成起诉状"
_NEEDS_CONFIRMATION = (
    "这份文件里没有找到本案的合同编号，也没有找到被告名称，可能传成了别的案件。请核对，确认是本案的定稿再保存"
)
_ALREADY_SUBMITTED = "这个案件已经交过定稿，案件到期后不能再更换"
_SERVER_ERROR = "服务器处理时出错，这次没有成功，请稍后重试；仍不成功请联系管理员"

# 解压、解析、写盘都是同步的活：放本模块自己的线程池，不占事件循环，也不占上传材料、排 Word 的线程
_DRAFT_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="final-draft")


def _require_enabled() -> None:
    if not final_draft.enabled():
        raise HTTPException(status_code=404, detail=NOT_FOUND)


router = APIRouter(dependencies=[Depends(_require_enabled)])
_CASE_PATH = "/case/{run_id}/final-draft"
T = TypeVar("T")


class PendingDraft(BaseModel):
    """只有律所同意给律师看的几项（docs/adr/0003）。"""

    run_id: str
    defendant: str
    project_site: str
    generated_at: float | None


class PendingDraftsResponse(BaseModel):
    cases: list[PendingDraft]
    complete: bool  # False：本人有到期案件暂时读不出来，没有列全


def _pending_draft(c: ExpiredCase) -> PendingDraft:
    return PendingDraft(
        run_id=c.run_id, defendant=c.defendant, project_site=c.project_site, generated_at=c.generated_at
    )


async def _run(
    run_id: str,
    action: Literal["upload", "unmodified", "withdraw", "dismiss"],
    work: Callable[[], T],
    size: int | None = None,
) -> T | JSONResponse:
    """在线程池里做，记一条日志：只有案件编号、哪种操作、文件大小和结果，不记文件名、内容。"""

    def log(result: str) -> None:
        run_log.log_event("final_draft", run_id=run_id, action=action, size=size, result=result)

    try:
        outcome = await asyncio.get_running_loop().run_in_executor(_DRAFT_POOL, work)
    except final_draft.NotSubmittable:
        # 不记：编号是请求里随便写的，不一定是案件编号
        raise HTTPException(status_code=404, detail=NOT_FOUND) from None
    except final_draft.NeedsConfirmation:
        log("needs_confirmation")
        body = {"detail": _NEEDS_CONFIRMATION, "reason": "needs_confirmation"}
        return JSONResponse(body, status_code=409)
    except final_draft.AlreadySubmitted:
        log("already_submitted")
        body = {"detail": _ALREADY_SUBMITTED, "reason": "already_submitted"}
        return JSONResponse(body, status_code=409)
    except UnsupportedFileError as exc:
        log("refused")
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 — 磁盘写满等：异常原文是英文、可能带路径，只记类型
        log("failed")
        logger.warning("处理定稿失败：%s", type(exc).__name__)
        raise HTTPException(status_code=500, detail=_SERVER_ERROR) from None
    log("ok")
    return outcome


@router.post(_CASE_PATH, response_model=FinalDraft)
async def submit(
    run_id: str,
    file: UploadFile = File(...),
    confirmed: bool = Form(default=False),
    late: bool = Form(default=False),
) -> FinalDraft | JSONResponse:
    content = await file.read(MAX_BYTES + 1)  # 多读一个字节就知道超没超，不必整份读进内存
    name = file.filename or "未知文件"
    work = partial(final_draft.submit, run_id, run_log.current_user(), name, content, confirmed, late)
    return await _run(run_id, "upload", work, size=file.size)


@router.post(f"{_CASE_PATH}/unmodified", response_model=FinalDraft)
async def mark_unmodified(run_id: str, late: bool = Form(default=False)) -> FinalDraft | JSONResponse:
    user = run_log.current_user()
    return await _run(run_id, "unmodified", partial(final_draft.mark_unmodified, run_id, user, late))


@router.delete(_CASE_PATH, response_model=FinalDraft)
async def withdraw(run_id: str) -> FinalDraft | JSONResponse:
    return await _run(run_id, "withdraw", partial(final_draft.withdraw, run_id, run_log.current_user()))


@router.post(f"{_CASE_PATH}/dismiss", status_code=204)
async def dismiss(run_id: str) -> Response:
    await _run(run_id, "dismiss", partial(final_draft.dismiss, run_id, run_log.current_user()))
    return Response(status_code=204)


@router.get("/final-drafts/pending", response_model=PendingDraftsResponse)
async def pending() -> PendingDraftsResponse:
    expired, complete = await cases.pending_final_drafts(run_log.current_user())
    return PendingDraftsResponse(cases=[_pending_draft(c) for c in expired], complete=complete)
