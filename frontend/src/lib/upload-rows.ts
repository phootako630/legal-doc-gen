// 上传页、补充材料页（新增的文件）的文件表：一个文件一行，把选中的文件和读出来的材料对到一起（拆分过的，一个文件对着几份材料）。纯函数
import type { ParsedFile } from './types';
import type { UploadSession } from './upload-session';

export interface UploadRow {
  /** 浏览器里选的文件；材料对不上任何文件时为空（照样列出来，它会参与分析） */
  file: File | null;
  /** waiting 还没上传；sending 正在上传；read 读出了材料；unread 传过了但没读出材料（原因在失败提示里） */
  status: 'waiting' | 'sending' | 'read' | 'unread';
  /** 这个文件的材料，index 是它在全部材料里的下标 */
  parts: { material: ParsedFile; index: number }[];
}

/** sending：这次正在上传的文件（途中新选的不在里面） */
export function uploadRows(
  files: File[],
  session: UploadSession | null,
  sending: File[],
): UploadRow[] {
  const materials = (session?.result.files ?? []).map((material, index) => ({ material, index }));
  const rows = files.map((file): UploadRow => {
    const at = session?.sources.indexOf(file) ?? -1;
    if (at < 0) return { file, status: sending.includes(file) ? 'sending' : 'waiting', parts: [] };
    const parts = materials.filter((m) => m.material.upload_index === at);
    return { file, status: parts.length > 0 ? 'read' : 'unread', parts };
  });
  const shown = new Set(rows.flatMap((r) => r.parts.map((p) => p.index)));
  const rest = materials
    .filter((m) => !shown.has(m.index))
    .map((m): UploadRow => ({ file: null, status: 'read', parts: [m] }));
  return [...rows, ...rest];
}

/** 一行的文件名：同名材料会自动编号，读出材料后用编号后的名称，与提示和出处一致；拆分过的用合并文件的名称 */
export function rowName({ file, parts }: UploadRow): string {
  const first = parts[0]?.material;
  return first?.origin?.filename ?? first?.filename ?? file?.name ?? '';
}
