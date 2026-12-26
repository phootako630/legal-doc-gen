# /api/auth：登录、退出、当前账号、修改密码、打开与使用邀请 / 重设链接；
# 以及保护其余 /api 接口的登录校验中间件和管理员校验（require_admin）。
#
# 会话令牌放在 HttpOnly + SameSite=Strict 的 Cookie 里：网页脚本读不到，跨站请求也带不上
# （顺带挡住 CSRF）。走 HTTPS 时加 Secure；本地 / IP+HTTP 验证时浏览器会拒收 Secure Cookie，
# 所以按请求实际协议决定（nginx 用 X-Forwarded-Proto 告知）。
# 账号凭管理员的邀请链接开通，没有注册入口（docs/adr/0001）；签发链接等管理员接口在 accounts.py。
# 链接里的令牌和手机号只放在请求体里，不进网址：nginx 与 uvicorn 的访问日志会记网址。
import asyncio
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import config
from app.services import account_links, auth_store, run_log
from app.services.login_guard import guard
from app.services.rate_limit import SlidingWindowLimiter

router = APIRouter()

COOKIE_NAME = "session"
# 未登录也能访问的接口：登录本身、查询登录状态（前端据此决定显示登录页）、退出、打开与使用链接
_PUBLIC_PATHS = {
    "/api/auth/login",
    "/api/auth/me",
    "/api/auth/logout",
    "/api/auth/link",
    "/api/auth/link/redeem",
}
# 前端凭这个响应头区分「需要登录」与其他 401（如登录时密码错误）
LOGIN_REQUIRED_HEADER = "X-Login-Required"
# 前端每个请求带上页面所属的内部账号名。登录状态全浏览器共用：在另一个标签页换人登录后，这个标签页的请求会以
# 新账号的身份发出，凭它认出来并拒绝，新上传的材料才不会归到别人名下（#365）。旧页面不带，不核对
PAGE_ACCOUNT_HEADER = "X-Page-Account"
ACCOUNT_CHANGED_HEADER = "X-Account-Changed"

link_limiter = SlidingWindowLimiter(limit=config.ACCOUNT_LINK_RATE_PER_MIN, window_s=60)


def client_ip(request: Request) -> str:
    """后端不对外，只经 nginx 访问：nginx 写的 X-Real-IP 可信；本地开发退回直连地址。"""
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "-")


def _is_https(request: Request) -> bool:
    # X-Forwarded-Proto（nginx 告知的真实协议）优先；本地 / 直连时回退到 scope["scheme"]，
    # 不读 request.url.scheme：request.url 由 starlette 用不可信的 Host 头重建，
    # 本函数一律不碰（#445 同源收敛，与中间件改用 scope["path"] 同因）。
    proto = request.headers.get("x-forwarded-proto") or request.scope["scheme"]
    return proto.lower() == "https"


def _set_cookie(response: Response, request: Request, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=config.SESSION_DAYS * 86400,
        httponly=True,
        secure=_is_https(request),
        samesite="strict",
        path="/",
    )


async def auth_middleware(request: Request, call_next):
    """未登录访问受保护的 /api 接口一律 401；已登录把账号放进 request.state.user。"""
    request.state.user = None
    if not config.AUTH_ENABLED:
        return await call_next(request)
    token = request.cookies.get(COOKIE_NAME)
    if token:
        request.state.user = await asyncio.to_thread(auth_store.session_user, token)
    # 运行日志带上账号名（本请求及其启动的后台分析）
    run_log.set_user(request.state.user)
    # 用路由分发真正依据的 scope["path"]，不用 request.url.path：后者由 starlette 用不可信的
    # Host 头重建 URL 后解析，Host 含 ? / # 时会被污染、不再以 /api/ 开头（CVE-2026-48710），
    # 导致本该拦截的请求被误放行，而路由仍按 scope["path"] 命中接口。
    path = request.scope["path"]
    if path.startswith("/api/") and path not in _PUBLIC_PATHS and request.state.user is None:
        return JSONResponse(
            {"detail": "请先登录"}, status_code=401, headers={LOGIN_REQUIRED_HEADER: "1"}
        )
    page_account = request.headers.get(PAGE_ACCOUNT_HEADER)
    if (
        page_account is not None
        and path not in _PUBLIC_PATHS
        and page_account != request.state.user
    ):
        return JSONResponse(
            {"detail": "这个浏览器已换成别的账号登录，本次操作没有执行"},
            status_code=401,
            headers={ACCOUNT_CHANGED_HEADER: "1"},
        )
    return await call_next(request)


def current_user(request: Request) -> str | None:
    """当前登录账号（内部账号名）；未开启登录时为 None。"""
    return getattr(request.state, "user", None)


def require_admin(request: Request) -> None:
    """只放行管理员。未开启登录（本地开发）时没有账号，按管理员处理。

    每次请求都现查角色：被取消管理员后，已打开的页面也立刻不能再操作。
    """
    if not config.AUTH_ENABLED:
        return
    username = current_user(request)
    user = auth_store.get_user(username) if username else None
    if user is None or not user.is_admin:
        raise HTTPException(status_code=403, detail=str(auth_store.NotAdmin()))


class LoginRequest(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class MeResponse(BaseModel):
    auth_enabled: bool
    username: str | None
    # 界面上显示的名字：真实姓名，老账号没补姓名时是原账号名
    display_name: str | None
    role: Literal["lawyer", "admin"] | None


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class LinkRequest(BaseModel):
    token: str = Field(max_length=128)


class LinkResponse(BaseModel):
    kind: Literal["invite", "reset"]
    display_name: str
    # 开通 / 重设后用来登录的名字：手机号；没有手机号的老账号是原账号名
    login_name: str


class RedeemRequest(LinkRequest):
    password: str = Field(max_length=256)
    # 开通时须勾选「已知晓」数据存放说明；重设密码不需要
    notice_accepted: bool = False


def _me(username: str | None) -> MeResponse:
    if not config.AUTH_ENABLED:  # 本地开发：没有账号，按管理员处理
        return MeResponse(
            auth_enabled=False, username=None, display_name=None, role=auth_store.ROLE_ADMIN
        )
    user = auth_store.get_user(username) if username else None
    if user is None:
        return MeResponse(auth_enabled=True, username=None, display_name=None, role=None)
    return MeResponse(
        auth_enabled=True, username=user.username, display_name=user.shown_name, role=user.role
    )


# 以下接口用同步函数：scrypt 校验要几十毫秒，FastAPI 会放到线程池里跑，不卡事件循环


@router.post("/auth/login", response_model=MeResponse)
def login(req: LoginRequest, request: Request, response: Response) -> MeResponse:
    if not config.AUTH_ENABLED:
        return _me(None)
    username, guard_key = auth_store.resolve_login(req.username.strip())
    ip = client_ip(request)
    wait = guard.locked_seconds(ip, guard_key)
    if wait:
        minutes = (wait + 59) // 60
        raise HTTPException(status_code=429, detail=f"输错次数过多，请 {minutes} 分钟后再试")
    # 账号不存在也照样校验一次（传空账号名）：耗时与提示都和密码错误一样，看不出账号是否存在
    verified_hash = auth_store.check_password(username or "", req.password)
    try:
        if username is None or verified_hash is None:
            raise auth_store.AuthError
        session = auth_store.create_session(username, verified_hash)
    except auth_store.AuthError as exc:  # 含校验通过后账号刚被停用、密码刚被重设
        guard.record_failure(ip, guard_key)
        raise HTTPException(status_code=401, detail="账号或密码不正确") from exc
    guard.record_success(ip, guard_key)
    _set_cookie(response, request, session)
    return _me(username)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response) -> None:
    auth_store.delete_session(request.cookies.get(COOKIE_NAME))
    response.delete_cookie(COOKIE_NAME, path="/")


@router.get("/auth/me", response_model=MeResponse)
def me(request: Request) -> MeResponse:
    return _me(request.state.user)


def _limit_link_requests(request: Request) -> None:
    if not link_limiter.allow(client_ip(request)):
        raise HTTPException(status_code=429, detail="操作过于频繁，请一分钟后再试")


@router.post(
    "/auth/link", response_model=LinkResponse, dependencies=[Depends(_limit_link_requests)]
)
def open_link(req: LinkRequest) -> LinkResponse:
    """打开邀请 / 重设链接：返回给律师核对的姓名和登录名。不算使用，可以反复打开。"""
    try:
        target = account_links.describe(req.token)
    except account_links.LinkUnusable as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    return LinkResponse(
        kind=target.kind, display_name=target.display_name, login_name=target.login_name
    )


@router.post(
    "/auth/link/redeem", response_model=MeResponse, dependencies=[Depends(_limit_link_requests)]
)
def redeem_link(req: RedeemRequest, request: Request, response: Response) -> MeResponse:
    """设密码并用掉链接，成功后直接登录。410 = 链接不能用了；400 = 改一下可以再提交。"""
    try:
        done = account_links.redeem(
            req.token, req.password, notice_accepted=req.notice_accepted
        )
        session = auth_store.create_session(done.username, done.password_hash)
    except auth_store.StaleCredentials as exc:  # 链接刚用掉，账号就被停用、或密码又被换掉了
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except account_links.LinkUnusable as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except auth_store.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # 之前连续输错被锁的律师，重设后本人已换好密码，在哪台设备上都不必再等
    guard.clear_account(done.username)
    _set_cookie(response, request, session)
    return _me(done.username)


@router.post("/auth/change-password", status_code=204)
def change_password(req: ChangePasswordRequest, request: Request) -> None:
    username = current_user(request)
    if username is None:  # 未开启登录时没有账号可改
        raise HTTPException(status_code=400, detail="当前未启用登录，无需修改密码")
    ip = client_ip(request)
    wait = guard.locked_seconds(ip, username)
    if wait:
        minutes = (wait + 59) // 60
        raise HTTPException(status_code=429, detail=f"输错次数过多，请 {minutes} 分钟后再试")
    verified_hash = auth_store.check_password(username, req.old_password)
    if verified_hash is None:
        guard.record_failure(ip, username)
        raise HTTPException(status_code=400, detail="当前密码不正确")
    if req.new_password == req.old_password:
        raise HTTPException(status_code=400, detail="新密码不能与当前密码相同")
    try:
        # 当前这台电脑保持登录，其他地方登录的会话全部失效
        auth_store.set_password(
            username,
            req.new_password,
            keep_token=request.cookies.get(COOKIE_NAME),
            verified_hash=verified_hash,
        )
    except auth_store.StaleCredentials as exc:
        raise HTTPException(status_code=400, detail="当前密码不正确") from exc
    except auth_store.AuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    guard.record_success(ip, username)
