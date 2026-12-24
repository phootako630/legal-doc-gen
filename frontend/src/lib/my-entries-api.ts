// 「分给我的起诉要求」API 客户端：登录即可用，后端只返回指派给本人的登记
import type { MyEntries } from './my-entries';
import { request } from './request';

export function fetchMyEntries(): Promise<MyEntries> {
  return request<MyEntries>('/api/my-entries', {}, '读取分给您的起诉要求失败');
}
