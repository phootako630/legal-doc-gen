# /api/auth/accounts：「账号管理」页的接口，全部只给管理员用（路由级 require_admin）。
#
# 邀请律师、作废 / 重新生成邀请、发重设链接、停用 / 启用、改姓名和手机号、指定 / 取消管理员。
# 只返回姓名、手机号、状态、角色、最近登录时间，不涉及任何案件。
# 账号名、手机号和令牌都放请求体，不放网址（访问日志会记网址）。
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.routers.auth import current_user, require_admin
from app.services import account_links, auth_store

router = APIRouter(prefix="/auth/accounts", dependencies=[Depends(require_admin)])

MAX_INVITES_PER_REQUEST = 50  # 前端 lib/account-links.ts 的同名常量与此一致


class AccountItem(BaseModel):
    username: str
    display_name: str | None
    phone: str | None
    role: Literal["lawyer", "admin"]
    active: bool
    last_login_at: float | None


class InviteItem(BaseModel):
    id: str
    display_name: str
    phone: str
    expires_at: float
    expired: bool


class AccountsResponse(BaseModel):
    accounts: list[AccountItem]
    invites: list[InviteItem]


class Person(BaseModel):
    display_name: str = Field(max_length=100)
    phone: str = Field(max_length=40)


class InviteRequest(BaseModel):
    people: list[Person] = Field(max_length=MAX_INVITES_PER_REQUEST)


class IssuedLinkResponse(BaseModel):
    """token 只在这里返回一次，前端拼成链接给管理员复制。"""

    id: str
    kind: Literal["invite", "reset"]
    display_name: str
    token: str
    expires_at: float


class InviteIdRequest(BaseModel):
    id: str = Field(max_length=32)


class AccountRequest(BaseModel):
    username: str = Field(max_length=64)


class ProfileRequest(AccountRequest, Person):
    pass


class ActiveRequest(AccountRequest):
    active: bool


class RoleRequest(AccountRequest):
    role: Literal["lawyer", "admin"]


def _refused(exc: auth_store.AuthError) -> HTTPException:
    """NotAdmin：请求通过角色校验后、写入前操作人刚被停用或取消管理员，与 require_admin 的结果一致。"""
    status = 403 if isinstance(exc, auth_store.NotAdmin) else 400
    return HTTPException(status_code=status, detail=str(exc))


def _issued(link: account_links.IssuedLink) -> IssuedLinkResponse:
    return IssuedLinkResponse(**vars(link))


# 同步函数：SQLite 读写放到线程池里跑，不卡事件循环


@router.get("", response_model=AccountsResponse)
def list_accounts() -> AccountsResponse:
    accounts = [
        AccountItem(
            username=u.username,
            display_name=u.display_name,
            phone=u.phone,
            role=u.role,
            active=u.active,
            last_login_at=u.last_login_at,
        )
        for u in auth_store.list_users()
    ]
    invites = [
        InviteItem(
            id=link.id,
            display_name=link.display_name or "",
            phone=link.phone or "",
            expires_at=link.expires_at,
            expired=link.expired,
        )
        for link in account_links.open_invites()
    ]
    return AccountsResponse(accounts=accounts, invites=invites)


@router.post("/invites", response_model=list[IssuedLinkResponse])
def create_invites(
    req: InviteRequest, user: str | None = Depends(current_user)
) -> list[IssuedLinkResponse]:
    """一人一条邀请链接；有一位填得不对就全部不生成，逐位说明原因。"""
    try:
        links = account_links.issue_invites([(p.display_name, p.phone) for p in req.people], user)
    except auth_store.AuthError as exc:
        raise _refused(exc) from exc
    return [_issued(link) for link in links]


@router.post("/invites/renew", response_model=IssuedLinkResponse)
def renew_invite(
    req: InviteIdRequest, user: str | None = Depends(current_user)
) -> IssuedLinkResponse:
    try:
        return _issued(account_links.renew_invite(req.id, user))
    except auth_store.AuthError as exc:
        raise _refused(exc) from exc


@router.post("/invites/revoke", status_code=204)
def revoke_invite(req: InviteIdRequest, user: str | None = Depends(current_user)) -> None:
    try:
        account_links.revoke_invite(req.id, user)
    except auth_store.AuthError as exc:
        raise _refused(exc) from exc


@router.post("/reset-link", response_model=IssuedLinkResponse)
def create_reset_link(
    req: AccountRequest, user: str | None = Depends(current_user)
) -> IssuedLinkResponse:
    try:
        return _issued(account_links.issue_reset(req.username, user))
    except auth_store.AuthError as exc:
        raise _refused(exc) from exc


@router.post("/profile", status_code=204)
def set_profile(req: ProfileRequest, user: str | None = Depends(current_user)) -> None:
    try:
        auth_store.set_profile(req.username, req.display_name, req.phone, user)
    except auth_store.AuthError as exc:
        raise _refused(exc) from exc


@router.post("/active", status_code=204)
def set_active(req: ActiveRequest, user: str | None = Depends(current_user)) -> None:
    try:
        auth_store.set_active(req.username, req.active, user)
    except auth_store.AuthError as exc:
        raise _refused(exc) from exc


@router.post("/role", status_code=204)
def set_role(req: RoleRequest, user: str | None = Depends(current_user)) -> None:
    try:
        auth_store.set_role(req.username, req.role, user)
    except auth_store.AuthError as exc:
        raise _refused(exc) from exc
