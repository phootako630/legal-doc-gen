# POST /api/validate：审核页律师改字段后重算「系统自动校验」（#216），只跑确定性代码校验，不调模型。
#
# 入参与 /api/generate 的 validated_json 同形（审核页当前字段，含律师修改）；返回的 validations 与
# 分析结果里的 validations 同一序列化格式（validators.check_to_dict）。重算逻辑见 services/review_checks.py：
# 与起诉状渲染判冲突用同一份预处理后的字段，面板结论与起诉状一致。
# 带 run_id 且会话可访问时，连同读材料原文的提醒、材料是否齐全一起重算；否则只算字段级校验，
# 前端保留其余几项分析时的结论。登录由全局中间件把关（routers/auth.py）。不记运行日志：律师每改一处就调一次。
from fastapi import APIRouter
from pydantic import BaseModel

from app.agent.runner import review_materials
from app.services import run_log
from app.services.review_checks import recheck
from app.services.validators import check_to_dict

router = APIRouter()


class ValidateRequest(BaseModel):
    validated_json: dict  # type: ignore[type-arg]
    # 可选：关联 agent 会话，据此读上传材料与清点结论（缺省或会话已过期则只算字段级校验）
    run_id: str | None = None


class ValidateResponse(BaseModel):
    validations: list[dict]  # type: ignore[type-arg]


@router.post("/validate", response_model=ValidateResponse)
async def validate(req: ValidateRequest) -> ValidateResponse:
    """按审核页当前字段重算确定性校验（非 LLM），返回最新结论。"""
    materials = await review_materials(req.run_id, run_log.current_user()) if req.run_id else None
    files, checklist = materials if materials else (None, None)
    checks = recheck(req.validated_json, files, checklist)
    return ValidateResponse(validations=[check_to_dict(c) for c in checks])
