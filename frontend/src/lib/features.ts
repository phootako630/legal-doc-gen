// 功能开关（#246）：前端运行时经 GET /api/features 读取后端配置的开关，不随前端构建写死。
// 审核工作区默认关闭：读不到（网络失败、旧后端没有该接口、登录失效）或值不是 true，一律按关闭处理，
// 审核页与旧版一致（「原件第 N 页」弹窗）。打开开关见上线票 #259。
import { noteServerError } from './error-report';

export interface Features {
  /** 审核工作区：审核页右侧「材料」面板（#243 / #246） */
  reviewWorkspace: boolean;
}

export const FEATURES_OFF: Features = { reviewWorkspace: false };

async function fetchFeatures(): Promise<Response> {
  const res = await fetch('/api/features');
  noteServerError('/api/features', res);
  return res;
}

export async function loadFeatures(
  fetchFn: () => Promise<Response> = fetchFeatures,
): Promise<Features> {
  try {
    const res = await fetchFn();
    if (!res.ok) return FEATURES_OFF;
    const body = (await res.json()) as { review_workspace?: unknown } | null;
    return { reviewWorkspace: body?.review_workspace === true };
  } catch {
    return FEATURES_OFF;
  }
}
