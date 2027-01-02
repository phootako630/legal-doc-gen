// 补充材料的接口：提交的内容，以及各种拒绝给律师什么说明、能不能稍后再点。数据全部虚构
import { afterEach, describe, expect, it, vi } from 'vitest';
import { CaseChangedError, CaseGoneError, LoginRequiredError } from './api';
import { canRetryLater, fetchCaseMaterials, rechooseContract, submitSupplement } from './supplement-api';
import type { ParsedFile } from './types';

const RUN = 'a'.repeat(32);
const reply = (status: number, body: unknown = { detail: '虚构的说明' }) => {
  vi.stubGlobal('window', new EventTarget());
  const fetchMock = vi.fn(async () => new Response(status === 204 ? null : JSON.stringify(body), { status }));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
};
const submit = () => submitSupplement(RUN, { version: 3, kept: [], seen: [], added: [] });
const refused = () => submit().catch((e: unknown) => e);

afterEach(() => vi.unstubAllGlobals());

it('提交保留的编号与类型、律师看到的全部编号、新增的材料；新材料的写法同第一次分析', async () => {
  const fetchMock = reply(204);
  const added = {
    filename: '虚构报告.pdf', identified_type: '验收报告', text: '正文', is_scanned: true, page_count: 4,
    pages: [], file_id: 'f'.repeat(32), upload_index: 0,
  } as ParsedFile;
  const kept = [{ id: 'x', identified_type: '合同' as const }];
  await submitSupplement(RUN, { version: 3, kept, seen: ['x', 'y'], added: [added] });
  const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
  expect(url).toBe(`/api/case/${RUN}/supplement`);
  const body = JSON.parse(String(init.body));
  expect(body).toMatchObject({ version: 3, kept, seen: ['x', 'y'] });
  expect(body.added[0]).toMatchObject({ page_count: 4, file_id: 'f'.repeat(32), detected_type: null });
  expect(body.added[0]).not.toHaveProperty('upload_index');
});

it('改选本案合同：交版本与新的选择；没受理的说明与补充材料相同', async () => {
  const fetchMock = reply(204);
  const answer = { choice: 'single' as const, contract: '虚构合同.pdf' };
  await rechooseContract(RUN, 3, answer);
  const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
  expect(url).toBe(`/api/case/${RUN}/contract-choice`);
  expect(JSON.parse(String(init.body))).toEqual({ version: 3, answer });
  const latest = { run_id: RUN, version: 9, status: 'review' };
  reply(409, { detail: '在别处改过', case: latest });
  await expect(rechooseContract(RUN, 3, answer)).rejects.toBeInstanceOf(CaseChangedError);
});

describe('没受理', () => {
  it('409 带上最新的案件', async () => {
    const latest = { run_id: RUN, version: 9, status: 'review' };
    reply(409, { detail: '在别处改过', case: latest });
    const err = await refused();
    expect(err).toBeInstanceOf(CaseChangedError);
    expect((err as CaseChangedError).latest).toEqual(latest);
  });

  it('404、410 案件没有了；401 登录过期', async () => {
    for (const status of [404, 410]) {
      reply(status);
      const err = await refused();
      expect(err).toBeInstanceOf(CaseGoneError);
      expect((err as Error).message).toBe('虚构的说明');
      expect(canRetryLater(err)).toBe(false);
    }
    reply(401);
    expect(await refused()).toBeInstanceOf(LoginRequiredError);
  });

  it('422 写明原因，要先照着改；请求格式不对时也是中文', async () => {
    reply(422, { detail: '原有的材料至少要保留一份' });
    const err = await refused();
    expect((err as Error).message).toBe('原有的材料至少要保留一份');
    expect(canRetryLater(err)).toBe(false);
    reply(422, { detail: [{ loc: ['body'], msg: 'field required' }] });
    expect(((await refused()) as Error).message).toBe('没能重新分析（HTTP 422）');
  });

  it('名额已满、系统更新、断网：稍后再点就行', async () => {
    for (const status of [429, 503]) {
      reply(status);
      const err = await refused();
      expect((err as Error).message).toBe('虚构的说明');
      expect(canRetryLater(err)).toBe(true);
    }
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    const err = await refused();
    expect((err as Error).message).toContain('网络连接失败');
    expect(canRetryLater(err)).toBe(true);
  });
});

it('读取已有的材料：正在分析的也带上最新的案件', async () => {
  const signal = new AbortController().signal;
  reply(200, { version: 1, expires_at: 2, materials: [] });
  expect(await fetchCaseMaterials(RUN, signal)).toEqual({ version: 1, expires_at: 2, materials: [] });
  reply(409, { detail: '正在分析', case: { status: 'analyzing' } });
  await expect(fetchCaseMaterials(RUN, signal)).rejects.toBeInstanceOf(CaseChangedError);
});
