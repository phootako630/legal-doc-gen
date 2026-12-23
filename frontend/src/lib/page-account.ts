// 这个页面属于哪个账号，以及所有后端请求共用的 fetch。
// 登录状态全浏览器共用：在另一个标签页换人登录后，这个标签页发出的请求会以新账号的身份执行。
// 所以每个请求带上页面所属的账号，后端发现对不上就拒绝（#365），新材料不会归到别人名下。

/** 任一接口返回「需要登录」时广播，useAuth 收到后切回登录页 */
export const LOGIN_REQUIRED_EVENT = 'auth:login-required';
/** 后端发现浏览器已换成别的账号时广播，useAuth 收到后重新核对 */
export const ACCOUNT_CHANGED_EVENT = 'auth:account-changed';

let account: string | null = null;

/** 登录状态变化时由 useAuth 立即更新；没登录、未开启登录为 null */
export function setPageAccount(username: string | null): void {
  account = username;
}

export function pageAccount(): string | null {
  return account;
}

/** 带上页面所属账号的 fetch。内部账号名只含字母、数字和 _ . -，可以直接放进请求头 */
export function apiFetch(url: string, init?: RequestInit): Promise<Response> {
  if (account === null) return fetch(url, init);
  const headers = new Headers(init?.headers);
  headers.set('X-Page-Account', account);
  return fetch(url, { ...init, headers });
}

/**
 * 检查响应是否表示登录已失效（会话过期、被管理员停用、在别处改了密码）或浏览器已换账号。
 * 只认后端中间件带的响应头：登录时密码错误同样是 401，但不该当成登录过期。
 */
export function noteLoginRequired(res: Response): void {
  if (res.status !== 401) return;
  if (res.headers.get('X-Login-Required')) window.dispatchEvent(new Event(LOGIN_REQUIRED_EVENT));
  if (res.headers.get('X-Account-Changed')) window.dispatchEvent(new Event(ACCOUNT_CHANGED_EVENT));
}
