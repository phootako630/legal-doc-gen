// 起诉状 Word 文件：后端生成起诉状时一并返回，这里解出来、点下载时存到本机，不再发请求（断网、登录过期也能下载）
import { complaintFileName } from './complaint-filename';
import { downloadBlob } from './download';
import type { GeneratedComplaint } from './types';

const DOCX_TYPE = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';

/** 解出接口返回的 Word 文件；没有就抛中文错误，不能等律师点了下载才发现 */
export function decodeDocx(base64: string | undefined): Blob {
  // 新页面配旧后端：系统正在升级，或刚退回旧版本
  if (!base64) throw new Error('没有收到 Word 文件，系统可能正在升级，请过几分钟刷新页面后重新生成');
  return new Blob([Uint8Array.from(atob(base64), (c) => c.charCodeAt(0))], { type: DOCX_TYPE });
}

/** 把生成时拿到的 Word 文件存到本机 */
export function downloadComplaint({ text, docx }: GeneratedComplaint): void {
  downloadBlob(docx, complaintFileName(text));
}
