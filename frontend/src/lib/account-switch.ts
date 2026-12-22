// 切回标签页时核对账号（#365）：和页面上的账号比，判断要不要切换，以及换人后的说明
import type { AuthStatus } from './auth-api';

/** none 没变；signed_out 已退出或过期；signed_in 本人在别处重新登录了；switched 换成了别人 */
export type AccountChange = 'none' | 'signed_out' | 'signed_in' | 'switched';

/** caseOwner 是页面上的案件归谁（退出、过期后仍保留），shown 是页面现在的登录状态，current 是刚查到的 */
export function accountChange(
  caseOwner: string | null,
  shown: AuthStatus,
  current: AuthStatus,
): AccountChange {
  if (current.username === shown.username) return 'none';
  if (!current.username) return 'signed_out';
  return caseOwner && caseOwner !== current.username ? 'switched' : 'signed_in';
}

export function switchedNotice(displayName: string | null): string {
  return (
    `这个浏览器已换成「${displayName ?? '另一个账号'}」登录，这个页面上原来的内容已经清空。` +
    '原来账号的案件没有丢，用原来的账号登录后可在「我的案件」里打开。'
  );
}
