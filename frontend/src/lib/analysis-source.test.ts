// 等分析结束：三种来源各取哪个接口；轮询时一次查询失败继续等、跑完取案件、离开页面后停下（数据均为虚构）
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { POLL_MS, waitForCase, type AnalysisSource } from './analysis-source';
import { analyzeCase, fetchAnalyzeResult, fetchCase, fetchCaseProgress } from './api';
import type { CaseState, LlmProgress, UploadResponse } from './types';

vi.mock('./api', () => ({
  analyzeCase: vi.fn(),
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
const FROM_LIST: AnalysisSource = { kind: 'case', runId: 'run-1' };

beforeEach(() => {
  vi.useFakeTimers();
  for (const fetch of [analyzeCase, fetchAnalyzeResult, fetchCase]) vi.mocked(fetch).mockResolvedValue(DONE);
});
afterEach(() => {
  vi.useRealTimers();
  vi.resetAllMocks();
});

it('刚上传的发起分析，刷新前就在跑的凭请求编号接回', async () => {
  const { signal } = new AbortController();
  const uploadResult = { files: [] } as unknown as UploadResponse;
  const upload = { kind: 'upload', analyzeKey: 'key-1', uploadResult, internetAllowed: false } as const;
  expect(await waitForCase(upload, signal, vi.fn())).toBe(DONE);
  expect(analyzeCase).toHaveBeenCalledWith([], false, 'key-1');
  expect(await waitForCase({ kind: 'key', analyzeKey: 'key-2' }, signal, vi.fn())).toBe(DONE);
  expect(fetchAnalyzeResult).toHaveBeenCalledWith('key-2', signal);
  expect(fetchCaseProgress).not.toHaveBeenCalled();
});

it('从列表打开的：一次没查到继续等，跑完才取案件', async () => {
  vi.mocked(fetchCaseProgress)
    .mockResolvedValueOnce(progress(true))
    .mockResolvedValueOnce(null)
    .mockResolvedValueOnce(progress(false));
  const onProgress = vi.fn();
  const waiting = waitForCase(FROM_LIST, new AbortController().signal, onProgress);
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
  void waitForCase(FROM_LIST, ctrl.signal, onProgress);
  ctrl.abort();
  answers[0](progress(true)); // 离开时正在查的那次，结果回来得晚
  await vi.advanceTimersByTimeAsync(POLL_MS * 5);
  expect(onProgress).not.toHaveBeenCalled();
  expect(fetchCaseProgress).toHaveBeenCalledTimes(1);
});
