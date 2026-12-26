// 定稿 API 客户端（#452）：上传、标记未修改、撤回，都返回最新的定稿状态；到期后待补传的案件（#453）
import { pendingOrNone } from './final-draft';
import { request, send } from './request';
import type { FinalDraft, PendingDraftList } from './types';

const urlOf = (runId: string) => `/api/case/${encodeURIComponent(runId)}/final-draft`;

/** confirmed：律师已确认这是本案的文件 */
export function uploadFinalDraft(runId: string, file: File, confirmed: boolean): Promise<FinalDraft> {
  const form = new FormData();
  form.append('file', file);
  form.append('confirmed', String(confirmed));
  return request<FinalDraft>(urlOf(runId), { method: 'POST', body: form }, '定稿没有传上，请重试');
}

export function markUnmodified(runId: string): Promise<FinalDraft> {
  return request<FinalDraft>(`${urlOf(runId)}/unmodified`, { method: 'POST' }, '没有标记上，请重试');
}

export function withdrawFinalDraft(runId: string): Promise<FinalDraft> {
  return request<FinalDraft>(urlOf(runId), { method: 'DELETE' }, '没有撤回，请重试');
}

export function fetchPendingDrafts(): Promise<PendingDraftList> {
  return pendingOrNone(() =>
    request<PendingDraftList>('/api/final-drafts/pending', {}, '读取待补传定稿的案件失败'),
  );
}

/** 从待补传里去掉 */
export async function dismissPendingDraft(runId: string): Promise<void> {
  await send(`${urlOf(runId)}/dismiss`, { method: 'POST' }, '没有去掉，请重试');
}
