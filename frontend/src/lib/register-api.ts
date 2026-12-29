// 起诉登记表 API 客户端（仅管理员，后端逐个接口校验角色）：查看、登记的增删改、批量登记与标记、对应案件、导入导出
import { downloadBlob } from './download';
import type { EntryValues, ImportItem, ImportPreview, Register, RegisterEntry } from './register';
import type { BatchItem } from './register-batch';
import { jsonBody, request, RequestError, send } from './request';

const BASE = '/api/register';

export function fetchRegister(): Promise<Register> {
  return request<Register>(BASE, {}, '读取起诉登记表失败');
}

/** 收到超过 OVERDUE_DAYS 天仍没开始的件数，显示在左侧导航 */
export async function fetchOverdueCount(): Promise<number> {
  return (await request<{ overdue: number }>(`${BASE}/summary`, {}, '读取待提醒件数失败')).overdue;
}

/** 保存被拒是因为合同编号已登记过：管理员确认后可以仍然保存 */
export const isDuplicate = (err: unknown): boolean =>
  err instanceof RequestError && (err.body as { duplicate?: unknown } | null)?.duplicate === true;

export async function addEntry(
  values: EntryValues,
  allowDuplicate: boolean,
  caseRef?: string,
): Promise<void> {
  const body = { ...values, allow_duplicate: allowDuplicate, case_ref: caseRef ?? null };
  await send(`${BASE}/entries`, jsonBody(body), '保存失败');
}

/** 批量登记：有一条不能保存就全部不保存，原因里写明第几条 */
export async function addEntries(items: BatchItem[]): Promise<void> {
  await send(`${BASE}/entries/batch`, jsonBody({ items }), '保存失败');
}

export async function updateEntry(
  entry: RegisterEntry,
  values: EntryValues,
  allowDuplicate: boolean,
): Promise<void> {
  const body = { ...values, version: entry.version, allow_duplicate: allowDuplicate };
  await send(`${BASE}/entries/${entry.id}`, jsonBody(body, 'PUT'), '保存失败');
}

async function act(entry: RegisterEntry, action: string, body: object): Promise<void> {
  await send(`${BASE}/entries/${entry.id}/${action}`, jsonBody(body), '操作失败');
}

export const markEntry = (entry: RegisterEntry, mark: 'external' | 'ignored' | null) =>
  act(entry, 'mark', { version: entry.version, mark });

export const deleteEntry = (entry: RegisterEntry) =>
  act(entry, 'delete', { version: entry.version });

export const linkCase = (entry: RegisterEntry, caseRef: string) =>
  act(entry, 'link', { case_ref: caseRef });

export const unlinkCases = (entry: RegisterEntry) => act(entry, 'unlink', {});

export const dismissCase = (entry: RegisterEntry, caseRef: string) =>
  act(entry, 'dismiss', { case_ref: caseRef });

/** 上传 Excel 与已有登记比对，不保存 */
export function previewImport(file: File): Promise<ImportPreview> {
  const form = new FormData();
  form.append('file', file);
  return request<ImportPreview>(
    `${BASE}/import/preview`,
    { method: 'POST', body: form },
    '表格解析失败',
  );
}

export function saveImport(items: ImportItem[]): Promise<{ added: number; updated: number }> {
  return request(`${BASE}/import`, jsonBody({ items }), '导入失败');
}

/** 导出这些登记，按给出的顺序 */
export async function exportEntries(ids: string[], today: string): Promise<void> {
  const res = await send(`${BASE}/export`, jsonBody({ ids }), '导出失败');
  downloadBlob(await res.blob(), `起诉登记表_${today}.xlsx`);
}
