# POST /api/analyze/start：受理分析后立即返回会话编号，分析在后台跑（#373）；进度、结果按会话编号取，见 routers/cases.py
# POST /api/analyze：同样的分析，等到结束才返回 CaseState（可能带断点），给升级前打开的旧页面和脚本用
# GET  /api/analyze/progress?progress_id=<请求编号>：该次分析三阶段的实时进度，供升级前打开的旧页面轮询
#
# 幂等：请求头 Idempotency-Key（前端每次上传生成一个）相同的重复请求只分析一次，
# 详见 agent/runner.py 的幂等一节。/analyze 可以不带，每次都是新分析。
import re
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field

from app.agent.runner import (
    MAX_ANALYSES_PER_USER,
    CannotContinue,
    Draining,
    IdempotencyConflict,
    TooManyAnalyses,
    accept_analysis,
    analyze_result,
    run_analyze,
    run_analyze_once,
)
from app.agent.state import CaseState
from app.services import llm_progress, run_log
from app.services.doc_types import DocType
from app.services.error_category import lawyer_reason
from app.services.pdf_split import MergedOrigin

router = APIRouter()


class PageText(BaseModel):
    page: int
    text: str


class FileInput(BaseModel):
    filename: str
    text: str
    is_scanned: bool = False
    identified_type: DocType = "未知"
    # 系统原先识别的类型：与 identified_type 不同说明律师在上传页改过，记入运行日志改进识别规则
    detected_type: DocType | None = None
    # 总页数：按需 OCR 逐页遍历的上限。缺了它扫描合同会被当成 0 页、一页都不 OCR
    page_count: int = 0
    # 逐页文本，供抽取后定位真实页码；旧客户端可不带
    pages: list[PageText] = []
    # 扫描文字层页（#202）：扫描仪识别的文字，按需 OCR 读不到时才退回去用；旧客户端可不带
    scan_layer_pages: list[PageText] = []
    # 扫描件暂存字节引用，供 agent 按需逐页 OCR
    file_id: str | None = None
    # 线上案件快照（#157）：上传时存下的原件（内容 sha256）；补充材料时也据此认内容相同的。不进提示词
    source_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    # 从合并文件拆出的材料：合并文件名与每页的原页码，审核页据此显示「合并文件第 N 页」
    origin: MergedOrigin | None = None
    # 标题写明是移交清单（#621）：类型仍是「未知」时，不当成「类型不明的材料」提醒；旧客户端可不带
    is_handover_list: bool = False

    def as_state(self) -> dict[str, Any]:
        """进会话状态的字典。没拆过的材料不带 origin，不是移交清单的不带 is_handover_list：请求摘要（幂等比对）与升级前一致。"""
        return self.model_dump(exclude={k for k in ("origin", "is_handover_list") if not getattr(self, k)})


class AnalyzeRequest(BaseModel):
    files: list[FileInput]
    internet_allowed: bool = True


class LlmProgress(BaseModel):
    active: bool
    stage: str  # '材料清点' | '字段抽取' | '校验高亮' | ''
    stage_index: int
    total_stages: int
    stage_elapsed_s: int


# 部署排空期间（重启前最多几分钟）拒绝新任务时给律师的提示
DRAINING_DETAIL = "系统正在更新，请一两分钟后再试"

# 请求编号只允许字母、数字、- 和 _（UUID 即可），长度 8–128，避免把任意内容写进库里
_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")


def log_type_overrides(files: list[FileInput]) -> None:
    """律师在上传页改过的文件类型：只记「从什么类型改成什么类型」，不记文件名（可能含当事人名称）。"""
    changes = [
        {"from": f.detected_type, "to": f.identified_type}
        for f in files
        if f.detected_type is not None and f.detected_type != f.identified_type
    ]
    if changes:
        run_log.log_event("file_type_override", changes=changes)


# 没能开始分析的几种原因：路由统一按 not_started 回复
REFUSALS = (Draining, TooManyAnalyses, IdempotencyConflict, CannotContinue)


def not_started(exc: Exception) -> HTTPException:
    """分析没有开始时的响应。达到上限用 429、接不下去用 422：409 已表示案件在别处改过，前端会去载入最新内容。"""
    if isinstance(exc, Draining):
        return HTTPException(status_code=503, detail=DRAINING_DETAIL)
    if isinstance(exc, TooManyAnalyses):
        detail = f"已有 {MAX_ANALYSES_PER_USER} 个案件在分析，请等其中一个完成"
        return HTTPException(status_code=429, detail=detail)
    if isinstance(exc, IdempotencyConflict):
        return HTTPException(status_code=409, detail="这个请求编号已用于另一组材料，请重新上传后再分析")
    return HTTPException(status_code=422, detail=str(exc))


def failure_detail(what: str, exc: Exception) -> str:
    """处理到一半出错时给律师的说明，不带异常原文。"""
    return f"{what}：{lawyer_reason(exc) or '处理途中出错'}，请稍后重试"


def _checked_key(key: str) -> str:
    if not _KEY_RE.fullmatch(key):
        raise HTTPException(status_code=400, detail="请求编号格式不正确")
    return key


class AnalyzeStarted(BaseModel):
    run_id: str


@router.post("/analyze/start", response_model=AnalyzeStarted)
async def start_analyze(
    req: AnalyzeRequest, idempotency_key: str = Header()
) -> AnalyzeStarted:
    """必须带请求编号：受理后响应丢了，页面用同一编号重试才能接回同一个案件。"""
    key = _checked_key(idempotency_key)
    files = [f.as_state() for f in req.files]
    try:
        run_id = await accept_analysis(key, files, req.internet_allowed, run_log.current_user())
    except REFUSALS as e:
        raise not_started(e) from e
    log_type_overrides(req.files)
    return AnalyzeStarted(run_id=run_id)


@router.post("/analyze", response_model=CaseState)
async def analyze(
    req: AnalyzeRequest,
    idempotency_key: str | None = Header(default=None),
) -> CaseState:
    """等到分析结束；命中 interrupt 时返回带 pending 的 CaseState 供律师决策。"""
    files = [f.as_state() for f in req.files]
    log_type_overrides(req.files)
    user = run_log.current_user()
    try:
        if idempotency_key is None:
            return await run_analyze(files, req.internet_allowed, user)
        key = _checked_key(idempotency_key)
        return await run_analyze_once(key, files, req.internet_allowed, user)
    except REFUSALS as e:
        raise not_started(e) from e
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=failure_detail("分析失败", e)) from e


@router.get("/analyze/result", response_model=CaseState)
async def get_analyze_result(key: str = Query(...)) -> CaseState:
    """
    处理页刷新后接回同一次分析：还在跑就等结果，已跑完直接返回；找不到（失败 / 服务重启 / 过期）404。
    """
    try:
        case = await analyze_result(_checked_key(key), run_log.current_user())
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=failure_detail("分析失败", e)) from e
    if case is None:
        raise HTTPException(
            status_code=404,
            detail="上次的分析没有完成（可能失败或服务已重启），请重新上传材料",
        )
    return case


@router.get("/analyze/progress", response_model=LlmProgress)
async def get_analyze_progress(
    # 即分析请求的 Idempotency-Key：多人同时分析时各看各的进度
    progress_id: str | None = Query(default=None, max_length=128),
) -> LlmProgress:
    """返回指定分析任务的处理阶段；未知或已结束的任务返回非活跃状态。"""
    return LlmProgress(**llm_progress.snapshot(progress_id))
