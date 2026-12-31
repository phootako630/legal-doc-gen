// 上传页、补充材料页已上传的材料：再次上传只传新增的文件，已上传的（几十上百 MB 的合并文件、律师做好的拆分）不动。纯函数
import type { ParsedFile, UploadResponse } from './types';

export interface UploadSession {
  /** 传过的文件，只增不减：材料的 upload_index、失败提示与改名说明的 *_indexes 是在这里的下标 */
  sources: File[];
  result: UploadResponse;
}

/** 选了但还没传的文件 */
export function pendingFiles(selected: File[], session: UploadSession | null): File[] {
  return selected.filter((f) => !session?.sources.includes(f));
}

/** 把这一次上传的结果并进已有的 */
export function addUpload(
  session: UploadSession | null,
  sent: File[],
  response: UploadResponse,
): UploadSession {
  const offset = session?.sources.length ?? 0;
  const files = response.files.map((f) => ({
    ...f,
    upload_index: f.upload_index == null ? null : f.upload_index + offset,
  }));
  const prev = session?.result;
  return {
    sources: [...(session?.sources ?? []), ...sent],
    result: {
      ...response,
      files: [...(prev?.files ?? []), ...files],
      warnings: [...(prev?.warnings ?? []), ...response.warnings],
      warning_indexes: [
        ...(prev?.warning_indexes ?? []),
        ...response.warning_indexes.map((i) => i + offset),
      ],
      renamed: [...(prev?.renamed ?? []), ...(response.renamed ?? [])],
      renamed_indexes: [
        ...(prev?.renamed_indexes ?? []),
        ...(response.renamed_indexes ?? []).map((i) => i + offset),
      ],
    },
  };
}

/**
 * 再次上传时不能重用的文件名：已有材料的，以及拆出的各份所属合并文件的原名（撤销拆分后会回到列表里）。
 * 各份的原名相同，须去重，否则后端会把重复的当成同名材料。reserved 是补充材料时案件里保留的材料名
 */
export function takenNames(files: ParsedFile[], reserved: string[] = []): string[] {
  const names = files.flatMap((f) => [f.filename, ...(f.origin ? [f.origin.filename] : [])]);
  return [...new Set([...reserved, ...names])];
}

/** 去掉说第 index 个文件的提示；indexes 是每条提示说的文件 */
function dropNotes(notes: string[], indexes: number[], index: number): [string[], number[]] {
  return [notes.filter((_, at) => indexes[at] !== index), indexes.filter((i) => i !== index)];
}

/** 律师从列表里移除一个文件：连同它解析出、拆出的材料，处理失败的提示和改名说明一起去掉；全移除后返回 null */
export function dropFile(session: UploadSession, file: File): UploadSession | null {
  const index = session.sources.indexOf(file);
  if (index < 0) return session;
  const { result } = session;
  const files = result.files.filter((f) => f.upload_index !== index);
  const [warnings, warning_indexes] = dropNotes(result.warnings, result.warning_indexes, index);
  const [renamed, renamed_indexes] = dropNotes(result.renamed ?? [], result.renamed_indexes ?? [], index);
  if (files.length === 0 && warnings.length === 0) return null;
  return {
    ...session,
    result: { ...result, files, warnings, warning_indexes, renamed, renamed_indexes },
  };
}

/**
 * 只留还在文件列表里的：大文件要传几分钟，律师可能传到一半就把它移除，这时会话里还没有它，等结果并入后再去掉，
 * 否则它会留在材料里参与分析，又没有入口移除
 */
export function keepSelected(session: UploadSession, selected: File[]): UploadSession | null {
  return session.sources
    .filter((f) => !selected.includes(f))
    .reduce<UploadSession | null>((s, f) => s && dropFile(s, f), session);
}

export function withFiles(session: UploadSession, files: ParsedFile[]): UploadSession {
  return { ...session, result: { ...session.result, files } };
}
