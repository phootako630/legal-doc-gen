// 审核页字段状态：文件名含「扫描」「OCR」的文字版材料不标待核实，扫描件照样标（#205）。数据全部虚构
import { describe, expect, it } from 'vitest';
import { buildReviewFields } from './build-review-fields';
import type { ExtractedFields } from './types';

function statusOf(src: string): string | undefined {
  const fields = {
    defendant_name: { value: '某某置业有限公司', src },
  } as unknown as ExtractedFields;
  return buildReviewFields(fields).find((f) => f.key === 'defendant_name')?.status;
}

describe('buildReviewFields 待核实判定', () => {
  it('文字版材料文件名含「扫描」「OCR」→ 正常', () => {
    expect(statusOf('《某项目电梯安装合同扫描件.pdf》第3页')).toBe('normal');
    expect(statusOf('《某合同(OCR).pdf》第2页')).toBe('normal');
  });

  it('扫描件（系统补了 OCR 标记）→ 待核实', () => {
    expect(statusOf('《某合同(OCR).pdf》第2页（OCR识别，请核实）')).toBe('ocr_uncertain');
    expect(statusOf('《某合同.pdf》第2页（OCR识别，请核实）')).toBe('ocr_uncertain');
  });

  it('出处写了「待核实」照旧 → 待核实', () => {
    expect(statusOf('《某合同.pdf》推定管辖法院，待核实')).toBe('ocr_uncertain');
  });
});
