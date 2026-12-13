// 审核页「查看原件」（#111）：判断字段能不能对照扫描件原件，能的话是哪份文件的哪一页。
// 只对扫描件提供：后端只暂存了扫描件的原件；文字版材料律师直接看原文件即可。
// 是不是扫描件以上传文件列表的 is_scanned 为准（#217），不看出处文字：系统会往文字版材料的出处里
// 追加「扫描验收报告未识别…」之类的提示，文件名本身也常含「扫描件」「(OCR)」。
import type { CaseState, ParsedFile, ReviewField } from './types';

export interface SourcePageTarget {
  file: string;
  page: number;
}

const FILE_RE = /《([^》]+)》/;

/**
 * 审核页可「查看原件」的扫描件文件名。新分析用上传文件列表的 is_scanned（含部分扫描的 PDF）；
 * 刷新页面后接回的案件没有上传文件列表，用后端取回的 CaseState.scanned_filenames
 * （条件同查看原件接口：扫描件且暂存了原件）。都没有时为空集合，按钮不显示。
 */
export function scannedFileNames(
  uploadFiles: readonly Pick<ParsedFile, 'filename' | 'is_scanned'>[] | undefined,
  caseState: Pick<CaseState, 'scanned_filenames'> | null,
): Set<string> {
  if (uploadFiles) return new Set(uploadFiles.filter((f) => f.is_scanned).map((f) => f.filename));
  return new Set(caseState?.scanned_filenames ?? []);
}

/** 出处带《文件名》、该文件是扫描件、有已验证页码的字段才可对照原件 */
export function sourcePageTarget(
  field: Pick<ReviewField, 'src' | 'page'>,
  scannedFiles: ReadonlySet<string>,
): SourcePageTarget | null {
  const file = FILE_RE.exec(field.src)?.[1];
  if (!file || !scannedFiles.has(file)) return null;
  if (field.page == null || field.page < 1) return null;
  return { file, page: field.page };
}

/**
 * 取原件图片并建图片地址。取回时弹窗已关闭（signal 已取消）就不建，返回 null：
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
