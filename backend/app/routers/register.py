# /api/register：「起诉登记表」页的接口（#392），全部只给管理员用（路由级 require_admin）。
#
# 查看整张表、待提醒件数；登记的增删改与手动标记；案件与登记的人工对应；Excel 导入（先比对、后保存）与导出。
# 每个案件只返回律所同意的几项（合同编号、被告、工程地点、经办律师、开始与生成时间，见 docs/adr/0002）和一个
# 对外编号 ref；不返回案件编号，管理员拿不到打开别人案件的线索。
import asyncio
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, field_validator

from app.agent import register_sync
from app.routers.auth import current_user, require_admin
from app.services import auth_store, register_excel, register_store
from app.services.register_match import CN_TZ, CaseBrief, EntryView, RegisterView, cn_date, strip_invisible
from app.services.register_store import EntryInput, ImportItem

router = APIRouter(prefix="/register", dependencies=[Depends(require_admin)])

_MAX_FILE_BYTES = 5 * 1024 * 1024
Status = Literal["not_started", "in_progress", "generated", "expired", "check", "external", "ignored"]
STATUS_LABELS: dict[str, str] = {  # 前端 lib/register.ts 的 STATUS_LABEL 与此一致
    "not_started": "未开始",
    "in_progress": "进行中",
    "generated": "已生成起诉状",
    "expired": "到期未完成",
    "check": "请核对",
    "external": "系统外完成",
    "ignored": "不用处理",
}
User = Annotated[str | None, Depends(current_user)]


class CaseItem(BaseModel):
    ref: str
    contract_no: str
    defendant: str
    project_site: str
    lawyer: str | None
    started_at: float
    generated_at: float | None


class EntryItem(BaseModel):
    id: str
    defendant: str
    contract_no: str
    received_on: date
    note: str
    status: Status
    lawyer: str | None
    project_site: str | None
    started_at: float | None
    generated_at: float | None
    overdue: bool
    linked: bool  # 有案件是管理员人工对上的
    candidates: list[CaseItem]
    updated_at: float
    updated_by: str | None
    version: int


class RegisterResponse(BaseModel):
    today: date
    entries: list[EntryItem]
    unregistered: list[CaseItem]  # 生成过起诉状、却没对上任何登记的案件
    synced: bool  # False：案件信息没能全部更新，状态可能不是最新


class SummaryResponse(BaseModel):
    overdue: int


class EntryValues(BaseModel):
    defendant: str = Field(max_length=1000)
    contract_no: str = Field(max_length=1000)
    received_on: date
    note: str = Field(default="", max_length=5000)

    @field_validator("defendant", "contract_no", "note", mode="before")
    @classmethod
    def _drop_invisible(cls, value: object) -> object:
        """先去掉看不见的字符再校验：不成对的代理字符过不了长度校验，报错时响应也编不成 UTF-8，只会返回 500。"""
        return strip_invisible(value, keep="\n\t") if isinstance(value, str) else value

    def to_input(self) -> EntryInput:
        return EntryInput(self.defendant, self.contract_no, self.received_on, self.note)


class AddRequest(EntryValues):
    allow_duplicate: bool = False
    case_ref: str | None = Field(default=None, max_length=64)


class VersionedRequest(BaseModel):
    version: int


class UpdateRequest(EntryValues, VersionedRequest):
    allow_duplicate: bool = False


class MarkRequest(VersionedRequest):
    mark: Literal["external", "ignored"] | None


class CaseRefRequest(BaseModel):
    case_ref: str = Field(max_length=64)


class ImportChange(BaseModel):
    label: str
    old: str
    new: str


class ImportTargetItem(BaseModel):
    entry_id: str
    version: int
    received_on: date
    values: EntryValues  # 更新后的完整内容；表格里备注留空时保留原来的
    changes: list[ImportChange]


class ImportRowItem(BaseModel):
    row: int
    kind: register_excel.RowKind
    values: EntryValues | None
    targets: list[ImportTargetItem]
    message: str


class ImportPreview(BaseModel):
    source_file: str
    rows: list[ImportRowItem]


class ImportSaveItem(BaseModel):
    values: EntryValues
    entry_id: str | None = None
    version: int | None = None


class ImportRequest(BaseModel):
    items: list[ImportSaveItem] = Field(max_length=register_excel.MAX_IMPORT_ROWS)


class ImportResult(BaseModel):
    added: int
    updated: int


class ExportRequest(BaseModel):
    ids: list[str]  # 页面上筛选、排序后的登记，按显示顺序


@contextmanager
def _refusals() -> Iterator[None]:
    """登记库拒绝的操作换成中文响应：已删除 404，别人刚改过或编号已登记过 409，其余 400。"""
    try:
        yield
    except register_store.EntryNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except register_store.EntryChanged as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except register_store.RegisterError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _duplicate(exc: register_store.DuplicateEntry) -> JSONResponse:
    """编号已登记过：前端凭 duplicate 区分，让管理员确认后带 allow_duplicate 再提交。"""
    return JSONResponse({"detail": str(exc), "duplicate": True}, status_code=409)


def _names() -> dict[str, str]:
    return {u.username: u.shown_name for u in auth_store.list_users()}


def _case_item(c: CaseBrief, names: dict[str, str]) -> CaseItem:
    return CaseItem(
        ref=c.ref,
        contract_no=c.contract_no,
        defendant=c.defendant,
        project_site=c.project_site,
        lawyer=names.get(c.owner, c.owner) if c.owner else None,
        started_at=c.started_at,
        generated_at=c.generated_at,
    )


def _entry_item(view: EntryView, cases: list[CaseBrief], names: dict[str, str]) -> EntryItem:
    e = view.entry
    case = _case_item(view.case, names) if view.case else None
    return EntryItem(
        id=e.id,
        defendant=e.defendant,
        contract_no=e.contract_no,
        received_on=e.received_on,
        note=e.note,
        status=view.status,
        lawyer=case.lawyer if case else None,
        project_site=case.project_site if case else None,
        started_at=case.started_at if case else None,
        generated_at=case.generated_at if case else None,
        overdue=view.overdue,
        linked=any(c.linked_entry == e.id for c in cases),
        candidates=[_case_item(c, names) for c in view.candidates],
        updated_at=e.updated_at,
        updated_by=names.get(e.updated_by, e.updated_by) if e.updated_by else None,
        version=e.version,
    )


def _entry_items(view: RegisterView, names: dict[str, str]) -> list[EntryItem]:
    return [_entry_item(v, view.assigned.get(v.entry.id, []), names) for v in view.entries]


def _load() -> RegisterResponse:
    now = time.time()
    view, names = register_store.load_view(now), _names()
    generated = sorted(
        (c for c in view.unmatched if c.generated_at is not None),
        key=lambda c: c.generated_at or 0,
        reverse=True,
    )
    return RegisterResponse(
        today=cn_date(now),
        entries=_entry_items(view, names),
        unregistered=[_case_item(c, names) for c in generated],
        synced=True,
    )


@router.get("", response_model=RegisterResponse)
async def get_register() -> RegisterResponse:
    """整张表。先把案件的最新信息抄过来；抄不成也照常返回，synced 为 False。"""
    synced = await register_sync.sync()
    response = await asyncio.to_thread(_load)
    response.synced = synced
    return response


@router.get("/summary", response_model=SummaryResponse)
async def get_summary() -> SummaryResponse:
    """左侧导航显示的件数：收到超过 3 天仍没开始的。"""
    await register_sync.sync()
    view = await asyncio.to_thread(register_store.load_view)
    return SummaryResponse(overdue=sum(v.overdue for v in view.entries))


# 以下是同步函数：SQLite 与 Excel 读写放到线程池里跑，不卡事件循环


@router.post("/entries", status_code=204, response_model=None)
def add_entry(req: AddRequest, user: User) -> Response:
    with _refusals():
        try:
            register_store.add_entry(req.to_input(), user, req.allow_duplicate, req.case_ref)
        except register_store.DuplicateEntry as exc:
            return _duplicate(exc)
    return Response(status_code=204)


@router.put("/entries/{entry_id}", status_code=204, response_model=None)
def update_entry(entry_id: str, req: UpdateRequest, user: User) -> Response:
    with _refusals():
        try:
            register_store.update_entry(entry_id, req.version, req.to_input(), user, req.allow_duplicate)
        except register_store.DuplicateEntry as exc:
            return _duplicate(exc)
    return Response(status_code=204)


@router.post("/entries/{entry_id}/mark", status_code=204)
def mark_entry(entry_id: str, req: MarkRequest, user: User) -> None:
    with _refusals():
        register_store.set_mark(entry_id, req.version, req.mark, user)


@router.post("/entries/{entry_id}/delete", status_code=204)
def delete_entry(entry_id: str, req: VersionedRequest) -> None:
    with _refusals():
        register_store.delete_entry(entry_id, req.version)


@router.post("/entries/{entry_id}/link", status_code=204)
def link_case(entry_id: str, req: CaseRefRequest, user: User) -> None:
    """确认这个案件就是这条登记。"""
    with _refusals():
        register_store.link_case(entry_id, req.case_ref, user)


@router.post("/entries/{entry_id}/unlink", status_code=204)
def unlink_cases(entry_id: str, user: User) -> None:
    """撤销人工对应，回到按合同编号自动对。"""
    with _refusals():
        register_store.unlink_cases(entry_id, user)


@router.post("/entries/{entry_id}/dismiss", status_code=204)
def dismiss_case(entry_id: str, req: CaseRefRequest, user: User) -> None:
    """确认不是同一件。"""
    with _refusals():
        register_store.dismiss_case(entry_id, req.case_ref, user)


def _values(v: EntryInput) -> EntryValues:
    return EntryValues(
        defendant=v.defendant, contract_no=v.contract_no, received_on=v.received_on, note=v.note
    )


@router.post("/import/preview", response_model=ImportPreview)
def preview_import(file: UploadFile = File(...)) -> ImportPreview:
    """逐行与已有登记比对，此步不保存。"""
    content = file.file.read(_MAX_FILE_BYTES + 1)
    if len(content) > _MAX_FILE_BYTES:
        raise HTTPException(status_code=400, detail="表格文件过大（上限 5MB）")
    filename = file.filename or "起诉登记表"
    try:
        rows = register_excel.compare_file(filename, content, register_store.list_entries())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ImportPreview(
        source_file=filename,
        rows=[
            ImportRowItem(
                row=r.row,
                kind=r.kind,
                values=_values(r.values) if r.values else None,
                targets=[
                    ImportTargetItem(
                        entry_id=t.entry_id,
                        version=t.version,
                        received_on=t.received_on,
                        values=_values(t.values),
                        changes=[ImportChange(label=label, old=old, new=new) for label, old, new in t.changes],
                    )
                    for t in r.targets
                ],
                message=r.message,
            )
            for r in rows
        ],
    )


@router.post("/import", response_model=ImportResult)
def save_import(req: ImportRequest, user: User) -> ImportResult:
    """保存管理员确认过的行；期间有登记被别人改过就全部不保存，请重新比对。"""
    items = [ImportItem(i.values.to_input(), i.entry_id, i.version) for i in req.items]
    with _refusals():
        added, updated = register_store.import_entries(items, user)
    return ImportResult(added=added, updated=updated)


def _time_text(ts: float | None) -> str:
    return datetime.fromtimestamp(ts, CN_TZ).strftime("%Y-%m-%d %H:%M") if ts else ""


@router.post("/export")
def export_entries(req: ExportRequest) -> Response:
    """导出页面上筛选出的登记，按显示的顺序。"""
    view = register_store.load_view()
    items = {e.id: e for e in _entry_items(view, _names())}
    rows = [
        [
            e.defendant,
            e.contract_no,
            e.received_on.isoformat(),
            STATUS_LABELS[e.status],
            e.lawyer or "",
            _time_text(e.started_at),
            _time_text(e.generated_at),
            e.note,
        ]
        for e in (items[i] for i in req.ids if i in items)
    ]
    filename = f"起诉登记表_{cn_date(time.time()).isoformat()}.xlsx"
    return Response(
        content=register_excel.to_xlsx(rows),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
