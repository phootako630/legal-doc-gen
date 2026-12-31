// 再次上传：只传新增的文件，已上传的材料与拆分结果保留。数据全部虚构
import { describe, expect, it } from 'vitest';
import type { ParsedFile, UploadResponse } from './types';
import { addUpload, dropFile, keepSelected, pendingFiles, takenNames } from './upload-session';

const file = (name: string) => new File(['x'], name, { type: 'application/pdf' });
const response = (
  names: string[],
  warnings: string[] = [],
  warning_indexes = warnings.map((_, i) => names.length + i),
): UploadResponse => ({
  files: names.map((filename, i) => ({ filename, upload_index: i }) as ParsedFile),
  can_proceed: false,
  missing_materials: [],
  warnings,
  warning_indexes,
});

describe('再次上传', () => {
  const big = file('案件材料.pdf');
  const report = file('验收报告.pdf');

  it('已上传的不再传；新材料接在后面，序号对得上文件', () => {
    const first = addUpload(null, [big], response(['案件材料.pdf']));
    expect(pendingFiles([big, report], first)).toEqual([report]);
    const both = addUpload(first, [report], response(['验收报告.pdf']));
    expect(both.result.files.map((f) => both.sources[f.upload_index!])).toEqual([big, report]);
    expect(pendingFiles([big, report], both)).toEqual([]);
  });

  it('移除一个文件：连同拆出的各份与失败提示去掉，其余序号不变', () => {
    const bad = file('坏.pdf');
    let s = addUpload(null, [big, bad], response(['案件材料.pdf'], ['坏.pdf：解析失败 — 损坏']));
    s = addUpload(s, [report], response(['验收报告.pdf']));
    const afterBad = dropFile(s, bad)!;
    expect(afterBad.result.warnings).toEqual([]);
    const afterBig = dropFile(afterBad, big)!;
    expect(afterBig.result.files.map((f) => f.filename)).toEqual(['验收报告.pdf']);
    expect(afterBig.sources[afterBig.result.files[0].upload_index!]).toBe(report);
    expect(dropFile(afterBig, report)).toBeNull();
  });

  it('补充材料：案件里保留的材料名也不能重用', () => {
    const files = [{ filename: '验收报告.pdf' }, { filename: '安装合同.pdf' }] as ParsedFile[];
    expect(takenNames(files, ['审批表.pdf', '安装合同.pdf'])).toEqual(['审批表.pdf', '安装合同.pdf', '验收报告.pdf']);
  });

  it('上传途中移除的文件，结果并入后去掉；途中新选的留待下次上传', () => {
    const wrong = file('安装合同.pdf');
    const merged = addUpload(null, [wrong, big], response(['安装合同.pdf', '案件材料.pdf']));
    const kept = keepSelected(merged, [big, report])!;
    expect(kept.result.files.map((f) => f.filename)).toEqual(['案件材料.pdf']);
    expect(kept.sources[kept.result.files[0].upload_index!]).toBe(big);
    expect(pendingFiles([big, report], kept)).toEqual([report]);
    // 这一次传的全被移除：回到还没上传的状态
    expect(keepSelected(merged, [report])).toBeNull();
    expect(keepSelected(merged, [wrong, big])).toEqual(merged);
  });

  it('同名文件都解析失败，移除其中一份，另一份的失败提示还在', () => {
    const [a, b, c] = [file('001.pdf'), file('001.pdf'), file('001.pdf')];
    let s = addUpload(null, [a, big, b], {
      ...response([], ['001.pdf：解析失败 — 损坏', '001.pdf：解析失败 — 内容为空'], [0, 2]),
      files: [{ filename: '案件材料.pdf', upload_index: 1 } as ParsedFile],
    });
    s = addUpload(s, [c], response([], ['001.pdf：解析失败 — 格式不支持']));
    const left = dropFile(s, a)!;
    expect(left.result.warnings).toEqual(['001.pdf：解析失败 — 内容为空', '001.pdf：解析失败 — 格式不支持']);
    expect(dropFile(left, c)!.result.warnings).toEqual(['001.pdf：解析失败 — 内容为空']);
  });

  it('移除改过名的那份，改名说明一起去掉；移除保留原名的那份，说明还在', () => {
    const [a, b] = [file('安装合同.pdf'), file('安装合同.pdf')];
    const note = '「安装合同.pdf」有多份，这一份改称「安装合同(2).pdf」';
    let s = addUpload(null, [big], response(['案件材料.pdf']));
    s = addUpload(s, [a, b], {
      ...response(['安装合同.pdf', '安装合同(2).pdf']),
      renamed: [note],
      renamed_indexes: [1],
    });
    expect(dropFile(s, a)!.result.renamed).toEqual([note]);
    expect(dropFile(s, b)!.result.renamed).toEqual([]);
    expect(dropFile(dropFile(s, a)!, b)!.result.renamed).toEqual([]);
  });

  it('再次上传时不能重用的名字：含合并文件的原名（撤销拆分后会回来），不重复', () => {
    const origin = { filename: '案件材料.pdf', pages: [1] };
    const files = [
      { filename: '案件材料(原1页).pdf', origin },
      { filename: '案件材料(原2页).pdf', origin },
      { filename: '验收报告.pdf' },
    ] as ParsedFile[];
    expect(takenNames(files)).toEqual([
      '案件材料(原1页).pdf',
      '案件材料.pdf',
      '案件材料(原2页).pdf',
      '验收报告.pdf',
    ]);
  });
});
