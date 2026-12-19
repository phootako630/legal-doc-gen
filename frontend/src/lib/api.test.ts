// 后端 API 客户端：请求体带上后端要的字段。数据全部虚构
import { afterEach, describe, expect, it, vi } from 'vitest';
import { analyzeCase } from './api';
import type { ParsedFile } from './types';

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
