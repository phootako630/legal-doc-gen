# POST /api/generate：接收律师确认后的字段 JSON，确定性渲染起诉状全文
#
# v2 第 4 步：不再调用 LLM 自由生成，改为 complaint_renderer 模板填槽（非 LLM）。
# 标注（缺失/冲突/OCR）由代码按字段状态贴，稳定可控。
# 填空值包在 ⟦…⟧ 里返回，前端预览与 Word 文件据此标黄（律师确认单第 19 题）。
#
# 全文、分好段的全文和 Word 文件（docx）在同一次请求里生成、一起返回（#379）：律师点「下载」时直接保存已拿到的文件，
# 断网也能下载。docx 生成不出来就算整个生成失败。
#
# 带会话编号时附上所见版本：别处改过的拒绝，不用旧内容生成；生成成功记进会话登记，「我的案件」据此显示状态。
import asyncio
import base64
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.agent import cases
from app.agent.runner import CaseChanged, delivered_state
from app.routers.cases import rejected
from app.services import case_snapshot, final_draft, run_log
from app.services.complaint_docx import build_complaint_docx
from app.services.complaint_layout import Paragraph, split_paragraphs
from app.services.complaint_renderer import missing_fields, render_complaint

logger = logging.getLogger(__name__)
router = APIRouter()

# 排 Word 是同步的活，放本模块自己的线程池，不占事件循环
_DOCX_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="complaint-docx")


class GenerateRequest(BaseModel):
    validated_json: dict  # type: ignore[type-arg]
    # 可选：关联 agent 会话，用于统计律师相对 agent 的改动（缺省则不统计）
    run_id: str | None = None
    # 律师看到的版本；升级前就开着的旧页面不带，不核对、照常生成
    version: int | None = None


class MissingField(BaseModel):
    key: str
    # 后端写的出处，说明为什么留空；没有写时为空串
    src: str


class GenerateResponse(BaseModel):
    complaint_text: str
    # complaint_text 按段拆开、带段落类型，与 docx 用的是同一份
    paragraphs: list[Paragraph]
    # docx 文件内容，标准 base64（一份约 50 KB）
    docx_base64: str
    # 正文里写着【待补充】的字段（#422）：只在预览页的提醒面板列出，不写进正文、分段和 docx
    missing_fields: list[MissingField]


@router.post("/generate", response_model=GenerateResponse)
async def generate(req: GenerateRequest) -> GenerateResponse | JSONResponse:
    """将律师确认的字段模板填槽为起诉状全文（确定性渲染，非 LLM），并排成 Word 文件。"""
    try:
        complaint_text = render_complaint(req.validated_json, mark_fills=True)
    except FileNotFoundError as e:
        # 模板文件缺失属部署问题，给出明确中文错误
        raise HTTPException(status_code=500, detail=f"起诉状模板缺失：{e}") from e
    if not complaint_text.strip():
        raise HTTPException(status_code=500, detail="起诉状生成失败：渲染结果为空")
    paragraphs, docx_base64 = await asyncio.get_running_loop().run_in_executor(
        _DOCX_POOL, _build_docx, complaint_text
    )

    if req.run_id:
        # 先渲染、排好 Word，再核对版本并记下已生成、最后才统计：被拒绝或没生成出来的，不留下任何记录
        try:
            await cases.mark_generated(req.run_id, run_log.current_user(), req.version)
        except (KeyError, CaseChanged) as e:
            return await rejected(req.run_id, e)
        await _record_final(req.run_id, req.validated_json, complaint_text)
    return GenerateResponse(
        complaint_text=complaint_text,
        paragraphs=paragraphs,
        docx_base64=docx_base64,
        missing_fields=[
            MissingField(key=key, src=src) for key, src in missing_fields(req.validated_json).items()
        ],
    )


def _build_docx(complaint_text: str) -> tuple[list[Paragraph], str]:
    """全文分段并排成 docx（同步，在 _DOCX_POOL 里跑）。出错时整个生成按失败处理；日志只记错误类型，错误原文可能带文书内容。"""
    try:
        paragraphs = split_paragraphs(complaint_text)
        data = build_complaint_docx(paragraphs, datetime.now(timezone.utc))
    except Exception as e:  # noqa: BLE001 — 哪种错都一样处理
        logger.error("起诉状 Word 文件生成失败（%s）", type(e).__name__)
        raise HTTPException(
            status_code=500,
            detail="Word 文件生成失败，这次没有生成起诉状，请稍后重试；仍不成功请联系管理员",
        ) from None
    return paragraphs, base64.b64encode(data).decode("ascii")


async def _record_final(run_id: str, final: dict, complaint_text: str) -> None:
    """统计律师相对 agent 的改动，并把最终字段记进线上案件快照。"""
    try:
        state = await delivered_state(run_id, run_log.current_user())
    except Exception:  # noqa: BLE001 — 统计改动是尽力而为，不能挡住生成起诉状
        state = None
    delivered = state["fields"] if state else None
    run_log.log_lawyer_edits(run_id, delivered, final)
    # 线上案件快照（#157）：律师最终确认的字段就是这个案件的标准答案；
    # 交付时的校验结论与就绪度一并记下，统计时按审核页口径还原字段状态（#74）；全文留给定稿对比，功能没开不存（#452）
    case_snapshot.finish(run_id, delivered, final, run_log.current_user(),
                         review={k: state[k] for k in ("validations", "readiness")} if state else None,
                         system_text=complaint_text if final_draft.enabled() else None)
