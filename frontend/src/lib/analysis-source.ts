// 处理页在等哪一次分析、怎么等到它的结果
import { analyzeCase, fetchAnalyzeResult, fetchCase, fetchCaseProgress } from './api';
import type { CaseState, LlmProgress, UploadResponse } from './types';

/** 刚上传的材料、刷新前就在跑的分析（凭请求编号接回）、从「我的案件」打开的分析中的案件 */
export type AnalysisSource =
  | { kind: 'upload'; analyzeKey: string; uploadResult: UploadResponse; internetAllowed: boolean }
  | { kind: 'key'; analyzeKey: string }
  | { kind: 'case'; runId: string };

/** 查进度的间隔（毫秒） */
export const POLL_MS = 1000;

const pause = () => new Promise<void>((resolve) => setTimeout(resolve, POLL_MS));

/** 等到分析结束，取回案件；从「我的案件」打开的靠轮询得知跑完没有，顺带报告进度（这次没查到为 null） */
export async function waitForCase(
  source: AnalysisSource,
  signal: AbortSignal,
  onProgress: (p: LlmProgress | null) => void,
): Promise<CaseState> {
  if (source.kind === 'upload') {
    return analyzeCase(source.uploadResult.files, source.internetAllowed, source.analyzeKey);
  }
  if (source.kind === 'key') return fetchAnalyzeResult(source.analyzeKey, signal);
  while (!signal.aborted) {
    const p = await fetchCaseProgress(source.runId);
    if (p?.active === false) break;
    if (!signal.aborted) onProgress(p);
    await pause();
  }
  return fetchCase(source.runId, signal);
}
