# 我的案件（#359）：
# GET /api/cases：本人发起、还没到期的案件列表
# GET /api/case/{run_id}：案件当前状态（含律师的修改与版本号），刷新页面或从列表打开时取
# GET /api/case/{run_id}/progress：分析中的案件跑到哪一步，供前端轮询
# PUT /api/case/{run_id}/edits：保存律师在审核页的全部修改，附所见版本
# POST /api/case/{run_id}/reanalyze：分析失败的案件从中断处接着跑（#373），受理后立即返回
# GET /api/case/{run_id}/materials：补充材料时列出案件里已有的材料（#598）
# POST /api/case/{run_id}/supplement：补充材料后把改动后的全部材料从头重跑，受理后立即返回，进度同上
# POST /api/case/{run_id}/contract-choice：改选本案合同后把当前的全部材料从头重跑（#640），同上
#
# 不是本人的案件一律按不存在处理（404）。版本不是最新：409，附最新的案件；已到期：410。
# 生成起诉状、断点作答的拒绝也用这里的 rejected()，前端按同一口径处理。
import re
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints

from app.agent import cases, supplement
from app.agent.runner import (
    CaseChanged,
    CaseExpired,
    InvalidAnswer,
    case_progress,
    get_case,
    is_running,
    reanalyze,
)
from app.agent.state import CaseState, CaseSummary
from app.agent.supplement import CaseMaterials
from app.routers.analyze import (
    REFUSALS,
    FileInput,
    LlmProgress,
    log_type_overrides,
    not_started,
)
from app.services import run_log
from app.services.doc_types import DocType

router = APIRouter()

# run_id 是 uuid4().hex；其他格式直接按不存在处理，不拿去查库
_RUN_ID_RE = re.compile(r"^[0-9a-f]{32}$")
# 已到期的案件每小时清除一次，清除后与不存在的分不开，所以 404 的说明里也提到到期
NOT_FOUND = "案件不存在或已到期清除，请重新上传材料"
EXPIRED = "案件已到期清除，请重新上传材料"
CHANGED = "这个案件在别处改过，请载入最新内容"
ANALYZING = "这个案件正在分析，请等分析完再改选"
NOT_FAILED = "这个案件已经在重新分析，或已分析完，请看最新状态"

FieldKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,63}$")]
FieldText = Annotated[str, StringConstraints(max_length=50_000)]


async def rejected(
    run_id: str, exc: KeyError | CaseChanged, changed: str = CHANGED
) -> JSONResponse:
    """提交被拒绝时的响应：不存在 404、已到期 410、别处改过 409（附最新的案件）。"""
    if isinstance(exc, CaseExpired):
        return JSONResponse({"detail": EXPIRED}, status_code=410)
    case = await get_case(run_id, run_log.current_user()) if isinstance(exc, CaseChanged) else None
    if case is None:
        return JSONResponse({"detail": NOT_FOUND}, status_code=404)
    return JSONResponse({"detail": changed, "case": case.model_dump(mode="json")}, status_code=409)


@router.get("/cases", response_model=list[CaseSummary])
async def my_cases() -> list[CaseSummary]:
    return await cases.list_cases(run_log.current_user())


@router.get("/case/{run_id}", response_model=CaseState)
async def get_case_state(run_id: str) -> CaseState:
    case = await get_case(run_id, run_log.current_user()) if _RUN_ID_RE.fullmatch(run_id) else None
    if case is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return case


@router.get("/case/{run_id}/progress", response_model=LlmProgress)
async def get_case_progress(run_id: str) -> LlmProgress:
    progress = await case_progress(run_id, run_log.current_user())
    if progress is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return LlmProgress(**progress)


class SaveEditsRequest(BaseModel):
    version: int  # 律师看到的版本
    edits: dict[FieldKey, FieldText] = Field(max_length=200)  # 全部修改，不是增量


class SaveEditsResponse(BaseModel):
    version: int


@router.put("/case/{run_id}/edits", response_model=SaveEditsResponse)
async def save_case_edits(run_id: str, req: SaveEditsRequest) -> SaveEditsResponse | JSONResponse:
    try:
        version = await cases.save_edits(run_id, run_log.current_user(), req.version, req.edits)
    except (KeyError, CaseChanged) as exc:
        return await rejected(run_id, exc)
    return SaveEditsResponse(version=version)


@router.post("/case/{run_id}/reanalyze", status_code=204)
async def reanalyze_case(run_id: str) -> Response:
    """已完成的步骤不重做。连点两次、两处同时点只跑一次，其余 409 附最新的案件（分析中）。"""
    try:
        await reanalyze(run_id, run_log.current_user())
    except (KeyError, CaseChanged) as exc:
        return await rejected(run_id, exc, NOT_FAILED)
    except REFUSALS as exc:
        raise not_started(exc) from exc
    return Response(status_code=204)


@router.get("/case/{run_id}/materials", response_model=CaseMaterials)
async def get_case_materials(run_id: str) -> CaseMaterials | JSONResponse:
    """上次补充没有成功的，按那次的材料列，另附那次去掉的。"""
    try:
        return await supplement.case_materials(run_id, run_log.current_user())
    except (KeyError, CaseChanged) as exc:
        return await rejected(run_id, exc)
    except REFUSALS as exc:
        raise not_started(exc) from exc


class KeptMaterial(BaseModel):
    id: Annotated[str, StringConstraints(max_length=64)]  # GET /materials 给的编号
    identified_type: DocType


class SupplementRequest(BaseModel):
    version: int  # 律师看到的版本
    kept: list[KeptMaterial] = Field(max_length=1000)  # 保留的，没列出的就是去掉
    # 律师看到的全部已有材料的编号，保留的和去掉的都在内；升级前打开的页面不带
    seen: list[Annotated[str, StringConstraints(max_length=64)]] | None = Field(default=None, max_length=1000)
    added: list[FileInput] = []  # 新上传的，同开始分析


@router.post("/case/{run_id}/supplement", status_code=204)
async def supplement_case(run_id: str, req: SupplementRequest) -> Response:
    """成功之前原案件不变；没成功时案件状态里带 supplement_failed，用同一个接口再试。"""
    kept = {m.id: m.identified_type for m in req.kept}
    added = [f.as_state() for f in req.added]
    try:
        await supplement.start(run_id, run_log.current_user(), req.version, kept, added, req.seen)
    except (KeyError, CaseChanged) as exc:
        return await rejected(run_id, exc)
    except REFUSALS as exc:
        raise not_started(exc) from exc
    log_type_overrides(req.added)
    return Response(status_code=204)


class ContractChoiceRequest(BaseModel):
    version: int  # 律师看到的版本
    answer: Any = None  # 形状同断点作答，见 services/contract_choice；由那里校验，给出中文原因


@router.post("/case/{run_id}/contract-choice", status_code=204)
async def rechoose_contract(run_id: str, req: ContractChoiceRequest) -> Response:
    """成功之前原案件和原来的选择都不变；没成功时案件状态里带 failed_contract_choice，用同一个接口再试。"""
    try:
        await supplement.rechoose(run_id, run_log.current_user(), req.version, req.answer)
    except (KeyError, CaseChanged) as exc:
        return await rejected(run_id, exc, ANALYZING if is_running(run_id) else CHANGED)
    except InvalidAnswer as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except REFUSALS as exc:
        raise not_started(exc) from exc
    return Response(status_code=204)
