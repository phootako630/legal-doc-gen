# GET  /api/case/{run_id}/material/{material}：审核工作区（#246）材料面板取上传材料，供 PDF.js 分段读取。
# POST /api/case/{run_id}/material-view：律师选中一个字段时前端报一次「查看字段材料」，供 #244 统计。
#
# 上传材料是客户的合同：只有发起分析的账号能取（别人的、过期的会话一律 404，同一句提示，不透露是否存在），
# 只能取本会话的材料，响应禁止任何缓存。
# URL 只含会话编号和会话内的不透明材料引用（案件结果 material_locations 里给出）：不含文件名
# （nginx / uvicorn 访问日志记下完整请求行，文件名常含公司名），也不接受客户端传入的暂存编号。
# 支持 HTTP Range（几十 MB 的扫描件只读正在看的页）：交给 Starlette 的 FileResponse 按磁盘文件分段读，
# 不把整份文件读进内存。只认单段 Range：多段 Range（含逗号）忽略、按没有 Range 返回整份——PDF.js 只发单段，
# 而 Starlette 合并多段的解析开销随段数平方增长（见 _SingleRangeFileResponse）。PDF.js 一份材料会发很多次分段请求，这里不记运行日志；
# 律师选中字段的「查看字段材料」事件由前端每次选中报一次（material_view），运行日志只记字段 key。
# 功能开关关闭时接口按不存在处理。
import os
import re

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.datastructures import Headers
from starlette.types import Receive, Scope, Send

from app import config
from app.agent.runner import case_material, get_case
from app.services import file_store, run_log

router = APIRouter()

_RUN_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_REF_RE = re.compile(r"^[0-9a-f]{32}$")
_FIELD_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
NOT_FOUND = "材料不存在或会话已过期，请重新上传材料"
_NO_STORE = {"Cache-Control": "no-store, private", "Pragma": "no-cache"}


class _SingleRangeFileResponse(FileResponse):
    """
    只认单段 Range 的 FileResponse：请求带多段 Range（含逗号）时当作没有 Range，返回 200 整份。
    Starlette 0.41 合并多段 Range 的解析是双重循环，段数多时开销按平方增长；PDF.js 只发单段，不受影响。
    """

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if "," in Headers(scope=scope).get("range", ""):
            headers = [(k, v) for k, v in scope["headers"] if k.lower() != b"range"]
            scope = {**scope, "headers": headers}
        await super().__call__(scope, receive, send)


@router.get("/case/{run_id}/material/{material}")
async def material_file(run_id: str, material: str) -> FileResponse:
    """会话材料的 PDF 字节，支持 Range 分段读取。"""
    file_id = None
    if (
        config.REVIEW_WORKSPACE_ENABLED
        and _RUN_ID_RE.fullmatch(run_id)
        and _REF_RE.fullmatch(material)
    ):
        file_id = await case_material(run_id, material, run_log.current_user())
    path = file_store.path(file_id)
    try:
        # 先在这里取文件信息再交给 FileResponse：过期清理恰好在查到路径之后删掉文件时，回同一句 404，
        # 而不是让 FileResponse 发送时找不到文件抛错回 500。与 file_store.path 同为一次元数据读取，不进线程池
        stat_result = os.stat(path) if path is not None else None
    except FileNotFoundError:
        stat_result = None
    if path is None or stat_result is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND, headers=_NO_STORE)
    # 不给 filename：响应头里也不出现文件名
    return _SingleRangeFileResponse(
        path, media_type="application/pdf", headers=_NO_STORE, stat_result=stat_result
    )


class MaterialViewRequest(BaseModel):
    # 律师选中的字段 key；不合规的 key 记为 None（只记 key，不记取值）
    field: str | None = Field(default=None, max_length=64)


@router.post("/case/{run_id}/material-view", status_code=204)
async def material_view(run_id: str, req: MaterialViewRequest) -> Response:
    """记一次「查看字段材料」（field_material_view）：每次选中字段一次，不随 PDF.js 分段请求重复计数。"""
    case = None
    if config.REVIEW_WORKSPACE_ENABLED and _RUN_ID_RE.fullmatch(run_id):
        case = await get_case(run_id, run_log.current_user())
    if case is None:
        raise HTTPException(
            status_code=404, detail="上次的案件已过期或不存在，请重新上传材料"
        )
    field = req.field if req.field and _FIELD_RE.fullmatch(req.field) else None
    run_log.log_event("field_material_view", run_id=run_id, field=field)
    return Response(status_code=204)
