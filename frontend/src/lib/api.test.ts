// 后端 API 客户端：请求体带上后端要的字段。数据全部虚构
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  CaseChangedError,
  LoginRequiredError,
  RequestKeySpentError,
  generateComplaint,
  reanalyzeCase,
  saveCaseEdits,
  startAnalysis,
} from './api';
import type { ExtractedFields, ParsedFile } from './types';

afterEach(() => vi.unstubAllGlobals());

describe('startAnalysis', () => {
  it('分析请求带上每份材料的总页数：缺了后端记成 0，材料面板按页数核对的跳页一律跳不了', async () => {
    const fetchMock = vi.fn(async () => new Response('{"run_id":"run-1"}'));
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

    expect(await startAnalysis([file], 'key-page-count-01')).toBe('run-1');

    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe('/api/analyze/start');
    const body = JSON.parse(String(init.body)) as { files: { page_count: number }[] };
    expect(body.files.map((f) => f.page_count)).toEqual([12]);
  });

  it('分析请求带回「标题写明是移交清单」：后端据此不提醒「另有类型不明的材料」；旧数据没有的按不是', async () => {
    const fetchMock = vi.fn(async () => new Response('{"run_id":"run-1"}'));
    vi.stubGlobal('fetch', fetchMock);
    const file: ParsedFile = {
      filename: '虚构梧桐项目移交单.pdf',
      identified_type: '未知',
      text: '',
      is_scanned: true,
      page_count: 1,
      pages: [],
    };

    await startAnalysis([{ ...file, is_handover_list: true }, file], 'key-handover-01');

    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    const body = JSON.parse(String(init.body)) as { files: { is_handover_list: boolean }[] };
    expect(body.files.map((f) => f.is_handover_list)).toEqual([true, false]);
  });

  it('没受理：说明原因；登录过期、编号不能再用的分得开', async () => {
    const refuse = async (status: number) => {
      vi.stubGlobal('window', new EventTarget());
      const body = JSON.stringify({ detail: '虚构的原因' });
      vi.stubGlobal('fetch', vi.fn(async () => new Response(body, { status })));
      return startAnalysis([], 'key-refused-01').catch((e: unknown) => e);
    };
    for (const status of [429, 503]) {
      const err = await refuse(status);
      expect(err).toEqual(new Error('虚构的原因'));
      expect(err).not.toBeInstanceOf(RequestKeySpentError);
    }
    expect(await refuse(401)).toBeInstanceOf(LoginRequiredError);
    expect(await refuse(409)).toBeInstanceOf(RequestKeySpentError);
    expect(await refuse(422)).toBeInstanceOf(RequestKeySpentError);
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

  it('重新分析：受理了、已经在分析都不用再管；已分析完的给出最新内容；不能的说明原因', async () => {
    const again = () => reanalyzeCase('a'.repeat(32));
    vi.stubGlobal('fetch', vi.fn(async () => new Response(null, { status: 204 })));
    expect(await again()).toBeNull();
    reply(409, { detail: '已在分析', case: { status: 'analyzing' } });
    expect(await again()).toBeNull();
    reply(409, { detail: '已分析完', case: { status: 'review' } });
    expect(await again()).toEqual({ status: 'review' });
    reply(422);
    await expect(again()).rejects.toThrow('虚构的说明');
  });

  it('生成时别处改过：抛出最新内容', async () => {
    reply(409, { detail: '别处改过', case: { version: 5 } });
    const err = await generateComplaint({} as ExtractedFields, 'a'.repeat(32), 1).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(CaseChangedError);
    expect((err as CaseChangedError).latest.version).toBe(5);
  });

  it('生成成功：带上【待补充】是哪些字段；旧后端没有时为空', async () => {
    const generated = { complaint_text: '民事起诉状', paragraphs: [], docx_base64: 'UEsDBA==' };
    const missing_fields = [{ key: 'addressee', src: '请律师填写「管辖法院（辖区）」' }];
    reply(200, { ...generated, missing_fields });
    const generate = () => generateComplaint({} as ExtractedFields, 'a'.repeat(32), 1);
    expect((await generate()).missingFields).toEqual(missing_fields);
    reply(200, generated);
    expect((await generate()).missingFields).toBeUndefined();
  });
});
