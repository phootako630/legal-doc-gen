# GET  /api/case/{run_id}/material/{material}：审核工作区（#246）材料面板取上传材料，供 PDF.js 分段读取。
# GET  /api/case/{run_id}/material/{material}/text：Word 材料（#247）的解析文字，材料面板显示并标出字段值位置。
# POST /api/case/{run_id}/material-view：律师选中一个字段时前端报一次「查看字段材料」，供 #244 统计。
#
# 上传材料是客户的合同：只有发起分析的账号能取（别人的、过期的会话一律 404，同一句提示，不透露是否存在），
# 只能取本会话的材料，响应禁止任何缓存。
# URL 只含会话编号和会话内的不透明材料引用（案件结果 material_locations 里给出）：不含文件名
# （nginx / uvicorn 访问日志记下完整请求行，文件名常含公司名），也不接受客户端传入的暂存编号。
# 支持 HTTP Range（几十 MB 的扫描件只读正在看的页）：交给 Starlette 的 FileResponse 按磁盘文件分段读，
# 不把整份文件读进内存。只认单段 Range（bytes=a-b、bytes=a-、bytes=-n），其他写法忽略、按没有 Range 返回整份——
# PDF.js 只发单段，而 Starlette 合并多段的解析开销随段数平方增长（见 _SingleRangeFileResponse）。PDF.js 一份材料会发很多次分段请求，这里不记运行日志；
# 律师选中字段的「查看字段材料」事件由前端每次选中报一次（material_view），运行日志只记字段 key。
# 功能开关关闭时接口按不存在处理。
# 取 Word 文字与材料下载同一口径：只有发起分析的账号能取本会话的 Word，别人的、过期的会话一律 404（同一句提示），
# 响应禁止缓存；URL 只含会话编号和 Word 的不透明引用，不含文件名；不记运行日志（文字是合同原文）。
import os
import re

import anyio
from anyio import AsyncFile
from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from starlette.datastructures import Headers
from starlette.responses import MalformedRangeHeader, RangeNotSatisfiable
from starlette.types import Receive, Scope, Send

from app import config
from app.agent import checkpoint
from app.agent.runner import case_material, case_word_text
from app.services import file_store, run_log

router = APIRouter()

_RUN_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_REF_RE = re.compile(r"^[0-9a-f]{32}$")
_FIELD_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
NOT_FOUND = "材料不存在或会话已过期，请重新上传材料"
_NO_STORE = {"Cache-Control": "no-store, private", "Pragma": "no-cache"}
# 只放行单段：bytes=a-b、bytes=a-、bytes=-n（见 _SingleRangeFileResponse）
_SINGLE_RANGE_RE = re.compile(r"bytes=(\d+-\d*|-\d+)")
_BACKWARDS_RANGE = "Range 请求头无效：起点不能大于终点"


class _SingleRangeFileResponse(FileResponse):
    """
    发送前先打开文件、之后只从这个句柄读的 FileResponse，另外只认单段 Range。

    先打开再发响应头：Starlette 原本先发 200 / 206 头、再按路径打开文件，过期清理（purge_expired 在线程里
    并发，file_store.path 过期时也会自己删）恰好落在这中间时，客户端收到头后连接中断。这里打开失败就回与
    路由相同的 404；打开之后文件再被删，已打开的句柄仍能读完整份（POSIX 删除只摘目录项）。

    分派不走父类 __call__，由这里自己选 200 整份 / 206 单段 / 400 / 416，打开的句柄显式传给发送函数，
    所有响应都带禁止缓存的头（父类自己回的 400、416 不带）。仍借用 Starlette 0.40–0.41 的私有方法
    _parse_range_header（解析单段与越界判断）和 _should_use_range（If-Range）；升级后签名或行为变化会让
    材料下载的测试变红，届时照新版本重写。

    Range 头必须完整匹配 bytes=a-b、bytes=a-、bytes=-n 之一，否则按没有 Range 返回 200 整份：PDF.js 只发
    单段；多段（逗号、空格、分号分隔等写法）若交给 Starlette，合并解析的开销随段数平方增长，且父类的多段
    分支按路径打开文件，绕开上面的清理竞态修复。父类的多段分支另外覆写成直接拒绝，作兜底。

    只服务 GET（路由只注册 GET，HEAD 回 405；PDF.js 也不发 HEAD），不处理只发响应头的请求。
    """

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            file = await anyio.open_file(self.path, "rb")
        except FileNotFoundError:
            gone = JSONResponse(
                {"detail": NOT_FOUND}, status_code=404, headers=_NO_STORE
            )
            await gone(scope, receive, send)
            return
        async with file:
            # 长度、Last-Modified、ETag 取自已打开的这份文件，与随后读出的字节一致
            stat_result = os.fstat(file.wrapped.fileno())
            self.set_stat_headers(stat_result)
            size = stat_result.st_size
            try:
                requested = self._requested_range(Headers(scope=scope), stat_result)
            except MalformedRangeHeader:
                # 单段写法已由 _SINGLE_RANGE_RE 把关，解析还报错的只有起点大于终点；不回 Starlette 的英文原文
                bad = PlainTextResponse(
                    _BACKWARDS_RANGE, status_code=400, headers=_NO_STORE
                )
                await bad(scope, receive, send)
                return
            except RangeNotSatisfiable as exc:
                beyond = PlainTextResponse(
                    status_code=416,
                    headers={"Content-Range": f"*/{exc.max_size}", **_NO_STORE},
                )
                await beyond(scope, receive, send)
                return
            if requested is None:
                await send(
                    {
                        "type": "http.response.start",
                        "status": self.status_code,
                        "headers": self.raw_headers,
                    }
                )
                await self._send_bytes(send, file, 0, size)
                return
            start, end = requested
            self.headers["content-range"] = f"bytes {start}-{end - 1}/{size}"
            self.headers["content-length"] = str(end - start)
            await send(
                {
                    "type": "http.response.start",
                    "status": 206,
                    "headers": self.raw_headers,
                }
            )
            await self._send_bytes(send, file, start, end)

    def _requested_range(
        self, headers: Headers, stat_result: os.stat_result
    ) -> tuple[int, int] | None:
        """要发送的单段 [start, end)；没有 Range、不是单段写法、If-Range 不匹配时为 None（发整份）。"""
        http_range = headers.get("range")
        if http_range is None or not _SINGLE_RANGE_RE.fullmatch(http_range):
            return None
        if_range = headers.get("if-range")
        if if_range is not None and not self._should_use_range(if_range, stat_result):
            return None
        (requested,) = self._parse_range_header(http_range, stat_result.st_size)
        return requested

    async def _handle_multiple_ranges(
        self,
        send: Send,
        ranges: list[tuple[int, int]],
        file_size: int,
        send_header_only: bool,
    ) -> None:
        """兜底：多段 Range 不应走到这里（见类注释）。父类实现按路径打开文件，这里直接拒绝。

        参数照父类签名保留（覆写需要），不使用。
        """
        raise RuntimeError("材料下载只支持单段 Range")

    async def _send_bytes(
        self, send: Send, file: AsyncFile[bytes], start: int, end: int
    ) -> None:
        """从已打开的句柄 file 发送 [start, end) 字节。"""
        await file.seek(start)
        more_body = True
        while more_body:
            chunk = (
                await file.read(min(self.chunk_size, end - start))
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


class WordTextResponse(BaseModel):
    text: str  # 系统解析出的 Word 文字，段落之间换行；字段定位的 word.mark 按它的 UTF-16 下标


@router.get("/case/{run_id}/material/{material}/text")
async def word_material_text(run_id: str, material: str) -> JSONResponse:
    """会话 Word 材料的解析文字（#247）。"""
    text = None
    if (
        config.REVIEW_WORKSPACE_ENABLED
        and _RUN_ID_RE.fullmatch(run_id)
        and _REF_RE.fullmatch(material)
    ):
        text = await case_word_text(run_id, material, run_log.current_user())
    if text is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND, headers=_NO_STORE)
    return JSONResponse(WordTextResponse(text=text).model_dump(), headers=_NO_STORE)


class MaterialViewRequest(BaseModel):
    # 律师选中的字段 key；不合规的 key 记为 None（只记 key，不记取值）
    field: str | None = Field(default=None, max_length=64)


@router.post("/case/{run_id}/material-view", status_code=204)
async def material_view(run_id: str, req: MaterialViewRequest) -> Response:
    """
    记一次「查看字段材料」（field_material_view）：每次选中字段一次，不随 PDF.js 分段请求重复计数。

    只核对会话登记过、未过期、属于当前账号（checkpoint.accessible），不取案件状态：get_case 会重算整案
    材料定位并记 run_state、material_highlight，律师逐项选中时成倍重复（#331）。
    """
    ok = (
        config.REVIEW_WORKSPACE_ENABLED
        and _RUN_ID_RE.fullmatch(run_id) is not None
        and await checkpoint.accessible(run_id, run_log.current_user())
    )
    if not ok:
        raise HTTPException(
            status_code=404, detail="上次的案件已过期或不存在，请重新上传材料"
        )
    field = req.field if req.field and _FIELD_RE.fullmatch(req.field) else None
    run_log.log_event("field_material_view", run_id=run_id, field=field)
    return Response(status_code=204)
