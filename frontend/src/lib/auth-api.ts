// 登录 API 客户端：查询登录状态、登录、退出、修改密码、打开与使用邀请 / 重设链接；以及「登录已失效」的全局通知
//
// 会话令牌在 HttpOnly Cookie 里，前端读不到也不需要读；同源请求浏览器会自动带上。

import { noteServerError } from './error-report';

const BASE = '/api/auth';

/** 任一接口返回「需要登录」时广播此事件，useAuth 收到后切回登录页 */
export const LOGIN_REQUIRED_EVENT = 'auth:login-required';

/**
 * 检查响应是否表示登录已失效（会话过期、被管理员停用、在别处改了密码）。
 * 只认后端中间件带的 X-Login-Required 头：登录时密码错误同样是 401，但不该当成登录过期。
 */
export function noteLoginRequired(res: Response): void {
  if (res.status === 401 && res.headers.get('X-Login-Required')) {
    window.dispatchEvent(new Event(LOGIN_REQUIRED_EVENT));
  }
}

export type Role = 'lawyer' | 'admin';

export interface AuthStatus {
  auth_enabled: boolean;
  /** 内部账号名：只用来判断是否登录、是不是同一个账号，界面显示用 display_name */
  username: string | null;
  /** 真实姓名；没补姓名的老账号是原账号名 */
  display_name: string | null;
  /** 未登录为 null；后端未开启登录（本地开发）时是 admin */
  role: Role | null;
}

/** 链接无效、已用过、已作废或已过期：重试没有用，只能请管理员重新发 */
export class LinkUnusableError extends Error {}

export interface AccountLinkInfo {
  kind: 'invite' | 'reset';
  display_name: string;
  /** 以后用来登录的名字：手机号；没有手机号的老账号是原账号名 */
  login_name: string;
}

export async function post(path: string, body?: unknown): Promise<Response> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method: 'POST',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error('网络连接失败，请检查网络设置后重试');
  }
  noteServerError(`${BASE}${path}`, res);
  return res;
}

export async function errorOf(res: Response, fallback: string): Promise<Error> {
  try {
    const detail = ((await res.json()) as { detail?: unknown }).detail;
    if (typeof detail === 'string') return new Error(detail);
  } catch {
    // 忽略 JSON 解析失败
  }
  return new Error(`${fallback}（HTTP ${res.status}）`);
}

export async function fetchAuthStatus(): Promise<AuthStatus> {
  let res: Response;
  try {
    res = await fetch(`${BASE}/me`);
  } catch {
    throw new Error('网络连接失败，请检查网络设置后重试');
  }
  noteServerError(`${BASE}/me`, res);
  if (!res.ok) throw await errorOf(res, '读取登录状态失败');
  return res.json() as Promise<AuthStatus>;
}

export async function login(username: string, password: string): Promise<AuthStatus> {
  const res = await post('/login', { username, password });
  if (!res.ok) throw await errorOf(res, '登录失败');
  return res.json() as Promise<AuthStatus>;
}

export async function logout(): Promise<void> {
  // 退出失败也照样回登录页：最坏情况是服务器上的会话到期后自然失效
  try {
    await post('/logout');
  } catch {
    // 忽略
  }
}

export async function changePassword(oldPassword: string, newPassword: string): Promise<void> {
  const res = await post('/change-password', {
    old_password: oldPassword,
    new_password: newPassword,
  });
  noteLoginRequired(res);
  if (!res.ok) throw await errorOf(res, '修改密码失败');
}

/** 打开邀请 / 重设链接，查它是发给谁的；不算使用。令牌放请求体，不进网址和访问日志 */
export async function openAccountLink(token: string): Promise<AccountLinkInfo> {
  const res = await post('/link', { token });
  if (!res.ok) throw await linkErrorOf(res, '打开链接失败');
  return res.json() as Promise<AccountLinkInfo>;
}

/** 设好密码、用掉链接；成功后就是登录状态 */
export async function redeemAccountLink(
  token: string,
  password: string,
  noticeAccepted: boolean,
): Promise<AuthStatus> {
  const res = await post('/link/redeem', { token, password, notice_accepted: noticeAccepted });
  if (!res.ok) throw await linkErrorOf(res, '设置密码失败');
  return res.json() as Promise<AuthStatus>;
}

async function linkErrorOf(res: Response, fallback: string): Promise<Error> {
  const err = await errorOf(res, fallback);
  return res.status === 410 ? new LinkUnusableError(err.message) : err;
}
