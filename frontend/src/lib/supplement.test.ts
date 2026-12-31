// 补充材料页（#598）：已有材料的去留与类型、和新增的合起来、提交什么；案件和列表里的提示。数据全部虚构
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { CaseNotices } from '@/components/cases/CaseNotices';
import { MaterialReminders } from '@/components/upload/MaterialReminders';
import { MaterialTable } from '@/components/upload/MaterialTable';
import { SupplementStep } from '@/components/upload/SupplementStep';
import type { Supplement } from '@/hooks/useSupplement';
import { noticeText } from './case-watch';
import { statusHints, unfinishedCount } from './case-list';
import { canSplit } from './material-split';
import { materialStatus, UNREAD_TYPE } from './materials';
import { shortTime } from './short-time';
import {
  allMaterials,
  choicesChanged,
  countsText,
  keptNames,
  KEEP_ONE,
  noneKept,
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

  it('去掉的不参与：缺什么、名称、提交的都只看保留的和新增的', () => {
    expect(allMaterials(saved, [REPORT]).map((m) => m.filename)).toEqual(['虚构审批表.pdf', '虚构新报告.pdf']);
    expect(materialStatus(allMaterials(saved, [REPORT])).missing).toEqual(['合同']);
    expect(keptNames(saved)).toEqual(['虚构审批表.pdf']);
    expect(supplementRequest(7, saved, [REPORT])).toEqual({
      version: 7,
      kept: [{ id: 'a', identified_type: '审批表' }],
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

describe('新增的材料和案件里保留的同名', () => {
  const SAME = '案件里已有同名的材料，请核对是不是同一份。是同一份的，请移除这里的。';
  const added = (filename: string, over: Partial<ParsedFile> = {}) =>
    ({ filename, identified_type: '验收报告', page_count: 1, upload_index: 0, ...over }) as ParsedFile;
  const FILE = new File(['x'], '虚构文件.pdf');
  const uploaded = (parsed: ParsedFile[]) =>
    ({ sources: [FILE], result: { files: parsed, warnings: [] } }) as unknown as UploadSession;
  /** 每份新增材料的名称后面有没有这条提示；savedNames 不给就是上传页 */
  const hinted = (parsed: ParsedFile[], savedNames?: string[]) => {
    const props = {
      title: '新增的文件',
      files: [FILE],
      session: uploaded(parsed),
      sending: [],
      uploaded: true,
      checkContracts: false,
      savedNames,
      onRemove: () => {},
      onChangeType: () => {},
      onSplit: () => {},
      onUndoSplit: () => {},
    };
    const html = renderToStaticMarkup(createElement(MaterialTable, props));
    const starts = parsed.map((f) => html.indexOf(`title="${f.filename}"`));
    return starts.map((start, i) => html.slice(start, starts[i + 1]).includes(SAME));
  };
  const names = (choices: SavedChoices) => keptNames(savedMaterials([CONTRACT, TRIED], choices));

  it('同名的写明要核对；案件里那份已去掉、名称不同的不写；上传页不写', () => {
    expect(hinted([added('虚构报告.pdf')], names({}))).toEqual([true]);
    expect(hinted([added('虚构报告.pdf')], names({ d: { included: false } }))).toEqual([false]);
    expect(hinted([added('虚构报告(2).pdf')], names({}))).toEqual([false]);
    expect(hinted([added('虚构报告.pdf')])).toEqual([false]);
  });

  it('拆出来的几份各看各的', () => {
    const origin = { filename: '虚构合并.pdf', pages: [1] };
    const parts = [added('虚构合同.pdf', { origin }), added('虚构新报告.pdf', { origin })];
    expect(hinted(parts, names({}))).toEqual([true, false]);
  });

  it('补充材料页按保留的那些看，不拦提交', () => {
    const file = added('虚构合同.pdf');
    const upload = { files: [FILE], pending: [], sending: [], session: uploaded([file]), loading: false, error: null };
    const html = (choices: SavedChoices) =>
      page({ saved: savedMaterials([APPROVAL, CONTRACT], choices), upload, added: [file] } as unknown as Partial<Supplement>);
    expect(html({})).toContain(SAME);
    expect(canStart(html({}))).toBe(true);
    expect(html({ b: { included: false } })).not.toContain(SAME);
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
      '补充过材料，请重新生成起诉状',
    ]);
    expect(
      statusHints(summary({ status: 'generated', supplement_failed: true, changed_since_generated: true })),
    ).toEqual(['之后又改过，请重新生成', '补充的材料没有分析成功']);
    expect(statusHints(summary({ status: 'failed' }))).toEqual(['请重新上传材料']);
  });

  it('生成过起诉状、又补充过材料的，不算「还没生成起诉状」', () => {
    expect(unfinishedCount([summary({}), summary({ generated_before_supplement: true })])).toBe(1);
  });

  it('补充没有分析成功：提醒不说分析完成', () => {
    expect(noticeText(summary({ supplement_failed: true }))).toMatchObject({
      title: '补充的材料没有分析成功',
      tone: 'failed',
    });
    expect(noticeText(summary({})).title).toBe('分析完成');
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
    expect(notices({ generated_before_supplement: true })).toContain('补充材料之前生成的');
    expect(notices({})).not.toContain('补充');
  });
});
