// 等分析结束：还没受理的先发起、只记着请求编号的凭编号接回；轮询时一次查询失败继续等、跑完取案件、离开页面后停下（数据均为虚构）
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { POLL_MS, waitForCase, type AnalysisSource } from './analysis-source';
import { fetchAnalyzeResult, fetchCase, fetchCaseProgress } from './api';
import type { CaseState, LlmProgress } from './types';

vi.mock('./api', () => ({
  fetchAnalyzeResult: vi.fn(),
  fetchCase: vi.fn(),
  fetchCaseProgress: vi.fn(),
}));

const DONE = { run_id: 'run-1' } as CaseState;
const progress = (active: boolean): LlmProgress => ({
  active,
  stage: '字段抽取',
  stage_index: 2,
  total_stages: 3,
  stage_elapsed_s: 5,
});
const ACCEPTED: AnalysisSource = { kind: 'case', runId: 'run-1' };

beforeEach(() => {
  vi.useFakeTimers();
  for (const fetch of [fetchAnalyzeResult, fetchCase]) vi.mocked(fetch).mockResolvedValue(DONE);
});
afterEach(() => {
  vi.useRealTimers();
  vi.resetAllMocks();
});

it('还没受理的只管发起，受理后由页面换成案件；没受理的原因原样抛出', async () => {
  const { signal } = new AbortController();
  const start = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('虚构的原因'));
  expect(await waitForCase({ kind: 'start', start }, signal, vi.fn())).toBeNull();
  await expect(waitForCase({ kind: 'start', start }, signal, vi.fn())).rejects.toThrow('虚构的原因');
  expect(fetchCaseProgress).not.toHaveBeenCalled();
});

it('升级前发起的凭请求编号接回', async () => {
  const { signal } = new AbortController();
  expect(await waitForCase({ kind: 'key', analyzeKey: 'key-2' }, signal, vi.fn())).toBe(DONE);
  expect(fetchAnalyzeResult).toHaveBeenCalledWith('key-2', signal);
  expect(fetchCaseProgress).not.toHaveBeenCalled();
});

it('已受理的案件：一次没查到继续等，跑完才取案件', async () => {
  vi.mocked(fetchCaseProgress)
    .mockResolvedValueOnce(progress(true))
    .mockResolvedValueOnce(null)
    .mockResolvedValueOnce(progress(false));
  const onProgress = vi.fn();
  const waiting = waitForCase(ACCEPTED, new AbortController().signal, onProgress);
  await vi.advanceTimersByTimeAsync(POLL_MS);
  expect(fetchCase).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(POLL_MS);
  expect(await waiting).toBe(DONE);
  expect(onProgress.mock.calls).toEqual([[progress(true)], [null]]);
  expect(fetchCaseProgress).toHaveBeenCalledTimes(3);
});

it('离开页面后不再轮询、不再回报进度', async () => {
  const ctrl = new AbortController();
  const answers: ((p: LlmProgress) => void)[] = [];
  vi.mocked(fetchCaseProgress).mockImplementation(() => new Promise((resolve) => answers.push(resolve)));
  const onProgress = vi.fn();
  void waitForCase(ACCEPTED, ctrl.signal, onProgress);
  ctrl.abort();
  answers[0](progress(true)); // 离开时正在查的那次，结果回来得晚
  await vi.advanceTimersByTimeAsync(POLL_MS * 5);
  expect(onProgress).not.toHaveBeenCalled();
  expect(fetchCaseProgress).toHaveBeenCalledTimes(1);
});
