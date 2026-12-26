// 页面数据接口共用的请求：带上页面所属账号，登录失效与服务器错误照常上报，失败时抛出中文原因
import { noteServerError } from './error-report';
import { apiFetch, noteLoginRequired } from './page-account';

/** 后端拒绝的请求；body 是响应内容、status 是状态码，供调用方分辨具体原因 */
export class RequestError extends Error {
  constructor(
    message: string,
    readonly body: unknown,
    readonly status?: number,
  ) {
    super(message);
  }
}

/** 发请求，不成功就抛错 */
export async function send(url: string, opts: RequestInit, fallback: string): Promise<Response> {
  let res: Response;
  try {
    res = await apiFetch(url, opts);
  } catch {
    throw new Error('网络连接失败，请检查网络设置后重试');
  }
  noteLoginRequired(res);
  noteServerError(url, res);
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = body?.detail;
    throw new RequestError(
      typeof detail === 'string' ? detail : `${fallback}（HTTP ${res.status}）`,
      body,
      res.status,
    );
  }
  return res;
}

export async function request<T>(url: string, opts: RequestInit, fallback: string): Promise<T> {
  return (await send(url, opts, fallback)).json() as Promise<T>;
}

export function jsonBody(body: unknown, method = 'POST'): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
}

export const messageOf = (err: unknown) =>
  err instanceof Error ? err.message : '操作失败，请重试';

/** 操作失败、随后重新读取也失败：两个原因各占一行；原因相同（如断网）只写一次 */
export const joinReasons = (action: string | null, reload: string) =>
  action && action !== reload ? `${action}\n${reload}` : reload;
