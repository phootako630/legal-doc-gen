// 审核页「材料第 N 页」（#111）：判断字段能不能对照材料的那一页，能的话是哪份文件的哪一页。
// 只对暂存了的扫描件，以及暂存开关打开时暂存了的文字版 PDF 提供（#309）；其余材料律师直接打开材料即可。
// 界面文字说「材料」不说「原件」（#248，GLOSSARY.md：原件只指与复印件相对的证据原件）。
// 能不能对照以后端 CaseState.source_page_filenames 为准（#217），与查看材料页接口、材料面板同一条件
// （后端 material_location.is_viewable），不看出处文字：系统会往文字版材料的出处里追加「扫描验收报告未识别…」
// 之类的提示，文件名本身也常含「扫描件」「(OCR)」。
import type { CaseState, ReviewField } from './types';

export interface SourcePageTarget {
  file: string;
  page: number;
}

const FILE_RE = /《([^》]+)》/;

/**
 * 审核页能看「材料第 N 页」的文件名。新分析、resume 与刷新后取回案件的响应都带后端算好的列表，
 * 前端不再按上传文件列表另算一遍。没有（旧后端）时为空集合，按钮不显示。
 */
export function sourcePageFileSet(
  caseState: Pick<CaseState, 'source_page_filenames'> | null,
): Set<string> {
  return new Set(caseState?.source_page_filenames ?? []);
}

/** 出处带《文件名》、该文件能查看材料页（见 sourcePageFileSet）、有已验证页码的字段才可对照 */
export function sourcePageTarget(
  field: Pick<ReviewField, 'src' | 'page'>,
  sourcePageFiles: ReadonlySet<string>,
): SourcePageTarget | null {
  const file = FILE_RE.exec(field.src)?.[1];
  if (!file || !sourcePageFiles.has(file)) return null;
  if (field.page == null || field.page < 1) return null;
  return { file, page: field.page };
}

/** 取材料页图片失败、后端没给原因时的提示 */
export const SOURCE_PAGE_LOAD_FAILED = '材料页加载失败';

/** 「材料第 N 页」按钮与弹窗上的文字 */
export function sourcePageLabels(target: SourcePageTarget, fieldLabel: string) {
  const page = `《${target.file}》第 ${target.page} 页`;
  return {
    button: `材料第 ${target.page} 页`,
    title: `查看${page}`,
    dialogTitle: `核对材料：${fieldLabel}`,
    loading: '正在加载材料页…',
    alt: page,
  };
}

/**
 * 取材料页图片并建图片地址。取回时弹窗已关闭（signal 已取消）就不建，返回 null：
 * 关闭时的清理已经跑过，晚建的地址没人释放（#118 评审）。
 */
export async function loadSourcePageUrl(
  fetchBlob: () => Promise<Blob>,
  signal: AbortSignal,
  createUrl: (blob: Blob) => string = (blob) => URL.createObjectURL(blob),
): Promise<string | null> {
  const blob = await fetchBlob();
  return signal.aborted ? null : createUrl(blob);
}
