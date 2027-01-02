// 补充材料（#598）的两个接口：列出案件已有的材料、提交后重新分析；改选本案合同（#640）也是重新分析。被拒绝的原因都是给律师看的中文
import { CaseChangedError, CaseGoneError, fileInputs, LoginRequiredError } from './api';
import { jsonBody, request, RequestError, send } from './request';
import type { CaseMaterials, CaseState, ContractAnswer, DocType, ParsedFile } from './types';

export interface SupplementRequest {
  /** 提交时所见的案件版本 */
  version: number;
  /** 保留的已有材料与律师定的类型；没列的就是去掉 */
  kept: { id: string; identified_type: DocType }[];
  /** 律师看到的全部已有材料的编号，去掉的也在内：和案件里的不同，后端就不受理 */
  seen: string[];
  added: ParsedFile[];
}

const urlOf = (runId: string, action: string) => `/api/case/${encodeURIComponent(runId)}/${action}`;

/** 案件类接口的出错响应 → 对应的错误，口径同 api.ts */
function rejected(err: unknown): unknown {
  if (!(err instanceof RequestError)) return err;
  if (err.status === 409) {
    const latest = (err.body as { case?: CaseState } | null)?.case;
    return latest ? new CaseChangedError(err.message, latest) : err;
  }
  if (err.status === 401) return new LoginRequiredError(err.message);
  return err.status === 404 || err.status === 410 ? new CaseGoneError(err.message) : err;
}

/** 案件里已有的材料；案件不存在、已到期、正在分析、不能补充的抛中文原因 */
export async function fetchCaseMaterials(runId: string, signal?: AbortSignal): Promise<CaseMaterials> {
  try {
    return await request<CaseMaterials>(urlOf(runId, 'materials'), { signal }, '读取已有材料失败');
  } catch (err) {
    throw rejected(err);
  }
}

/** 提交补充，受理后返回；没受理抛中文原因 */
export async function submitSupplement(runId: string, body: SupplementRequest): Promise<void> {
  const { version, kept, seen, added } = body;
  try {
    const sent = jsonBody({ version, kept, seen, added: fileInputs(added) });
    await send(urlOf(runId, 'supplement'), sent, '没能重新分析');
  } catch (err) {
    throw rejected(err);
  }
}

/** 改选本案合同：按新的选择重新分析案件现在的全部材料，受理后返回；没受理抛中文原因 */
export async function rechooseContract(
  runId: string,
  version: number,
  answer: ContractAnswer,
): Promise<void> {
  try {
    await send(urlOf(runId, 'contract-choice'), jsonBody({ version, answer }), '没能重新分析');
  } catch (err) {
    throw rejected(err);
  }
}

/** 没能重新分析时给律师看的原因 */
export const reanalyzeError = (err: unknown) =>
  err instanceof Error ? err.message : '没能重新分析，请重试';

/** 同一组材料稍后再点一次就行：名额已满、系统更新、断网、登录过期。其余要先照原因改 */
export function canRetryLater(err: unknown): boolean {
  if (err instanceof CaseGoneError || err instanceof CaseChangedError) return false;
  return !(err instanceof RequestError) || err.status === 429 || (err.status ?? 0) >= 500;
}
