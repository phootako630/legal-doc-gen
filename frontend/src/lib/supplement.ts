// 补充材料页（#598）：案件里已有的材料去掉哪些、改成什么类型，和新增的材料合起来看齐不齐、能不能提交。纯函数
import type { SupplementRequest } from './supplement-api';
import { answerText } from './contract-choice';
import type { CaseMaterial, ContractAnswer, DocType, ParsedFile } from './types';

/** 律师对一份已有材料的改动；没改过的不记 */
export interface SavedChoice {
  included?: boolean;
  type?: DocType;
}
/** 按材料编号记：同一份材料的编号不随案件改动而变，重新读取列表后仍对得上 */
export type SavedChoices = Record<string, SavedChoice>;

/** 列表里的一份已有材料，去掉与否、类型都按律师当前的选择 */
export interface SavedMaterial {
  id: string;
  included: boolean;
  /** 上次没有分析成功的那次加的 */
  fromLastTry: boolean;
  /** 按上传页材料的写法，好共用类型选择、缺材料提醒。文字不在这里：提交时只报编号 */
  material: ParsedFile;
}

export function savedMaterials(materials: CaseMaterial[], choices: SavedChoices): SavedMaterial[] {
  return materials.map((m) => ({
    id: m.id,
    included: choices[m.id]?.included ?? m.included,
    fromLastTry: !m.in_case,
    material: {
      filename: m.filename,
      identified_type: choices[m.id]?.type ?? m.identified_type,
      detected_type: m.detected_type ?? undefined,
      is_handover_list: m.is_handover_list,
      text: '',
      is_scanned: m.is_scanned,
      page_count: m.page_count,
      pages: [],
      origin: m.origin,
      // 浏览器里没有这份文件，不能再拆分（canSplit 据此判断）
      upload_index: null,
    },
  }));
}

/** 律师的选择和打开时不一样：离开会丢。改了又改回去的不算 */
export function choicesChanged(materials: CaseMaterial[], choices: SavedChoices): boolean {
  return materials.some((m) => {
    const { included = m.included, type = m.identified_type } = choices[m.id] ?? {};
    return included !== m.included || type !== m.identified_type;
  });
}

/** 保留的那些材料 */
export function keptMaterials(saved: SavedMaterial[]): ParsedFile[] {
  return saved.filter((m) => m.included).map((m) => m.material);
}

/** 重新分析用的全部材料：保留的在前，新增的在后，与后端的顺序相同 */
export function allMaterials(saved: SavedMaterial[], added: ParsedFile[]): ParsedFile[] {
  return [...keptMaterials(saved), ...added];
}

/** 新增的材料不能重用的文件名：保留的那些。去掉的不算，换一份更清楚的同名合同时名称不变 */
export function keptNames(saved: SavedMaterial[]): string[] {
  return keptMaterials(saved).map((m) => m.filename);
}

/** 只按名称和页码看：同名，或出自同名的合并文件（一方可以是整份）。都是拆出来的，页码不重叠就不是同一份 */
function mayRepeat(a: ParsedFile, b: ParsedFile): boolean {
  if (a.filename === b.filename) return true;
  if ((a.origin?.filename ?? a.filename) !== (b.origin?.filename ?? b.filename)) return false;
  const pages = b.origin?.pages;
  return !a.origin || !pages || a.origin.pages.some((n) => pages.includes(n));
}

/**
 * 新增的一份可能和案件里保留的重复时，叫律师核对；没有的返回 null。拆出来的不能单独移除（移除的是整个文件），
 * 先叫律师去掉案件里的；案件原有的要至少留一份，不能都去掉，所以也写明可以移除整个文件
 */
export function repeatHint(added: ParsedFile, kept: ParsedFile[]): string | null {
  const repeats = kept.filter((m) => mayRepeat(added, m));
  if (repeats.length === 0) return null;
  const which = `《${repeats[0].filename}》${repeats.length > 1 ? `等 ${repeats.length} 份` : ''}`;
  const advice = added.origin ? '请去掉案件里的，或移除上面的整个文件' : '请移除这里的';
  return `可能和案件里的${which}重复，请核对。是重复的，${advice}`;
}

/** 提交时发现案件在别处改过：没有提交，已换成最新内容 */
export const CHANGED_ELSEWHERE = '案件在别处改过，这次没有重新分析。请核对上面的材料，再点一次「重新分析」。';

export const KEEP_ONE = '原有的材料至少要保留一份；材料要全部换掉的，请新建案件。';

/** 案件原有的一份都没留，后端不受理。上次没成功的那次加的不算原有的 */
export function noneKept(saved: SavedMaterial[]): boolean {
  return !saved.some((m) => m.included && !m.fromLastTry);
}

/** 「保留 3 份，去掉 1 份，新增 2 份」；没有的不写 */
export function countsText(saved: SavedMaterial[], added: ParsedFile[]): string {
  const kept = saved.filter((m) => m.included).length;
  const counts: [string, number][] = [
    ['保留', kept],
    ['去掉', saved.length - kept],
    ['新增', added.length],
  ];
  return counts.flatMap(([label, n]) => (n > 0 ? [`${label} ${n} 份`] : [])).join('，');
}

export function supplementRequest(
  version: number,
  saved: SavedMaterial[],
  added: ParsedFile[],
): SupplementRequest {
  const kept = saved.filter((m) => m.included);
  return {
    version,
    kept: kept.map((m) => ({ id: m.id, identified_type: m.material.identified_type })),
    seen: saved.map((m) => m.id),
    added,
  };
}

/**
 * 上次补充的材料、或改选本案合同（choice 是当时选的）没有分析成功；reason 说不清、服务重启过的为空。
 * 预览页没有按钮，写明在哪一步点
 */
export function supplementFailedText(
  reason: string | null | undefined,
  step: 'review' | 'preview',
  choice?: ContractAnswer | null,
): string {
  const where = step === 'preview' ? '在「核对信息」一步点' : '点';
  const why = reason ? `（${reason}）` : '';
  if (choice) {
    return (
      `上次改选本案合同没有分析成功${why}，案件仍按原来的选择。` +
      `当时改选的是：${answerText(choice)}。要再试，请${where}「改选」。`
    );
  }
  return (
    `上次补充的材料没有分析成功${why}，案件还是补充前的样子。` +
    `要再试，请${where}「补充材料」，不用重新上传。`
  );
}

/** 材料没读到、不齐时叫律师怎么做：没有「补充材料」按钮的，不能叫律师去点 */
export function howToAdd(canSupplement: boolean): string {
  return canSupplement
    ? '再点「补充材料」，加上缺的或换成完整的文件，重新分析。'
    : '再新建案件，重新上传全部材料。';
}
