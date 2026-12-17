# POST /api/general-feedback：律师在任何一步点页头「意见反馈」提交的意见反馈（#324）
#
# 与审核页的字段反馈（routers/feedback.py）不同：不针对某个字段，可以没有会话（还没开始分析时也能提）。
# 保密分层同字段反馈：
#   - 说明原文可能含案件内容 → 存进案件库（随会话 / 按 CASE_RETENTION_DAYS 清除），每日反馈汇总邮件发给维护者；
#   - 运行日志只记分类、步骤、有无会话、说明长度，绝不记说明原文。
# 请求体字段固定、多余字段直接拒绝（extra=forbid）；账号名取自登录会话，不信任请求体；按账号限流。
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app import config
from app.agent import checkpoint
from app.routers.auth import client_ip
from app.routers.client_errors import ClientStep
from app.services import run_log
from app.services.rate_limit import SlidingWindowLimiter

router = APIRouter()

# 界面显示为 出错了 / 不好用 / 建议（固定枚举，可安全写入运行日志）
GeneralFeedbackCategory = Literal["bug", "hard_to_use", "suggestion"]
# 与字段反馈的说明上限相同
COMMENT_MAX_LENGTH = 1000

limiter = SlidingWindowLimiter(limit=config.GENERAL_FEEDBACK_RATE_PER_HOUR, window_s=3600)


class GeneralFeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: GeneralFeedbackCategory
    step: ClientStep
    # 会话编号固定是 uuid4().hex（32 位小写十六进制），与前端报错上报同一口径
    run_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    comment: str

    @field_validator("comment")
    @classmethod
    def _strip_comment(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("请填写说明")
        if len(value) > COMMENT_MAX_LENGTH:
            raise ValueError(f"说明不能超过 {COMMENT_MAX_LENGTH} 字")
        return value


class GeneralFeedbackResponse(BaseModel):
    ok: bool


async def _accessible_run_id(run_id: str | None, user: str | None) -> str | None:
    """会话号只在当前账号能访问、且未过期时记下；否则不记（照常保存反馈，不拒绝）。"""
    if run_id is None:
        return None
    if (
        not await checkpoint.run_exists(run_id)
        or await checkpoint.is_expired(run_id)
        or not await checkpoint.can_access(run_id, user)
    ):
        return None
    return run_id


@router.post("/general-feedback", response_model=GeneralFeedbackResponse)
async def general_feedback(req: GeneralFeedbackRequest, request: Request) -> GeneralFeedbackResponse:
    user = run_log.current_user()
    if not limiter.allow(user or client_ip(request)):
        raise HTTPException(status_code=429, detail="提交过于频繁，请稍后再试")
    run_id = await _accessible_run_id(req.run_id, user)
    await checkpoint.save_general_feedback(req.category, req.step, user, run_id, req.comment)
    run_log.log_event(
        "general_feedback",
        category=req.category,
        step=req.step,
        has_run=run_id is not None,
        comment_length=len(req.comment),
    )
    return GeneralFeedbackResponse(ok=True)
