// 补充材料页（#598）：已有材料的去留与类型、和新增的合起来、提交什么；案件和列表里的提示。数据全部虚构
import { createElement, type ComponentProps } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { CaseNotices } from '@/components/cases/CaseNotices';
import { MaterialReminders } from '@/components/upload/MaterialReminders';
import { SupplementStep } from '@/components/upload/SupplementStep';
import { UploadStep } from '@/components/upload/UploadStep';
import type { Supplement } from '@/hooks/useSupplement';
import { noticeText, type CaseNotice } from './case-watch';
import { statusHints, unfinishedCount } from './case-list';
import { canSplit } from './material-split';
import { materialStatus, UNREAD_TYPE } from './materials';
import { shortTime } from './short-time';
import {
  allMaterials,
  choicesChanged,
  countsText,
  keptMaterials,
  keptNames,
  KEEP_ONE,
  noneKept,
  repeatHint,
  savedMaterials,
  supplementRequest,
  type SavedChoices,
} from './supplement';
import type { CaseMaterial, CaseState, CaseSummary, ParsedFile } from './types';
import type { UploadSession } from './upload-session';

const material = (id: string, filename: string, over: Partial<CaseMaterial> = {}): CaseMaterial => ({
  id,
  filename,
  identified_type: '合同',
  detected_type: '合同',
  is_handover_list: false,
  is_scanned: false,
  page_count: 3,
  origin: null,
  in_case: true,
  included: true,
  ...over,
});
const APPROVAL = material('a', '虚构审批表.pdf', { identified_type: '审批表', detected_type: null });
const CONTRACT = material('b', '虚构合同.pdf');
const DROPPED = material('c', '虚构旧合同.pdf', { included: false });
const TRIED = material('d', '虚构报告.pdf', { identified_type: '验收报告', in_case: false });
const ALL = [APPROVAL, CONTRACT, DROPPED, TRIED];
const REPORT = { filename: '虚构新报告.pdf', identified_type: '验收报告' } as ParsedFile;

describe('已有的材料', () => {
  it('默认按上次没成功的那次：去掉的仍去掉，加的仍留着；律师再改的按律师的', () => {
    const untouched = savedMaterials(ALL, {});
    expect(untouched.map((m) => m.included)).toEqual([true, true, false, true]);
    expect(untouched.map((m) => m.fromLastTry)).toEqual([false, false, false, true]);
    const chosen = savedMaterials(ALL, {
      b: { type: '战略合同' },
      c: { included: true },
      d: { included: false },
    });
    expect(chosen.map((m) => m.included)).toEqual([true, true, true, false]);
    expect(chosen[1].material).toMatchObject({ identified_type: '战略合同', detected_type: '合同' });
  });

  it('浏览器里没有这些文件，不能再拆分', () => {
    expect(savedMaterials([CONTRACT], {}).some((m) => canSplit(m.material))).toBe(false);
  });

  it('改过才算有改动；改回原样、编号已不在列表里的不算', () => {
    const changed = (choices: SavedChoices) => choicesChanged(ALL, choices);
    expect(changed({})).toBe(false);
    expect(changed({ b: { included: false } })).toBe(true);
    expect(changed({ b: { type: '战略合同' } })).toBe(true);
    expect(changed({ c: { included: false }, b: { included: true, type: '合同' } })).toBe(false);
    expect(changed({ gone: { included: false } })).toBe(false);
  });

  it('案件原有的至少留一份：只剩上次没成功加的、新增的都不够', () => {
    expect(noneKept(savedMaterials(ALL, {}))).toBe(false);
    const none: SavedChoices = { a: { included: false }, b: { included: false } };
    expect(noneKept(savedMaterials(ALL, none))).toBe(true);
    expect(noneKept(savedMaterials(ALL, { ...none, c: { included: true } }))).toBe(false);
  });
});

describe('和新增的合起来', () => {
  const saved = savedMaterials(ALL, { b: { included: false }, d: { included: false } });

  it('去掉的不参与：缺什么、名称、提交的都只看保留的和新增的；编号另外全部报上', () => {
    expect(allMaterials(saved, [REPORT]).map((m) => m.filename)).toEqual(['虚构审批表.pdf', '虚构新报告.pdf']);
    expect(materialStatus(allMaterials(saved, [REPORT])).missing).toEqual(['合同']);
    expect(keptNames(saved)).toEqual(['虚构审批表.pdf']);
    expect(supplementRequest(7, saved, [REPORT])).toEqual({
      version: 7,
      kept: [{ id: 'a', identified_type: '审批表' }],
      seen: ['a', 'b', 'c', 'd'],
      added: [REPORT],
    });
  });

  it('写明保留、去掉、新增几份，没有的不写', () => {
    expect(countsText(saved, [REPORT, REPORT])).toBe('保留 1 份，去掉 3 份，新增 2 份');
    expect(countsText(savedMaterials([CONTRACT], {}), [])).toBe('保留 1 份');
  });
});

const page = (over: Partial<Supplement> = {}) => {
  const saved = savedMaterials([APPROVAL, CONTRACT], {});
  const supplement = {
    saved,
    ready: true,
    materials: allMaterials(saved, []),
    added: [],
    loadError: null,
    noneKept: false,
    starting: false,
    refusal: null,
    upload: { files: [], pending: [], sending: [], session: null, loading: false, error: null },
    split: { target: null },
    ...over,
  } as unknown as Supplement;
  const props = { supplement, expiresAt: 1_800_000_000, onBack: () => {} };
  return renderToStaticMarkup(createElement(SupplementStep, props));
};
/** 「重新分析」按钮能不能点 */
const canStart = (html: string) => !/disabled=""[^>]*>重新分析/.test(html);

describe('补充材料页', () => {
  it('列出已有的材料和到期时间；没有任何改动也能重新分析', () => {
    const html = page();
    expect(html).toContain('虚构审批表.pdf');
    expect(html).toContain(`${shortTime(1_800_000_000)} 到期清除`);
    expect(canStart(html)).toBe(true);
  });

  it('原有的一份都没留：说明原因，不能提交', () => {
    const html = page({ noneKept: true });
    expect(html).toContain(KEEP_ONE);
    expect(canStart(html)).toBe(false);
  });

  it('没受理的写明原因；稍后再点就行的才说不用重新上传', () => {
    const refusal = { reason: '已有 2 个案件在分析，请等其中一个完成', canRetry: true };
    expect(page({ refusal } as Partial<Supplement>)).toContain('材料都还在');
    const expired = { reason: '《虚构合同.pdf》的扫描件已到期清除', canRetry: false };
    const html = page({ refusal: expired } as Partial<Supplement>);
    expect(html).toContain(expired.reason);
    expect(html).not.toContain('材料都还在');
  });

  const dropzoneOff = (html: string) => /inert=""><div class="flex flex-col gap-2"><div role="button"/.test(html);
  /** 已有材料的列表：不能操作时有 inert */
  const listTag = (html: string) => /<ul class="divide-y[^>]*>/.exec(html)?.[0] ?? '';
  const skeletonRows = (html: string) => html.split('data-slot="skeleton"').length - 1;
  const READING = 'role="status" class="sr-only">正在读取已有的材料';
  // 重新读取时：手里有上一次的材料，其中一份是长名合并文件拆出来的，一份律师去掉了
  const origin = { filename: '虚构某某电梯工程有限公司全套材料合并扫描件.pdf', pages: [3, 4, 9] };
  const kept = savedMaterials([material('p', '虚构拆分件.pdf', { origin }), DROPPED], {});
  const again = { ready: false, saved: kept, materials: allMaterials(kept, []) };

  it('第一次打开还在读：标题和添加文件一行先显示，画几行骨架，不能添加、不能提交，不提醒缺材料', () => {
    const html = page({ ready: false, saved: null, materials: [] });
    expect(html).toContain('案件里已有的材料');
    expect(html).toContain(READING);
    expect(skeletonRows(html)).toBeGreaterThan(0);
    expect(listTag(html)).toContain('inert=""');
    expect(dropzoneOff(html)).toBe(true);
    expect(canStart(html)).toBe(false);
    expect(html).not.toContain('缺少');
    const done = page();
    expect(skeletonRows(done)).toBe(0);
    expect(listTag(done)).not.toContain('inert=""');
    expect(dropzoneOff(done)).toBe(false);
  });

  it('重新读取时、没读到时：上一次的材料、份数和提醒都在原处，但不能改、不能添加、不能提交', () => {
    const states = [page(again), page({ ...again, loadError: '网络连接失败，请检查网络设置后重试' })];
    for (const html of states) {
      expect(html).toContain('虚构拆分件.pdf');
      expect(html).toContain('从《虚构某某电梯工程有限公司全套材料合并扫描件.pdf》第');
      expect(html).toContain('恢复 虚构旧合同.pdf');
      expect(html).toContain('保留 1 份，去掉 1 份');
      expect(html).toContain('缺少审批表');
      expect(skeletonRows(html)).toBe(0);
      expect(listTag(html)).toContain('inert=""');
      expect(dropzoneOff(html)).toBe(true);
      expect(canStart(html)).toBe(false);
    }
    expect(states[0]).toContain(READING);
    // 没读到的：叠上原因和「重试」，不能放在 inert 的列表里
    expect(states[1]).not.toContain(READING);
    const cover = states[1].slice(states[1].indexOf('</ul>'));
    expect(cover).toContain('网络连接失败');
    expect(cover).toContain('重试');
  });

  it('一份都没留时重新读取，「至少保留一份」照样在', () => {
    const none = savedMaterials([DROPPED], {});
    const html = page({ ready: false, saved: none, materials: [], noneKept: true });
    expect(html).toContain(KEEP_ONE);
    expect(html).toContain('去掉 1 份');
    expect(html).toContain('缺少');
  });
});

describe('新增的材料可能和案件里保留的重复', () => {
  const MERGED = '虚构合并.pdf';
  const added = (filename: string, over: Partial<ParsedFile> = {}) =>
    ({ filename, identified_type: '验收报告', page_count: 1, upload_index: 0, ...over }) as ParsedFile;
  const from = (...pages: number[]) => ({ origin: { filename: MERGED, pages } });
  const kept = (materials: CaseMaterial[], choices: SavedChoices = {}) => keptMaterials(savedMaterials(materials, choices));
  const WHOLE = material('w', MERGED);
  const PARTS = [material('p', '虚构合并(原1-2页).pdf', from(1, 2)), material('q', '虚构合并(原3页).pdf', from(3))];
  const removeHere = (which: string) => `可能和案件里的${which}重复，请核对。是重复的，请移除这里的`;
  const removeThere = (which: string) => `可能和案件里的${which}重复，请核对。是重复的，请去掉案件里的，或移除上面的整个文件`;

  it('同名的提示；案件里那份已去掉的、名称不同的不提示', () => {
    expect(repeatHint(added('虚构报告.pdf'), kept([CONTRACT, TRIED]))).toBe(removeHere('《虚构报告.pdf》'));
    expect(repeatHint(added('虚构报告.pdf'), kept([CONTRACT, TRIED], { d: { included: false } }))).toBeNull();
    expect(repeatHint(added('虚构报告(2).pdf'), kept([CONTRACT, TRIED]))).toBeNull();
    expect(repeatHint(added('虚构报告.pdf'), [])).toBeNull();
  });

  it('案件里是整份，新增的是拆出来的几份：每份都提示，叫律师去掉案件里的', () => {
    for (const part of [added('虚构合并(原1-2页).pdf', from(1, 2)), added('虚构合并(原3页).pdf', from(3))]) {
      expect(repeatHint(part, kept([CONTRACT, WHOLE]))).toBe(removeThere('《虚构合并.pdf》'));
      expect(repeatHint(part, kept([CONTRACT, WHOLE], { w: { included: false } }))).toBeNull();
    }
  });

  it('案件里是拆出来的几份，新增的是整份：写明有几份，去掉的不算', () => {
    const which = '《虚构合并(原1-2页).pdf》等 2 份';
    expect(repeatHint(added(MERGED), kept([CONTRACT, ...PARTS]))).toBe(removeHere(which));
    expect(repeatHint(added(MERGED), kept(PARTS, { p: { included: false } }))).toBe(removeHere('《虚构合并(原3页).pdf》'));
  });

  it('两边都是拆出来的：编了号、换了分界的，页码重叠才提示', () => {
    const again = added('虚构合并(原1-2页)(2).pdf', from(1, 2));
    expect(repeatHint(again, kept(PARTS))).toBe(removeThere('《虚构合并(原1-2页).pdf》'));
    expect(repeatHint(added('虚构合并(原2-3页).pdf', from(2, 3)), kept(PARTS))).toContain('等 2 份');
    expect(repeatHint(added('虚构合并(原4-5页).pdf', from(4, 5)), kept(PARTS))).toBeNull();
    // 页码相同，但不是同一份合并文件拆出来的
    const other = { origin: { filename: '虚构另一份合并.pdf', pages: [1, 2] } };
    expect(repeatHint(added('虚构另一份合并(原1-2页).pdf', other), kept(PARTS))).toBeNull();
  });

  const FILE = new File(['x'], MERGED);
  const uploaded = (parsed: ParsedFile[]) =>
    ({ sources: [FILE], result: { files: parsed, warnings: [] } }) as unknown as UploadSession;
  const HINT = '可能和案件里的';

  it('补充材料页：写在那一份旁边，案件里那份去掉后就没有，不拦提交', () => {
    const files = [added('虚构合并(原1-2页)(2).pdf', from(1, 2)), added('虚构合并(原3-4页).pdf', from(3, 4))];
    const upload = { files: [FILE], pending: [], sending: [], session: uploaded(files), loading: false, error: null };
    const html = (choices: SavedChoices) =>
      page({ saved: savedMaterials([APPROVAL, PARTS[0]], choices), upload, added: files } as unknown as Partial<Supplement>);
    const [first, second] = html({}).split('title="虚构合并(原1-2页)(2).pdf"')[1].split('title="虚构合并(原3-4页).pdf"');
    expect(first).toContain(`${removeThere('《虚构合并(原1-2页).pdf》')}。`);
    expect(second).not.toContain(HINT);
    expect(canStart(html({}))).toBe(true);
    expect(html({ p: { included: false } })).not.toContain(HINT);
  });

  it('上传页没有：拆出来的几份之间不互相提示', () => {
    const upload = {
      files: [FILE],
      pending: [],
      sending: [],
      session: uploaded([added('虚构合并(原1-2页).pdf', from(1, 2)), added('虚构合并(原3页).pdf', from(3))]),
      loading: false,
      error: null,
    };
    const draft = { upload, split: { target: null } };
    const props = { draft, onOpenBranches: () => {} } as unknown as ComponentProps<typeof UploadStep>;
    const html = renderToStaticMarkup(createElement(UploadStep, props));
    expect(html).toContain('虚构合并(原3页).pdf');
    expect(html).not.toContain(HINT);
  });
});

describe('系统不读的材料', () => {
  const settlement = (over: Partial<ParsedFile> = {}) =>
    ({ filename: '虚构结算单.pdf', identified_type: UNREAD_TYPE, page_count: 5, upload_index: 0, ...over }) as ParsedFile;
  /** 「请改正类型」起的那半句 */
  const advice = (...materials: ParsedFile[]) =>
    /请改正类型([^<]*)</.exec(renderToStaticMarkup(createElement(MaterialReminders, { materials })))?.[1];
  const REUPLOAD = '；案件里已有的 PDF 要拆分的，请去掉后重新上传再拆分。';

  it('这次上传的整份多页 PDF 能直接拆；案件里已有的不能拆，写明要重新上传', () => {
    expect(advice(settlement())).toBe('或先拆分。');
    expect(advice(settlement({ upload_index: null }))).toBe(REUPLOAD);
    const other = { filename: '虚构合并.pdf', identified_type: '合同', page_count: 9, upload_index: 0 } as ParsedFile;
    expect(advice(settlement({ upload_index: null }), other)).toBe(REUPLOAD); // 能拆的是别的材料
  });

  it('能直接拆的、案件里已有的都有，两句都写', () => {
    expect(advice(settlement(), settlement({ upload_index: null }))).toBe(`或先拆分${REUPLOAD}`);
  });

  it('拆出来的一份、单页、Word 不用再拆，不叫律师重新上传', () => {
    const origin = { filename: '虚构合并.pdf', pages: [3, 4, 5, 6, 7] };
    for (const upload_index of [0, null]) {
      expect(advice(settlement({ upload_index, origin }))).toBe('。');
      expect(advice(settlement({ upload_index, page_count: 1 }))).toBe('。');
      expect(advice(settlement({ upload_index, filename: '虚构结算单.docx' }))).toBe('。');
    }
  });
});

describe('案件和列表的提示', () => {
  const summary = (over: Partial<CaseSummary>) =>
    ({ status: 'review', changed_since_generated: false, can_reanalyze: false, ...over }) as CaseSummary;

  it('列表：没有分析成功的、要重新生成的都写出来', () => {
    expect(statusHints(summary({}))).toEqual([]);
    expect(statusHints(summary({ generated_before_supplement: true }))).toEqual([
      '重新分析过，请重新生成起诉状',
    ]);
    expect(
      statusHints(summary({ status: 'generated', supplement_failed: true, changed_since_generated: true })),
    ).toEqual(['之后又改过，请重新生成', '补充的材料没有分析成功']);
    expect(statusHints(summary({ supplement_failed: true, failed_contract_choice: { choice: 'merge' } }))).toEqual([
      '改选本案合同没有分析成功',
    ]);
    expect(statusHints(summary({ status: 'failed' }))).toEqual(['请重新上传材料']);
  });

  it('生成过起诉状、又补充过材料的，不算「还没生成起诉状」', () => {
    expect(unfinishedCount([summary({}), summary({ generated_before_supplement: true })])).toBe(1);
  });

  it('等的是补充材料、没有分析成功：提醒不说分析完成；等的是回答断点的按案件状态写', () => {
    const notice = (waitedSupplement: boolean, over: Partial<CaseSummary>): CaseNotice => ({
      ...summary(over),
      waitedSupplement,
    });
    expect(noticeText(notice(true, { supplement_failed: true }))).toMatchObject({
      title: '补充的材料没有分析成功',
      tone: 'failed',
    });
    expect(
      noticeText(notice(true, { supplement_failed: true, failed_contract_choice: { choice: 'merge' } })),
    ).toEqual({
      title: '改选本案合同没有分析成功',
      detail: '案件仍按原来的选择，打开后可以再试',
      tone: 'failed',
    });
    expect(noticeText(notice(true, {})).title).toBe('分析完成');
    expect(noticeText(notice(false, { supplement_failed: true })).title).toBe('分析完成');
    expect(noticeText(notice(false, { supplement_failed: true, status: 'pending' })).title).toBe(
      '有问题等您选择',
    );
  });

  it('案件顶部：写明原因和在哪里再试；起诉状是补充前生成的，叫律师重新生成', () => {
    const notices = (over: Partial<CaseState>, step: 'review' | 'preview' = 'review') => {
      const caseState = { expires_at: 9_999_999_999, generated_version: null, ...over } as CaseState;
      return renderToStaticMarkup(createElement(CaseNotices, { caseState, save: null, step }));
    };
    const failed = { supplement_failed: true, supplement_failure: '模型服务暂时不可用' };
    expect(notices(failed)).toContain('没有分析成功（模型服务暂时不可用），案件还是补充前的样子');
    expect(notices(failed)).toContain('请点「补充材料」');
    expect(notices(failed, 'preview')).toContain('请在「核对信息」一步点「补充材料」');
    expect(notices({ ...failed, supplement_failure: null })).toContain('没有分析成功，案件');
    expect(notices({ generated_before_supplement: true })).toContain('重新分析之前生成的');
    expect(notices({})).not.toMatch(/补充|重新分析/);
    // 没成功的是改选本案合同：写明仍按原来的选择、当时改选的是什么，不叫律师去点「补充材料」
    const rechoosing = { ...failed, failed_contract_choice: { choice: 'single', contract: '虚构订单.pdf' } as const };
    expect(notices(rechoosing)).toContain(
      '上次改选本案合同没有分析成功（模型服务暂时不可用），案件仍按原来的选择。' +
        '当时改选的是：只诉其中一份合同（《虚构订单.pdf》）。要再试，请点「改选」。',
    );
    expect(notices(rechoosing, 'preview')).toContain('请在「核对信息」一步点「改选」');
    expect(notices(rechoosing)).not.toContain('补充');
  });
});
