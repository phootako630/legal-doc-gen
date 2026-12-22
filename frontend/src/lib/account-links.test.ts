// 邀请 / 重设链接：拼链接、从网址读令牌、解析粘贴的名单、密码检查；打开与使用链接时的错误分类（数据均为虚构）
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  buildAccountLink,
  formatTime,
  newPasswordProblem,
  parsePeople,
  readAccountLinkToken,
} from './account-links';
import { LinkUnusableError, openAccountLink, redeemAccountLink } from './auth-api';

const TOKEN = 'Ab_-9'.repeat(8);

afterEach(() => vi.unstubAllGlobals());

describe('链接里的令牌', () => {
  it('令牌只在 # 之后，拼好的链接能原样读回', () => {
    for (const kind of ['invite', 'reset'] as const) {
      const url = new URL(buildAccountLink(kind, TOKEN, 'https://example.com'));
      expect(url.pathname + url.search).toBe('/');
      expect(readAccountLinkToken(url.hash)).toBe(TOKEN);
    }
  });

  it('末尾误粘的标点和汉字不算令牌；普通网址没有令牌', () => {
    expect(readAccountLinkToken(`#invite=${TOKEN}，请点开`)).toBe(TOKEN);
    expect(readAccountLinkToken('')).toBeNull();
    expect(readAccountLinkToken('#other=abc')).toBeNull();
    expect(readAccountLinkToken('#invite=')).toBeNull();
  });

  it('查询与使用都把令牌放请求体，不进网址', async () => {
    const urls: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        urls.push(url);
        expect(JSON.parse(String(init?.body)).token).toBe(TOKEN);
        return new Response('{}');
      }),
    );
    await openAccountLink(TOKEN);
    await redeemAccountLink(TOKEN, 'correct-horse-1', true);
    expect(urls).toEqual(['/api/auth/link', '/api/auth/link/redeem']);
  });

  it('410 是链接不能用了，其他错误可以改了再提交', async () => {
    const reply = (status: number, detail: string) =>
      vi.stubGlobal('fetch', async () => new Response(JSON.stringify({ detail }), { status }));
    reply(410, '这个链接已过期，请联系管理员重新发送');
    const gone = await openAccountLink(TOKEN).catch((e: unknown) => e);
    expect(gone).toBeInstanceOf(LinkUnusableError);
    expect((gone as Error).message).toContain('已过期');
    reply(400, '密码至少 10 位');
    const bad = await redeemAccountLink(TOKEN, 'x', true).catch((e: unknown) => e);
    expect(bad).not.toBeInstanceOf(LinkUnusableError);
    expect((bad as Error).message).toBe('密码至少 10 位');
  });
});

describe('粘贴多人名单', () => {
  it.each([
    ['虚构甲 13800001234', '虚构甲', '13800001234'],
    ['虚构甲\t138 0000 1234', '虚构甲', '138 0000 1234'],
    ['虚构甲，+86 138-0000-1234', '虚构甲', '+86 138-0000-1234'],
    ['13800001234 虚构甲', '虚构甲', '13800001234'],
    ['虚构甲13800001234', '虚构甲', '13800001234'],
    ['虚构甲：１３８００００１２３４', '虚构甲', '13800001234'],
    ['Li Si, 13800001234', 'Li Si', '13800001234'],
    // 位数不对的原样交给后端指出，不从里面截一段冒充手机号
    ['虚构甲 138000012345', '虚构甲', '138000012345'],
    ['虚构甲 1380000', '虚构甲', '1380000'],
    ['虚构甲', '虚构甲', ''],
  ])('%s', (line, name, phone) => {
    expect(parsePeople(line)).toEqual([{ display_name: name, phone }]);
  });

  it('每行一位，忽略空行', () => {
    const people = parsePeople('虚构甲 13800001234\r\n\n  虚构乙 13800005678 \n');
    expect(people.map((p) => p.display_name)).toEqual(['虚构甲', '虚构乙']);
  });
});

it('新密码的问题', () => {
  expect(newPasswordProblem('short', 'short')).toContain('至少 10 位');
  expect(newPasswordProblem('correct-horse-1', 'correct-horse-2')).toContain('不一致');
  expect(newPasswordProblem('correct-horse-1', 'correct-horse-1')).toBeNull();
});

it('时间按北京时间显示', () => {
  expect(formatTime(Date.UTC(2026, 11, 22, 16, 5) / 1000)).toBe('2026年12月23日 00:05');
});
