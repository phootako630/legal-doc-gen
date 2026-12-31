// 移交清单在材料列表里的样子（#629）：上传页、补充材料页新增的、案件里已有的三处，写的话和标不标黄都一样。数据全部虚构
import { createElement, type ComponentProps } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { SupplementStep } from '@/components/upload/SupplementStep';
import { UploadStep } from '@/components/upload/UploadStep';
import type { Supplement } from '@/hooks/useSupplement';
import { allMaterials, savedMaterials } from './supplement';
import type { CaseMaterial, ParsedFile } from './types';
import type { UploadSession } from './upload-session';

const NOTE = '看着像移交清单，类型不用改';
const SELECT = '未能识别材料类型，请选择';
const NAME = '虚构移交单.pdf';

const parsed = (over: Partial<ParsedFile> = {}): ParsedFile => ({
  filename: NAME,
  identified_type: '未知',
  detected_type: '未知',
  is_handover_list: true,
  text: '',
  is_scanned: false,
  page_count: 1,
  pages: [],
  upload_index: 0,
  ...over,
});

/** 上传页、补充材料页新增的都用它：所选的文件各读出 materials 里的几份 */
const uploadOf = (materials: ParsedFile[]) => {
  const count = Math.max(-1, ...materials.map((m) => m.upload_index ?? 0)) + 1;
  const files = Array.from({ length: count }, (_, i) => new File(['x'], `虚构文件${i}.pdf`));
  const session = { sources: files, result: { files: materials, warnings: [] } } as unknown as UploadSession;
  return { files, pending: [], sending: [], session, loading: false, error: null };
};

const uploadPage = (materials: ParsedFile[]) => {
  const draft = { upload: uploadOf(materials), split: { target: null } };
  const props = { draft, onOpenBranches: () => {} } as unknown as ComponentProps<typeof UploadStep>;
  return renderToStaticMarkup(createElement(UploadStep, props));
};

const supplementPage = (saved: CaseMaterial[], added: ParsedFile[]) => {
  const kept = savedMaterials(saved, {});
  const supplement = {
    saved: kept,
    ready: true,
    materials: allMaterials(kept, added),
    added,
    loadError: null,
    noneKept: false,
    starting: false,
    refusal: null,
    upload: uploadOf(added),
    split: { target: null },
  } as unknown as Supplement;
  const props = { supplement, expiresAt: 1_800_000_000, onBack: () => {} };
  return renderToStaticMarkup(createElement(SupplementStep, props));
};

/** 接口给的案件里已有的一份材料 */
const inCase = (m: ParsedFile, over: Partial<CaseMaterial> = {}): CaseMaterial => ({
  id: m.filename,
  filename: m.filename,
  identified_type: m.identified_type,
  detected_type: m.detected_type ?? null,
  is_handover_list: m.is_handover_list ?? false,
  is_scanned: m.is_scanned,
  page_count: m.page_count,
  origin: m.origin ?? null,
  in_case: true,
  included: true,
  ...over,
});

/** 列表里写着这个文件名的那一行 */
function rowOf(html: string, name = NAME): string {
  const row = html.split('<li').find((li) => li.includes(`title="${name}"`));
  if (!row) throw new Error(`列表里没有 ${name}`);
  return row.split('</li>')[0];
}
const highlighted = (row: string) => row.includes('bg-status-review-bg');

const PLACES: [string, (m: ParsedFile) => string][] = [
  ['上传页', (m) => uploadPage([m])],
  ['补充材料页新增的', (m) => supplementPage([], [m])],
  ['案件里已有的', (m) => supplementPage([inCase(m)], [])],
  ['上次没成功的那次加的', (m) => supplementPage([inCase(m, { in_case: false })], [])],
];

describe.each(PLACES)('%s', (_, render) => {
  it('标记为移交清单的：写明类型不用改，不标黄，也不用提醒的颜色', () => {
    const row = rowOf(render(parsed()));
    expect(row).toContain(NOTE);
    expect(row).not.toContain(SELECT);
    expect(highlighted(row)).toBe(false);
    expect(row).not.toContain('text-status-review');
  });

  it('律师改成别的类型：提示消失，写「已改」', () => {
    const row = rowOf(render(parsed({ identified_type: '验收报告' })));
    expect(row).not.toContain(NOTE);
    expect(row).toContain('已改（系统识别为「其他 / 不确定」）');
    expect(highlighted(row)).toBe(false);
  });

  it('没有标记的未知材料：照旧叫律师选类型，标黄', () => {
    const row = rowOf(render(parsed({ is_handover_list: undefined })));
    expect(row).toContain(SELECT);
    expect(row).not.toContain(NOTE);
    expect(highlighted(row)).toBe(true);
  });
});

describe('同一行因为别的原因要标黄的，照旧', () => {
  it('律师把移交清单改成「合同」，合同不止一份', () => {
    const contract = parsed({ filename: '虚构合同.pdf', identified_type: '合同', detected_type: '合同' });
    const changed = parsed({ identified_type: '合同', upload_index: 1 });
    for (const html of [
      uploadPage([contract, changed]),
      supplementPage([inCase(contract)], [parsed({ identified_type: '合同' })]),
      supplementPage([inCase(contract), inCase(changed)], []),
    ]) {
      expect(highlighted(rowOf(html))).toBe(true);
    }
  });

  it('合并文件拆出来的几份：只有移交清单的不标黄，另有没认出的才标', () => {
    const MERGED = '虚构合并.pdf';
    const part = (page: number, over: Partial<ParsedFile> = {}) =>
      parsed({ filename: `虚构合并(原${page}页).pdf`, origin: { filename: MERGED, pages: [page] }, ...over });
    const known = part(2, { identified_type: '合同', detected_type: '合同', is_handover_list: false });
    const alone = rowOf(uploadPage([part(1), known]), MERGED);
    expect(alone).toContain(NOTE);
    expect(highlighted(alone)).toBe(false);
    const mixed = rowOf(uploadPage([part(1), part(2, { is_handover_list: false })]), MERGED);
    expect(mixed).toContain(NOTE);
    expect(mixed).toContain(SELECT);
    expect(highlighted(mixed)).toBe(true);
  });
});
