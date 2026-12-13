// 审核页「查看原件」（#111、#217）：出处点名的文件是扫描件（上传文件列表或取回的案件）、有页码，才显示原件按钮
import { describe, expect, it, vi } from 'vitest';
import { loadSourcePageUrl, scannedFileNames, sourcePageTarget } from './source-page';

const SCANNED = new Set(['虚构安装合同.pdf', '某合同(OCR).pdf']);

describe('sourcePageTarget', () => {
  it('扫描件 OCR 出来的字段、有页码 → 文件名与页码', () => {
    expect(
      sourcePageTarget({ src: '《虚构安装合同.pdf》第三条（OCR识别，请核实）', page: 3 }, SCANNED),
    ).toEqual({ file: '虚构安装合同.pdf', page: 3 });
    // 部分扫描的 PDF 里有文字层的页：出处不带 OCR 标记，文件仍是扫描件，原件可看
    expect(sourcePageTarget({ src: '《虚构安装合同.pdf》第三条', page: 2 }, SCANNED)).toEqual({
      file: '虚构安装合同.pdf',
      page: 2,
    });
  });

  it('文字版材料出处带「扫描…未识别」提示、有页码 → 不显示（#217）', () => {
    const src = '《虚构监检报告1.pdf》第2页；扫描验收报告未识别（扫描件可能不全），待核实';
    expect(sourcePageTarget({ src, page: 2 }, SCANNED)).toBeNull();
    expect(
      sourcePageTarget({ src: '《虚构监检报告1.pdf》；扫描报告未读到批准日期', page: 1 }, SCANNED),
    ).toBeNull();
  });

  it('出处点名的文件不在上传文件列表里 → 不显示', () => {
    expect(
      sourcePageTarget({ src: '《不在列表的合同.pdf》第三条（OCR识别，请核实）', page: 3 }, SCANNED),
    ).toBeNull();
    // 刷新页面后没有上传文件列表：一律不显示
    expect(
      sourcePageTarget({ src: '《虚构安装合同.pdf》第三条（OCR识别，请核实）', page: 3 }, new Set()),
    ).toBeNull();
  });

  it('文件名含「扫描件」「OCR」的文字版材料 → 不显示；扫描件照样显示（#205）', () => {
    expect(sourcePageTarget({ src: '《某合同扫描件.pdf》第3页', page: 3 }, SCANNED)).toBeNull();
    expect(
      sourcePageTarget({ src: '《某合同扫描件.pdf》第3页（OCR识别，请核实）', page: 3 }, SCANNED),
    ).toBeNull();
    expect(sourcePageTarget({ src: '《某合同(OCR).pdf》第3页', page: 3 }, SCANNED)).toEqual({
      file: '某合同(OCR).pdf',
      page: 3,
    });
  });

  it('没有页码、没有文件名 → 不显示', () => {
    expect(sourcePageTarget({ src: '《虚构安装合同.pdf》（OCR识别，请核实）', page: null }, SCANNED)).toBeNull();
    expect(sourcePageTarget({ src: '《虚构安装合同.pdf》', page: 0 }, SCANNED)).toBeNull();
    expect(sourcePageTarget({ src: '按律师规则：扫描件未识别', page: 1 }, SCANNED)).toBeNull();
  });
});

describe('scannedFileNames', () => {
  const files = [
    { filename: '虚构安装合同.pdf', is_scanned: true },
    { filename: '虚构审批表.pdf', is_scanned: false },
    { filename: '虚构安装合同(2).pdf', is_scanned: true },
  ];

  it('新分析：取上传文件列表里的扫描件', () => {
    expect([...scannedFileNames(files, null)]).toEqual(['虚构安装合同.pdf', '虚构安装合同(2).pdf']);
  });

  it('刷新页面后恢复案件（没有上传文件列表）→ 取自 CaseState（#217）', () => {
    const restored = { scanned_filenames: ['虚构安装合同.pdf'] };
    expect([...scannedFileNames(undefined, restored)]).toEqual(['虚构安装合同.pdf']);
    expect(
      sourcePageTarget(
        { src: '《虚构安装合同.pdf》第三条（OCR识别，请核实）', page: 3 },
        scannedFileNames(undefined, restored),
      ),
    ).toEqual({ file: '虚构安装合同.pdf', page: 3 });
  });

  it('都没有（旧后端取回的案件）→ 空集合', () => {
    expect(scannedFileNames(undefined, {}).size).toBe(0);
    expect(scannedFileNames(undefined, null).size).toBe(0);
  });
});

describe('loadSourcePageUrl', () => {
  it('取回时弹窗已关闭 → 不建图片地址（免得没人释放）', async () => {
    const ctrl = new AbortController();
    const createUrl = vi.fn(() => 'blob:x');
    const fetchBlob = async () => {
      ctrl.abort(); // 请求完成前弹窗关闭
      return new Blob(['png']);
    };
    expect(await loadSourcePageUrl(fetchBlob, ctrl.signal, createUrl)).toBeNull();
    expect(createUrl).not.toHaveBeenCalled();
  });

  it('弹窗还开着 → 返回图片地址', async () => {
    const createUrl = vi.fn(() => 'blob:x');
    const url = await loadSourcePageUrl(
      async () => new Blob(['png']),
      new AbortController().signal,
      createUrl,
    );
    expect(url).toBe('blob:x');
    expect(createUrl).toHaveBeenCalledOnce();
  });
});
