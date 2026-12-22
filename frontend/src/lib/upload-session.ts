// 上传页已上传的材料：补传只传新增的文件，已上传的（几十上百 MB 的合并文件、律师做好的拆分）不动。纯函数
import type { ParsedFile, UploadResponse } from './types';

export interface UploadSession {
  /** 传过的文件，只增不减：材料的 upload_index 是在这里的下标 */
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
      renamed: [...(prev?.renamed ?? []), ...(response.renamed ?? [])],
    },
  };
}

/** 律师从列表里移除一个文件：连同它解析出、拆出的材料和处理失败的提示一起去掉；全移除后返回 null */
export function dropFile(session: UploadSession, file: File): UploadSession | null {
  const index = session.sources.indexOf(file);
  if (index < 0) return session;
  const { result } = session;
  const files = result.files.filter((f) => f.upload_index !== index);
  // 处理失败的提示写成「文件名：解析失败 — 原因」（后端 routers/files.py）
  const warnings = result.warnings.filter((w) => !w.startsWith(`${file.name}：`));
  if (files.length === 0 && warnings.length === 0) return null;
  return { ...session, result: { ...result, files, warnings } };
}

export function withFiles(session: UploadSession, files: ParsedFile[]): UploadSession {
  return { ...session, result: { ...session.result, files } };
}
