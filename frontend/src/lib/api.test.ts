// 后端 API 客户端：请求体带上后端要的字段。数据全部虚构
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CaseChangedError, analyzeCase, generateComplaint, saveCaseEdits } from './api';
import type { ExtractedFields, ParsedFile } from './types';

afterEach(() => vi.unstubAllGlobals());

describe('analyzeCase', () => {
  it('分析请求带上每份材料的总页数：缺了后端记成 0，材料面板按页数核对的跳页一律跳不了', async () => {
    const fetchMock = vi.fn(async () => new Response('{}', { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    const file: ParsedFile = {
      filename: '虚构梧桐项目安装合同.pdf',
      identified_type: '合同',
      text: '',
      is_scanned: true,
      page_count: 12,
      pages: [],
      file_id: 'f'.repeat(32),
    };

    await analyzeCase([file], true, 'key-page-count-01');

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('/api/analyze');
    const body = JSON.parse(String(init.body)) as { files: { page_count: number }[] };
    expect(body.files.map((f) => f.page_count)).toEqual([12]);
  });
});

describe('案件提交被拒绝', () => {
  const reply = (status: number, body: object = { detail: '虚构的说明' }) =>
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(JSON.stringify(body), { status })),
    );
  const save = () => saveCaseEdits('a'.repeat(32), 1, { contract_no: '虚构-改' });

  it('保存结果：存上、别处改过、已到期、登录过期、其他失败分得开', async () => {
    reply(200, { version: 2 });
    expect(await save()).toEqual({ type: 'saved', version: 2 });
    const latest = { run_id: 'a'.repeat(32), version: 5 };
    reply(409, { detail: '别处改过', case: latest });
    expect(await save()).toEqual({ type: 'conflict', latest });
    const others = { 410: 'expired', 404: 'expired', 401: 'login', 503: 'failed', 422: 'failed' };
    for (const [status, type] of Object.entries(others)) {
      reply(Number(status));
      expect(await save()).toEqual({ type });
    }
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    expect(await save()).toEqual({ type: 'failed' });
  });

  it('生成时别处改过：抛出最新内容', async () => {
    reply(409, { detail: '别处改过', case: { version: 5 } });
    const err = await generateComplaint({} as ExtractedFields, 'a'.repeat(32), 1).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(CaseChangedError);
    expect((err as CaseChangedError).latest.version).toBe(5);
  });
});
