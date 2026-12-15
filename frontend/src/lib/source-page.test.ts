// 审核页「材料第 N 页」（#111、#217、#248）：出处点名的文件在后端「能查看材料页」列表里、有页码，才显示按钮
import { describe, expect, it, vi } from 'vitest';
import {
  loadSourcePageUrl,
  SOURCE_PAGE_LOAD_FAILED,
  sourcePageFileSet,
  sourcePageLabels,
  sourcePageTarget,
} from './source-page';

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

describe('sourcePageFileSet', () => {
  it('新分析与刷新后恢复的案件都取自 CaseState（后端与查看原件接口同一条件，#217）', () => {
    const caseState = { source_page_filenames: ['虚构安装合同.pdf', '虚构安装合同(2).pdf'] };
    expect([...sourcePageFileSet(caseState)]).toEqual(['虚构安装合同.pdf', '虚构安装合同(2).pdf']);
    expect(
      sourcePageTarget(
        { src: '《虚构安装合同.pdf》第三条（OCR识别，请核实）', page: 3 },
        sourcePageFileSet(caseState),
      ),
    ).toEqual({ file: '虚构安装合同.pdf', page: 3 });
    // 文字版材料不在后端列表里：出处带「扫描…未识别」也不显示
    expect(
      sourcePageTarget(
        { src: '《虚构审批表.pdf》第1页；扫描验收报告未识别，待核实', page: 1 },
        sourcePageFileSet(caseState),
      ),
    ).toBeNull();
  });

  it('没有列表（旧后端）或没有案件 → 空集合', () => {
    expect(sourcePageFileSet({}).size).toBe(0);
    expect(sourcePageFileSet(null).size).toBe(0);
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

describe('sourcePageLabels', () => {
  it('按钮与弹窗说「材料第 N 页」，不把上传的文件叫原件（#248，GLOSSARY.md「上传材料」）', () => {
    const labels = sourcePageLabels({ file: '虚构安装合同.pdf', page: 3 }, '签约日期');
    expect(labels.button).toBe('材料第 3 页');
    expect(labels.dialogTitle).toBe('核对材料：签约日期');
    for (const text of [...Object.values(labels), SOURCE_PAGE_LOAD_FAILED]) {
      expect(text).not.toContain('原件');
    }
  });
});
