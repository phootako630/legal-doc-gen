// 进度页在等哪一次分析、怎么等到它的结果
import { fetchAnalyzeResult, fetchCase, fetchCaseProgress } from './api';
import type { CaseState, LlmProgress } from './types';

/**
 * case 已受理的案件；start 点「开始分析」时登录已过期、还没受理，本人重新登录后由进度页发起；
 * key 升级前发起的，标签页里只记着请求编号
 */
export type AnalysisSource =
  | { kind: 'case'; runId: string }
  | { kind: 'start'; start: () => Promise<void> }
  | { kind: 'key'; analyzeKey: string };

/** 查进度的间隔（毫秒） */
export const POLL_MS = 1000;

const pause = () => new Promise<void>((resolve) => setTimeout(resolve, POLL_MS));

/** 等到分析结束，取回案件；靠轮询得知跑完没有，顺带报告进度（这次没查到为 null）。start 受理后会换成 case，返回 null */
export async function waitForCase(
  source: AnalysisSource,
  signal: AbortSignal,
  onProgress: (p: LlmProgress | null) => void,
): Promise<CaseState | null> {
  if (source.kind === 'start') return source.start().then(() => null);
  if (source.kind === 'key') return fetchAnalyzeResult(source.analyzeKey, signal);
  while (!signal.aborted) {
    const p = await fetchCaseProgress(source.runId, signal);
    if (p?.active === false) break;
    if (!signal.aborted) onProgress(p);
    await pause();
  }
  return fetchCase(source.runId, signal);
}
