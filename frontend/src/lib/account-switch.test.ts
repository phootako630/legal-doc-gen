// 两个标签页登录不同账号（#365）：切回时判断换没换人；请求带上页面所属账号（账号均为虚构）
import { afterEach, expect, it, vi } from 'vitest';
import { accountChange } from './account-switch';
import type { AuthStatus } from './auth-api';
import { ACCOUNT_CHANGED_EVENT, apiFetch, noteLoginRequired, setPageAccount } from './page-account';

const user = (username: string | null, display = username): AuthStatus => ({
  auth_enabled: true,
  username,
  display_name: display,
  role: username ? 'lawyer' : null,
});

afterEach(() => {
  setPageAccount(null);
  vi.unstubAllGlobals();
});

it('同一账号不受影响，换了人才清空', () => {
  expect(accountChange('jia', user('jia'), user('jia', '改过姓名'))).toBe('none');
  expect(accountChange('jia', user('jia'), user('yi'))).toBe('switched');
  expect(accountChange('jia', user('jia'), user(null))).toBe('signed_out');
});

it('停在登录页时：本人在别处登录了直接进入，换成别人登录则清空', () => {
  expect(accountChange('jia', user(null), user(null))).toBe('none');
  expect(accountChange('jia', user(null), user('jia'))).toBe('signed_in');
  expect(accountChange('jia', user(null), user('yi'))).toBe('switched');
  expect(accountChange(null, user(null), user('yi'))).toBe('signed_in'); // 页面上还没有任何人的内容
});

it('请求带上页面所属账号，原有的请求头不丢；没登录时不带', async () => {
  const fetchMock = vi.fn<typeof fetch>(async () => new Response('{}'));
  vi.stubGlobal('fetch', fetchMock);
  await apiFetch('/api/cases');
  expect(fetchMock.mock.calls[0][1]).toBeUndefined();
  setPageAccount('jia');
  await apiFetch('/api/analyze', { method: 'POST', headers: { 'Idempotency-Key': 'k' } });
  const init = fetchMock.mock.calls[1][1];
  const headers = new Headers(init?.headers);
  expect([init?.method, headers.get('X-Page-Account'), headers.get('Idempotency-Key')]).toEqual([
    'POST',
    'jia',
    'k',
  ]);
});

it('后端说浏览器已换账号：广播出去重新核对', () => {
  const target = new EventTarget();
  vi.stubGlobal('window', target);
  const heard = vi.fn();
  target.addEventListener(ACCOUNT_CHANGED_EVENT, heard);
  noteLoginRequired(new Response('{}', { status: 401 })); // 登录时密码错误
  expect(heard).not.toHaveBeenCalled();
  noteLoginRequired(new Response('{}', { status: 401, headers: { 'X-Account-Changed': '1' } }));
  expect(heard).toHaveBeenCalledOnce();
});
