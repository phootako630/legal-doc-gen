// 审核页改字段后重算校验结论（#216）：律师停顿片刻（防抖）后调 POST /api/validate，
// 新结论更新「需处理」清单与字段表的冲突标记。过时的响应丢弃（不覆盖较新的修改）；接口失败时保留原结论并提示
// 「可能不是最新」，不挡审核与生成。没有修改时不调接口，显示分析时的结论。
// 同一次响应还带系统按律师的修改重新推出的字段（#422），与新结论同进同退：一起更新、一起保留、一起作废。
// 律师改过的字段后端另给一份只用来显示来源的（#541）；来源只由分析结果和律师的修改算出，刷新网页前后一样。
import { applyEditMap, editedOriginals } from './build-review-fields';
import type { EditedOriginals, ExtractedFields, ValidateResponse, ValidationCheck } from './types';

/** 律师停顿多久后重算（毫秒） */
export const RECHECK_DELAY_MS = 500;

/** 重算失败时的提示：「需处理」清单上方和字段表工具栏都显示——律师点字段后侧栏切到「材料」，只放标签里看不到 */
export const RECHECK_FAILED_NOTE =
  '重新核对没有成功，需处理的事项和系统推出的内容可能不是最新，显示的是上一次的。可以继续核对或生成起诉状';

/** 「需处理」清单与字段表用的校验结论 */
export interface LiveValidations {
  validations: ValidationCheck[];
  /** 最近一次重算失败：结论可能不是最新 */
  stale: boolean;
  /** 系统按律师的修改重新推出的字段与材料定位（含律师改过的字段的来源），由 refreshedCase 换进页面；没有修改时不给 */
  refreshed?: RefreshedFields;
}

export type RefreshedFields = Omit<ValidateResponse, 'validations'>;

/**
 * 某次分析结论（base）之上最近一次重算的结果。换案件、重新分析、断点往返后由 useComplaintFlow 随案件清空；base 用来挡
 * 清空那一刻恰好返回的旧重算：它记的是上一份分析结论，对不上当前的就不用
 */
export interface RecheckOutcome {
  base: ValidationCheck[];
  validations: ValidationCheck[];
  refreshed?: RefreshedFields;
  failed: boolean;
}

/** 在上一次重算结果的基础上换成新的 */
export type UpdateOutcome = (next: (previous: RecheckOutcome | null) => RecheckOutcome) => void;

export function hasEdits(edits: Record<string, string>): boolean {
  return Object.keys(edits).length > 0;
}

/**
 * 重算结论并入分析时的结论：同 key 的换成新结论、保持原顺序；后端这次没算的项（会话过期、拿不到材料原文时的
 * 审批表未付款总金额、材料是否齐全等提醒）保留分析时的结论；新出现的项接在后面。
 */
export function mergeValidations(
  base: ValidationCheck[],
  fresh: ValidationCheck[],
): ValidationCheck[] {
  const byKey = new Map(fresh.map((c) => [c.key, c]));
  const merged = base.map((c) => byKey.get(c.key) ?? c);
  const known = new Set(base.map((c) => c.key));
  return [...merged, ...fresh.filter((c) => !known.has(c.key))];
}

/** 当前该显示的结论：没有修改时就是分析时的；有修改时取最近一次成功重算的，失败则标「可能不是最新」 */
export function liveValidationsView(
  base: ValidationCheck[],
  edits: Record<string, string>,
  outcome: RecheckOutcome | null,
): LiveValidations {
  if (!hasEdits(edits)) return { validations: base, stale: false };
  const current = outcome && outcome.base === base ? outcome : null;
  return {
    validations: current?.validations ?? base,
    stale: current?.failed ?? false,
    refreshed: current?.refreshed,
  };
}

/**
 * 成功：新结论并入 base，换上这次重新推出的字段，不留上一次的；失败：两样都保留上一次的（同一 base 下），标失败
 */
export function nextOutcome(
  previous: RecheckOutcome | null,
  base: ValidationCheck[],
  fresh: ValidateResponse | null,
): RecheckOutcome {
  const last = previous?.base === base ? previous : null;
  if (!fresh) return { ...(last ?? { base, validations: base }), failed: true };
  const { validations, ...refreshed } = fresh;
  return {
    base,
    validations: mergeValidations(base, validations),
    refreshed,
    failed: false,
  };
}

export interface RecheckRequest {
  /** 分析结果里的字段（不含律师修改） */
  original: ExtractedFields;
  /** 律师的修改（字段 key → 值） */
  edits: Record<string, string>;
  recheck: (
    validatedJson: ExtractedFields,
    originals: EditedOriginals,
    signal: AbortSignal,
  ) => Promise<ValidateResponse>;
  onDone: (fresh: ValidateResponse) => void;
  onFail: () => void;
  delayMs?: number;
}

/**
 * 防抖后发一次重算，返回取消函数；没有修改时什么都不发。提交的字段与生成起诉状时同一组装方式（applyEditMap），
 * 面板结论与起诉状一致；另带律师改过的字段原来的样子，后端据此推它们的来源。律师再改字段时由调用方先取消上一次：
 * 没发出的不再发，已发出的中止请求，晚到的响应（成功或失败）一律丢弃，不覆盖较新修改的结论。
 */
export function scheduleRecheck({
  original,
  edits,
  recheck,
  onDone,
  onFail,
  delayMs = RECHECK_DELAY_MS,
}: RecheckRequest): () => void {
  if (!hasEdits(edits)) return () => {};
  let cancelled = false;
  const controller = new AbortController();
  const timer = setTimeout(() => {
    const submitted = applyEditMap(original, edits);
    recheck(submitted, editedOriginals(original, edits), controller.signal).then(
      (fresh) => {
        if (!cancelled) onDone(fresh);
      },
      () => {
        if (!cancelled) onFail();
      },
    );
  }, delayMs);
  return () => {
    cancelled = true;
    clearTimeout(timer);
    controller.abort();
  };
}
