# POST /api/resume：律师在断点处给出决定后恢复 agent，返回更新后的 CaseState
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.agent.runner import CaseChanged, Draining, InvalidAnswer, run_resume
from app.agent.state import CaseState
from app.routers.analyze import DRAINING_DETAIL, failure_detail
from app.routers.cases import rejected
from app.services import run_log

router = APIRouter()


class ResumeRequest(BaseModel):
    run_id: str
    # 冲突选值 / 补录：{字段key: 取值}；选本案合同的（#635）取值是一个对象，见 services/contract_choice
    decisions: dict[str, Any] = {}
    # 律师看到的版本；升级前就开着的旧页面不带，按旧规则处理（见 runner.run_resume）
    version: int | None = None
    # 可选进度 id：前端需要展示恢复进度时带上（与分析进度同一套接口查询）
    progress_id: str | None = Field(default=None, max_length=128)


@router.post("/resume", response_model=CaseState)
async def resume(req: ResumeRequest) -> CaseState | JSONResponse:
    """在 interrupt 断点处提交决定并恢复；可能再次返回 pending，直至 pending=null。"""
    try:
        return await run_resume(
            req.run_id, req.decisions, run_log.current_user(), req.version, req.progress_id
        )
    except (KeyError, CaseChanged) as e:
        return await rejected(req.run_id, e)
    except InvalidAnswer as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    except Draining as e:
        raise HTTPException(status_code=503, detail=DRAINING_DETAIL) from e
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=failure_detail("恢复失败", e)) from e
