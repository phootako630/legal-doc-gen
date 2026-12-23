// 点「开始分析」：没受理时同一组材料再点用同一个请求编号，材料变了、编号不能再用了才换（数据均为虚构）
import { expect, it, vi } from 'vitest';
import { createAnalysisStarter } from './analysis-starter';
import { RequestKeySpentError, type startAnalysis } from './api';
import type { ParsedFile } from './types';

const FILES = [{ filename: '虚构审批表.pdf' }] as ParsedFile[];

function setup() {
  const send = vi.fn<typeof startAnalysis>().mockResolvedValue('run-1');
  return { send, start: createAnalysisStarter(send), keys: () => send.mock.calls.map((c) => c[2]) };
}

it('没受理：原因原样抛出，稍后直接再点用同一个编号', async () => {
  const t = setup();
  t.send.mockRejectedValueOnce(new Error('已有 2 个案件在分析'));
  await expect(t.start(FILES, true)).rejects.toThrow('已有 2 个案件在分析');
  expect(await t.start(FILES, true)).toBe('run-1');
  const [first, second] = t.keys();
  expect(second).toBe(first);
});

it('材料、联网开关变了：换新编号', async () => {
  const t = setup();
  t.send.mockRejectedValue(new Error('断网'));
  for (const [files, internet] of [[FILES, true], [FILES, false], [[...FILES], false]] as const) {
    await expect(t.start(files as ParsedFile[], internet)).rejects.toThrow('断网');
  }
  expect(new Set(t.keys()).size).toBe(3);
});

it('编号不能再用、或已经受理：下次换新编号', async () => {
  const t = setup();
  t.send.mockRejectedValueOnce(new RequestKeySpentError('接不下去'));
  await expect(t.start(FILES, true)).rejects.toThrow('接不下去');
  await t.start(FILES, true);
  await t.start(FILES, true);
  expect(new Set(t.keys()).size).toBe(3);
});
