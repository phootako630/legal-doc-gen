// 拆分过的合并文件：把拆出材料的页码换算成合并文件的页码。律师手里的是合并文件，核对时按它的页码翻
import type { CaseState, MergedMaterial, ReviewField } from './types';

type MergedCase = Pick<CaseState, 'merged_materials'>;

function note(m: MergedMaterial | undefined, page: number): string | null {
  const original = m?.pages[page - 1];
  return original === undefined ? null : `合并文件第 ${original} 页`;
}

/**
 * 字段来源列显示的那一页在合并文件里的页码说明；材料没拆过时为 null。
 * 值在几份材料里都命中（source_file 为空）或是派生值时，来源列显示的是出处里写的第一份《文件名》和它的页码，按它换算
 */
export function mergedPageOfField(
  state: MergedCase,
  field: Pick<ReviewField, 'src' | 'page' | 'source_file'>,
): string | null {
  const { src, page, source_file } = field;
  if (page == null) return null;
  // 模型有时照提示词里的材料标题写成《文件名｜审批表》，竖线后面是类型
  const cited = src.match(/《([^》]+)》/)?.[1].split('｜')[0];
  const shown = (name: string) => name === (source_file || cited);
  return note(
    state.merged_materials?.find((m) => shown(m.name)),
    page,
  );
}

/** 材料面板用：按材料下载地址（末段是材料引用）认是不是拆出来的 */
export function mergedPageOfUrl(
  merged: MergedMaterial[] | undefined,
  materialUrl: string,
  page: number,
): string | null {
  const ref = materialUrl.split('/').pop();
  return note(
    merged?.find((m) => m.material !== null && m.material === ref),
    page,
  );
}
