// 补充材料页（#598）：案件里已有的材料去掉哪些、改成什么类型，和新增的材料合起来看齐不齐、能不能提交。纯函数
import type { SupplementRequest } from './supplement-api';
import type { CaseMaterial, DocType, ParsedFile } from './types';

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

/** 重新分析用的全部材料：保留的在前，新增的在后，与后端的顺序相同 */
export function allMaterials(saved: SavedMaterial[], added: ParsedFile[]): ParsedFile[] {
  return [...saved.filter((m) => m.included).map((m) => m.material), ...added];
}

/** 新增的材料不能重用的文件名：保留的那些。去掉的不算，换一份更清楚的同名合同时名称不变 */
export function keptNames(saved: SavedMaterial[]): string[] {
  return saved.filter((m) => m.included).map((m) => m.material.filename);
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

/** 后端给同名的新材料编号：「报告.pdf」会成为「报告(2).pdf」 */
function numberedFrom(filename: string, original: string): boolean {
  const dot = original.lastIndexOf('.');
  const [stem, ext] = dot > 0 ? [original.slice(0, dot), original.slice(dot)] : [original, ''];
  const middle = filename.slice(stem.length, filename.length - ext.length);
  return filename === stem + middle + ext && /^\(\d+\)$/.test(middle);
}

/** 提交过、没收到答复的一份新增材料 */
export interface SentFile {
  file: ParsedFile;
  /** 第一次提交它时，列表里的材料编号 */
  before: ReadonlySet<string>;
}

/** 是不是同一份文件：同后端给材料编号的口径（supplement.py 的 _material_id），换成同名的另一份不算 */
const sameFile = (a: ParsedFile, b: ParsedFile) =>
  a.filename === b.filename && (a.file_id ?? null) === (b.file_id ?? null) && a.text === b.text;

/** 又一次提交没收到答复：记下这次新增的材料，已经记过的不动 */
export function withSent(sent: SentFile[], added: ParsedFile[], materials: CaseMaterial[]): SentFile[] {
  const before = new Set(materials.map((m) => m.id));
  const unrecorded = added.filter((f) => !sent.some((s) => sameFile(s.file, f)));
  return [...sent, ...unrecorded.map((file) => ({ file, before }))];
}

/**
 * 新增的材料是不是都提交过、没收到答复，却已在重新读到的列表里：在就是其实受理了，留着会再加一遍。
 * 列表里没有文件内容，看不出换过：没提交过的（换成同名的另一份）先排除。每份只在提交它之后多出来的里面找，案件里
 * 原来就有的同名文件不会当成刚加的那份；名称、类型、页数等都对得上才算，一份只对一份。
 */
export function alreadyListed(added: ParsedFile[], materials: CaseMaterial[], sent: SentFile[]): boolean {
  if (added.length === 0) return false;
  const left = [...materials];
  return added.every((f) => {
    const before = sent.find((s) => sameFile(s.file, f))?.before;
    if (!before) return false;
    const alike = left.filter(
      (m) =>
        !before.has(m.id) &&
        m.identified_type === f.identified_type &&
        m.detected_type === (f.detected_type ?? null) &&
        m.is_scanned === f.is_scanned &&
        m.page_count === f.page_count &&
        m.origin?.filename === f.origin?.filename &&
        String(m.origin?.pages) === String(f.origin?.pages),
    );
    const found =
      alike.find((m) => m.filename === f.filename) ??
      alike.find((m) => numberedFrom(m.filename, f.filename));
    if (found) left.splice(left.indexOf(found), 1);
    return found !== undefined;
  });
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
    added,
  };
}

/** 上次补充的材料没有分析成功；reason 说不清、服务重启过的为空。预览页没有按钮，写明在哪一步点 */
export function supplementFailedText(
  reason: string | null | undefined,
  step: 'review' | 'preview',
): string {
  const where = step === 'preview' ? '在「核对信息」一步点' : '点';
  return (
    `上次补充的材料没有分析成功${reason ? `（${reason}）` : ''}，案件还是补充前的样子。` +
    `要再试，请${where}「补充材料」，不用重新上传。`
  );
}

/** 材料没读到、不齐时叫律师怎么做：没有「补充材料」按钮的，不能叫律师去点 */
export function howToAdd(canSupplement: boolean): string {
  return canSupplement
    ? '再点「补充材料」，加上缺的或换成完整的文件，重新分析。'
    : '再新建案件，重新上传全部材料。';
}
