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

import anyio
from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse, JSONResponse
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
    发送前先打开文件、之后只从这个句柄读的 FileResponse，另外只认单段 Range。

    先打开再发响应头：Starlette 原本先发 200 / 206 头、再按路径打开文件，过期清理（purge_expired 在线程里
    并发，file_store.path 过期时也会自己删）恰好落在这中间时，客户端收到头后连接中断。这里打开失败就回与
    路由相同的 404；打开之后文件再被删，已打开的句柄仍能读完整份（POSIX 删除只摘目录项）。
    读取改走句柄靠覆写 Starlette 0.40–0.41 的两个私有方法 _handle_simple / _handle_single_range；
    升级后签名或调用方式变化会让材料下载的测试变红，届时照新版本重写这两个方法。

    多段 Range（含逗号）当作没有 Range、返回 200 整份：Starlette 0.41 合并多段 Range 的解析是双重循环，
    段数多时开销按平方增长；PDF.js 只发单段，不受影响。因此父类按路径打开的 _handle_multiple_ranges 走不到。
    """

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if "," in Headers(scope=scope).get("range", ""):
            headers = [(k, v) for k, v in scope["headers"] if k.lower() != b"range"]
            scope = {**scope, "headers": headers}
        try:
            file = await anyio.open_file(self.path, "rb")
        except FileNotFoundError:
            gone = JSONResponse(
                {"detail": NOT_FOUND}, status_code=404, headers=_NO_STORE
            )
            await gone(scope, receive, send)
            return
        async with file:
            self._file = file
            # 长度、Last-Modified、ETag 取自已打开的这份文件，与随后读出的字节一致
            self.stat_result = os.fstat(file.wrapped.fileno())
            self.set_stat_headers(self.stat_result)
            await super().__call__(scope, receive, send)

    async def _handle_simple(self, send: Send, send_header_only: bool) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": self.status_code,
                "headers": self.raw_headers,
            }
        )
        await self._send_bytes(send, 0, self.stat_result.st_size, send_header_only)

    async def _handle_single_range(
        self, send: Send, start: int, end: int, file_size: int, send_header_only: bool
    ) -> None:
        self.headers["content-range"] = f"bytes {start}-{end - 1}/{file_size}"
        self.headers["content-length"] = str(end - start)
        await send(
            {"type": "http.response.start", "status": 206, "headers": self.raw_headers}
        )
        await self._send_bytes(send, start, end, send_header_only)

    async def _send_bytes(
        self, send: Send, start: int, end: int, header_only: bool
    ) -> None:
        """从已打开的句柄发送 [start, end) 字节；HEAD 请求只发空正文。"""
        if header_only:
            await send({"type": "http.response.body", "body": b"", "more_body": False})
            return
        await self._file.seek(start)
        more_body = True
        while more_body:
            chunk = (
                await self._file.read(min(self.chunk_size, end - start))
                if start < end
                else b""
            )
            start += len(chunk)
            more_body = bool(chunk) and start < end
            await send(
                {"type": "http.response.body", "body": chunk, "more_body": more_body}
            )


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
    if path is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND, headers=_NO_STORE)
    # 不给 filename：响应头里也不出现文件名。查到路径之后文件才被清理的情况由响应发送前打开文件时处理
    return _SingleRangeFileResponse(
        path, media_type="application/pdf", headers=_NO_STORE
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
