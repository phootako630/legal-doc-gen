// 审核页改字段后重算「系统核对」（#216）：律师停顿片刻（防抖）后调 POST /api/validate，
// 新结论更新右侧面板与字段表的冲突标记。过时的响应丢弃（不覆盖较新的修改）；接口失败时保留原结论并提示
// 「可能不是最新」，不挡审核与生成。没有修改时不调接口，显示分析时的结论。模型写的「说明」不重算。
// 同一次响应还带系统按律师的修改重新推出的字段（#422），与新结论同进同退：一起更新、一起保留、一起作废；
// 例外是律师改过的字段，后端不再返回，留着上一次的那份，见 keepEdited。
import { applyEditMap } from './build-review-fields';
import type { ExtractedFields, ValidateResponse, ValidationCheck } from './types';

/** 律师停顿多久后重算（毫秒） */
export const RECHECK_DELAY_MS = 500;

/** 律师改过字段后，「说明」段上方的提示（说明是分析时模型写的，不随修改重写） */
export const REPORT_OUTDATED_NOTE = '以下说明按修改前的内容写成，改过之后以上方「系统核对」为准';

/** 律师改过字段后，「重点提示」上方的提示（列表也是分析时模型写的，不随修改重写） */
export const HIGHLIGHT_OUTDATED_NOTE = '以下内容按修改前写成，改过之后以「核对结果」里的「系统核对」为准';

/** 重算失败时的提示：「核对结果」标签里和字段表工具栏都显示——律师点字段后侧栏切到「材料」，只放标签里看不到 */
export const RECHECK_FAILED_NOTE =
  '重新核对没有成功，核对结果和系统推出的内容可能不是最新，显示的是上一次的。可以继续核对或生成起诉状';

/** 审核页面板与字段表用的校验结论 */
export interface LiveValidations {
  validations: ValidationCheck[];
  /** 律师改过字段：「说明」上方提示说明基于分析时的数据 */
  edited: boolean;
  /** 最近一次重算失败：结论可能不是最新 */
  stale: boolean;
  /** 系统按律师的修改重新推出的字段与材料定位，由 refreshedCase 换进页面；没有修改、旧后端时不给 */
  refreshed?: RefreshedFields;
}

export type RefreshedFields = Pick<ValidateResponse, 'refreshed_fields' | 'refreshed_locations'>;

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
  if (!hasEdits(edits)) return { validations: base, edited: false, stale: false };
  const current = outcome && outcome.base === base ? outcome : null;
  return {
    validations: current?.validations ?? base,
    edited: true,
    stale: current?.failed ?? false,
    refreshed: current?.refreshed,
  };
}

/**
 * 后端不返回律师改过的字段：其中先前重新推出过的，留着上一次的那份（来源与材料定位），律师改值后材料面板和「来源」
 * 不退回分析时的（#480）。律师撤销对它的修改后不再留，以后端返回的为准。
 */
function keepEdited(
  previous: RefreshedFields | undefined,
  fresh: RefreshedFields,
  edits: Record<string, string>,
): RefreshedFields {
  const kept = Object.keys(previous?.refreshed_fields ?? {}).filter(
    (k) => k in edits && !(k in (fresh.refreshed_fields ?? {})),
  );
  if (kept.length === 0) return fresh;
  const pick = <T>(all: Record<string, T> = {}) =>
    Object.fromEntries(Object.entries(all).filter(([k]) => kept.includes(k)));
  return {
    refreshed_fields: { ...fresh.refreshed_fields, ...pick(previous?.refreshed_fields) },
    refreshed_locations: { ...fresh.refreshed_locations, ...pick(previous?.refreshed_locations) },
  };
}

/**
 * 成功：新结论并入 base，换上重新推出的字段（律师改过的见 keepEdited）；失败：两样都保留上一次的（同一 base 下），
 * 标失败。edits 是这次重算提交的律师修改
 */
export function nextOutcome(
  previous: RecheckOutcome | null,
  base: ValidationCheck[],
  fresh: ValidateResponse | null,
  edits: Record<string, string>,
): RecheckOutcome {
  const last = previous?.base === base ? previous : null;
  if (!fresh) return { ...(last ?? { base, validations: base }), failed: true };
  const { validations, ...refreshed } = fresh;
  return {
    base,
    validations: mergeValidations(base, validations),
    refreshed: keepEdited(last?.refreshed, refreshed, edits),
    failed: false,
  };
}

export interface RecheckRequest {
  /** 分析结果里的字段（不含律师修改） */
  original: ExtractedFields;
  /** 律师的修改（字段 key → 值） */
  edits: Record<string, string>;
  recheck: (validatedJson: ExtractedFields, signal: AbortSignal) => Promise<ValidateResponse>;
  onDone: (fresh: ValidateResponse) => void;
  onFail: () => void;
  delayMs?: number;
}

/**
 * 防抖后发一次重算，返回取消函数；没有修改时什么都不发。提交的字段与生成起诉状时同一组装方式（applyEditMap），
 * 面板结论与起诉状一致。律师再改字段时由调用方先取消上一次：没发出的不再发，已发出的中止请求，
 * 晚到的响应（成功或失败）一律丢弃，不覆盖较新修改的结论。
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
    recheck(applyEditMap(original, edits), controller.signal).then(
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
