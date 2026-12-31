// 上传页文件表：文件与材料对到一行。数据全部虚构
import { describe, expect, it } from 'vitest';
import type { ParsedFile } from './types';
import { rowName, uploadRows } from './upload-rows';
import type { UploadSession } from './upload-session';

const file = (name: string) => new File(['x'], name, { type: 'application/pdf' });
const session = (sources: File[], files: Partial<ParsedFile>[]): UploadSession => ({
  sources,
  result: {
    files: files as ParsedFile[],
    can_proceed: false,
    missing_materials: [],
    warnings: [],
    warning_indexes: [],
  },
});
const brief = (rows: ReturnType<typeof uploadRows>) =>
  rows.map((r) => [rowName(r), r.status, r.parts.map((p) => p.index)]);

describe('上传页文件表', () => {
  const [big, report, bad] = [file('案件材料.pdf'), file('验收报告.pdf'), file('坏.pdf')];

  it('还没上传时一个文件一行', () => {
    expect(brief(uploadRows([big, report], null, []))).toEqual([
      ['案件材料.pdf', 'waiting', []],
      ['验收报告.pdf', 'waiting', []],
    ]);
  });

  it('拆分过的仍是一行，带着各份；没读出材料的、后来新增还没传的也各有一行', () => {
    const origin = { filename: '案件材料.pdf', pages: [1] };
    const s = session(
      [bad, big],
      [
        { filename: '审批表.pdf', upload_index: 1, origin },
        { filename: '合同.pdf', upload_index: 1, origin },
      ],
    );
    expect(brief(uploadRows([bad, big, report], s, []))).toEqual([
      ['坏.pdf', 'unread', []],
      ['案件材料.pdf', 'read', [0, 1]],
      ['验收报告.pdf', 'waiting', []],
    ]);
  });

  it('再次上传途中：正在传的写正在上传，途中新选的还没上传', () => {
    const s = session([big], [{ filename: '案件材料.pdf', upload_index: 0 }]);
    expect(uploadRows([big, report, bad], s, [report]).map((r) => r.status)).toEqual([
      'read',
      'sending',
      'waiting',
    ]);
  });

  it('同名文件各对各的材料，用自动编号后的名称', () => {
    const [a, b] = [file('合同.pdf'), file('合同.pdf')];
    const s = session([a, b], [
      { filename: '合同.pdf', upload_index: 0 },
      { filename: '合同(2).pdf', upload_index: 1 },
    ]);
    expect(brief(uploadRows([a, b], s, []))).toEqual([
      ['合同.pdf', 'read', [0]],
      ['合同(2).pdf', 'read', [1]],
    ]);
  });

  it('对不上文件的材料也列出来：它会参与分析，不能看不见', () => {
    const s = session([big], [{ filename: '案件材料.pdf', upload_index: null }]);
    expect(brief(uploadRows([big], s, []))).toEqual([
      ['案件材料.pdf', 'unread', []],
      ['案件材料.pdf', 'read', [0]],
    ]);
  });
});
