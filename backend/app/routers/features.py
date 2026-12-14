# GET /api/features：前端在运行时读取的功能开关（#246）。开关在后端配置里，改配置重启即生效，不用重新构建前端；
# 只返回开关是否打开，不含案件信息。
from fastapi import APIRouter
from pydantic import BaseModel

from app import config

router = APIRouter()


class FeaturesResponse(BaseModel):
    # 审核工作区（#243 / #246）：关闭时前端照旧显示「原件第 N 页」弹窗
    review_workspace: bool


@router.get("/features", response_model=FeaturesResponse)
async def features() -> FeaturesResponse:
    return FeaturesResponse(review_workspace=config.REVIEW_WORKSPACE_ENABLED)
