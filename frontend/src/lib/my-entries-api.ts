// 「分给我的起诉要求」API 客户端：登录即可用，后端只返回指派给本人的登记
import type { MyEntries } from './my-entries';
import { request, send } from './request';

export function fetchMyEntries(): Promise<MyEntries> {
  return request<MyEntries>('/api/my-entries', {}, '读取分给您的起诉要求失败');
}

/** 确认收到一条；已改派或删除的，后端拒绝并说明 */
export async function acknowledgeEntry(id: string): Promise<void> {
  await send(`/api/my-entries/${encodeURIComponent(id)}/receipt`, { method: 'POST' }, '确认收到失败');
}
