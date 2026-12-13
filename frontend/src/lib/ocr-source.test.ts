// 出处里的 OCR / 扫描标记只认《文件名》之外的（#205）。文件名全部虚构
import { describe, expect, it } from 'vitest';
import { isOcrSource, stripCitedFilenames } from './ocr-source';

describe('isOcrSource', () => {
  it('文件名含「扫描」「OCR」的文字版材料 → 不算 OCR', () => {
    expect(isOcrSource('《某项目电梯安装合同扫描件.pdf》第3页第五条')).toBe(false);
    expect(isOcrSource('《某合同(OCR).pdf》第2页')).toBe(false);
    expect(isOcrSource('《甲.pdf》；《乙扫描件.pdf》第1页')).toBe(false);
    expect(isOcrSource('')).toBe(false);
  });

  it('书名号外的系统标记照样认（不分大小写）', () => {
    expect(isOcrSource('《某合同(OCR).pdf》第2页（OCR识别，请核实）')).toBe(true);
    expect(isOcrSource('《某合同.pdf》第2页（ocr识别）')).toBe(true);
    expect(isOcrSource('按验收报告台数（扫描验收报告；OCR识别，请核实）')).toBe(true);
    // 没闭合的书名号不当文件名
    expect(isOcrSource('《某合同扫描件.pdf 第2页')).toBe(true);
  });

  it('去掉所有《文件名》，保留位置描述', () => {
    expect(stripCitedFilenames('《甲(OCR).pdf》第2页；《乙.pdf》')).toBe('第2页；');
  });
});
