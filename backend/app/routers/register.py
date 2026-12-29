# /api/register：「起诉登记表」页的接口（#392），全部只给管理员用（路由级 require_admin）。
#
# 查看整张表、待提醒件数；登记的增删改、批量登记与手动标记；案件与登记的人工对应；Excel 导入（先比对、后保存）与导出。
# 每个案件只返回律所同意的几项（合同编号、被告、工程地点、经办律师、开始与生成时间，见 docs/adr/0002）和一个
# 对外编号 ref；不返回案件编号，管理员拿不到打开别人案件的线索。
import asyncio
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, field_validator, model_validator

from app.agent import register_sync
from app.routers.auth import current_user, require_admin
from app.services import register_excel, register_store
from app.services.register_match import (
    CaseBrief,
    EntryView,
    Mark,
    RegisterView,
    Status,
    cn_date,
    strip_invisible,
    unregistered,
)
from app.services.register_people import Lawyers
from app.services.register_store import Assignment, BatchItem, EntryInput, ImportItem

router = APIRouter(prefix="/register", dependencies=[Depends(require_admin)])

_MAX_FILE_BYTES = 5 * 1024 * 1024
# 批量登记一次最多几条；= 前端 lib/register-batch.ts 的 BATCH_MAX
_BATCH_MAX = 100
User = Annotated[str | None, Depends(current_user)]


class CaseItem(BaseModel):
    ref: str
    contract_no: str
    defendant: str
    project_site: str
    lawyer: str | None  # 几个账号同名时带上账号名
    started_at: float
    generated_at: float | None


class CountedOn(BaseModel):
    received_on: date
    note: str


class CandidateItem(CaseItem):
    counted_on: CountedOn | None  # 这个案件现在算在哪条登记上；没算在任何一条上为空


class LawyerItem(BaseModel):
    username: str
    name: str  # 姓名；几个账号同名时带上账号名


class AssigneeItem(LawyerItem):
    active: bool  # False：账号已停用，要改派


class AssignmentItem(BaseModel):
    before: str | None  # 律师的名字；为空是原来没指派
    assignee: str | None  # 为空是取消指派
    at: float
    by: str | None


class EntryItem(BaseModel):
    id: str
    defendant: str
    contract_no: str
    received_on: date
    note: str
    assignee: AssigneeItem | None  # 指派律师
    acknowledged_at: float | None  # 指派律师点「已收到」的时间
    awaiting_receipt: bool  # 还没开始，指派律师也还没点「已收到」；账号已停用的不算，要改派
    assignments: list[AssignmentItem]  # 先后指派给过谁，先发生的在前
    status: Status
    lawyer: str | None
    project_site: str | None
    started_at: float | None
    generated_at: float | None
    overdue: bool
    linked: bool  # 有案件是管理员人工对上的
    candidates: list[CandidateItem]
    updated_at: float
    updated_by: str | None
    version: int


class RegisterResponse(BaseModel):
    today: date
    entries: list[EntryItem]
    lawyers: list[LawyerItem]  # 可以指派的账号
    unregistered: list[CaseItem]  # 生成过起诉状、却没对上任何登记的案件
    synced: bool  # False：案件信息没能全部更新，状态可能不是最新


class SummaryResponse(BaseModel):
    overdue: int


class EntryValues(BaseModel):
    defendant: str = Field(max_length=1000)
    contract_no: str = Field(max_length=1000)
    received_on: date
    note: str = Field(default="", max_length=5000)
    assignee: str | None = Field(default=None, max_length=100)  # 指派律师的账号；编辑时不带这一项的保留原来的

    @field_validator("defendant", "contract_no", "note", "assignee", mode="before")
    @classmethod
    def _drop_invisible(cls, value: object) -> object:
        """先去掉看不见的字符再校验：不成对的代理字符过不了长度校验，报错时响应也编不成 UTF-8，只会返回 500。"""
        return strip_invisible(value, keep="\n\t") if isinstance(value, str) else value

    def to_input(self) -> EntryInput:
        return EntryInput(
            self.defendant,
            self.contract_no,
            self.received_on,
            self.note,
            self.assignee or None,
            keep_assignee="assignee" not in self.model_fields_set,
        )


class AddRequest(EntryValues):
    allow_duplicate: bool = False
    case_ref: str | None = Field(default=None, max_length=64)


class BatchAddItem(EntryValues):
    # 确认「再次要求起诉」时看到的同编号登记；没确认过为空，见 register_store.BatchItem
    confirmed_duplicates: list[Annotated[str, Field(max_length=64)]] | None = Field(default=None, max_length=1000)


class BatchAddRequest(BaseModel):
    items: list[BatchAddItem] = Field(min_length=1, max_length=_BATCH_MAX)


class VersionedRequest(BaseModel):
    version: int


class UpdateRequest(EntryValues, VersionedRequest):
    allow_duplicate: bool = False

    # 先于 _drop_invisible 执行：取出的账号照常清理、校验
    @field_validator("assignee", mode="before")
    @classmethod
    def _username_from_old_page(cls, value: object) -> object:
        """
        指派律师功能（#413）上线前打开的登记表页，编辑时把读到的登记整条提交，指派律师是 {username, name, active}：
        取其中的账号，否则保存失败，页面上又看不出要刷新。上线后管理员都刷新过页面，就可以去掉。
        """
        if not isinstance(value, dict):
            return value
        username = value.get("username")
        # 没有账号的不能当成取消指派：换成空对象，按类型不对报 422
        return username if isinstance(username, str) and strip_invisible(username).strip() else {}


class MarkRequest(VersionedRequest):
    mark: Mark | None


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
    values: EntryValues  # 更新后的完整内容；表格里备注、指派律师留空或认不准时保留原来的
    changes: list[ImportChange]


class ImportRowItem(BaseModel):
    row: int
    kind: register_excel.RowKind
    values: EntryValues | None
    targets: list[ImportTargetItem]
    message: str
    can_add: bool  # 可以选「新增一条」
    assignee_text: str | None  # 表格里写的指派律师认不准是谁，要管理员选


class ImportPreview(BaseModel):
    source_file: str
    rows: list[ImportRowItem]


class ImportSaveItem(BaseModel):
    values: EntryValues
    entry_id: str | None = None
    version: int | None = None

    @model_validator(mode="after")
    def _version_with_entry(self) -> "ImportSaveItem":
        if (self.entry_id is None) != (self.version is None):
            raise ValueError("更新已有登记要同时给出 entry_id 和 version，否则会盖掉别人刚改的内容")
        return self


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
    """编号已登记过：前端凭 duplicate 区分，让管理员确认后再提交。"""
    return JSONResponse({"detail": str(exc), "duplicate": True}, status_code=409)


def _case_item(c: CaseBrief, lawyers: Lawyers) -> CaseItem:
    return CaseItem(
        ref=c.ref,
        contract_no=c.contract_no,
        defendant=c.defendant,
        project_site=c.project_site,
        lawyer=lawyers.label(c.owner) if c.owner else None,
        started_at=c.started_at,
        generated_at=c.generated_at,
    )


def _candidate_item(c: CaseBrief, view: RegisterView, lawyers: Lawyers) -> CandidateItem:
    on = view.counted_on(c.ref)
    counted_on = CountedOn(received_on=on.received_on, note=on.note) if on else None
    return CandidateItem(**_case_item(c, lawyers).model_dump(), counted_on=counted_on)


def _assignee_item(username: str, lawyers: Lawyers) -> AssigneeItem:
    return AssigneeItem(
        username=username, name=lawyers.label(username), active=lawyers.is_active(username)
    )


def _assignment_item(a: Assignment, lawyers: Lawyers) -> AssignmentItem:
    return AssignmentItem(
        before=lawyers.label(a.before) if a.before else None,
        assignee=lawyers.label(a.assignee) if a.assignee else None,
        at=a.at,
        by=lawyers.shown(a.by) if a.by else None,
    )


def _entry_item(
    view: EntryView, whole: RegisterView, lawyers: Lawyers, history: list[Assignment]
) -> EntryItem:
    e = view.entry
    assignee = _assignee_item(e.assignee, lawyers) if e.assignee else None
    case = _case_item(view.case, lawyers) if view.case else None
    return EntryItem(
        id=e.id,
        defendant=e.defendant,
        contract_no=e.contract_no,
        received_on=e.received_on,
        note=e.note,
        assignee=assignee,
        acknowledged_at=e.acknowledged_at,
        awaiting_receipt=lawyers.awaits_receipt(view),
        assignments=[_assignment_item(a, lawyers) for a in history],
        status=view.status,
        lawyer=case.lawyer if case else None,
        project_site=case.project_site if case else None,
        started_at=case.started_at if case else None,
        generated_at=case.generated_at if case else None,
        overdue=view.overdue,
        linked=any(c.linked_entry == e.id for c in whole.assigned.get(e.id, [])),
        candidates=[_candidate_item(c, whole, lawyers) for c in view.candidates],
        updated_at=e.updated_at,
        updated_by=lawyers.shown(e.updated_by) if e.updated_by else None,
        version=e.version,
    )


def _load() -> RegisterResponse:
    now = time.time()
    view, lawyers = register_store.load_view(now), Lawyers.load()
    history = register_store.assignment_history()
    return RegisterResponse(
        today=cn_date(now),
        entries=[_entry_item(v, view, lawyers, history.get(v.entry.id, [])) for v in view.entries],
        lawyers=[LawyerItem(username=u, name=n) for u, n in lawyers.assignable()],
        unregistered=[_case_item(c, lawyers) for c in unregistered(view)],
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


# 以下除导入比对外都是同步函数：SQLite 与 Excel 读写放到线程池里跑，不卡事件循环


@router.post("/entries", status_code=204, response_model=None)
def add_entry(req: AddRequest, user: User) -> Response:
    with _refusals():
        try:
            register_store.add_entry(req.to_input(), user, req.allow_duplicate, req.case_ref)
        except register_store.DuplicateEntry as exc:
            return _duplicate(exc)
    return Response(status_code=204)


@router.post("/entries/batch", status_code=204, response_model=None)
def add_entries(req: BatchAddRequest, user: User) -> Response:
    """批量登记：全部能保存才保存。"""
    items = [BatchItem(i.to_input(), i.confirmed_duplicates) for i in req.items]
    with _refusals():
        try:
            register_store.add_entries(items, user)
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
        defendant=v.defendant,
        contract_no=v.contract_no,
        received_on=v.received_on,
        note=v.note,
        assignee=v.assignee,
    )


@router.post("/import/preview", response_model=ImportPreview)
async def preview_import(file: UploadFile = File(...)) -> ImportPreview:
    """逐行与已有登记比对，此步不保存。"""
    content = await file.read(_MAX_FILE_BYTES + 1)
    if len(content) > _MAX_FILE_BYTES:
        raise HTTPException(status_code=400, detail="表格文件过大（上限 5MB）")
    filename = file.filename or "起诉登记表"
    try:
        rows = await register_excel.compare_upload(filename, content)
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
                can_add=r.can_add,
                assignee_text=r.assignee_text,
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


@router.post("/export")
def export_entries(req: ExportRequest) -> Response:
    """导出页面上筛选出的登记，按显示的顺序。"""
    rows = register_excel.export_rows(register_store.load_view(), req.ids, Lawyers.load())
    filename = f"起诉登记表_{cn_date(time.time()).isoformat()}.xlsx"
    return Response(
        content=register_excel.to_xlsx(rows),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
    )
