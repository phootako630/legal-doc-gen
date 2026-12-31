// 补充材料页（#598）：已有材料的去留与类型、和新增的合起来、提交什么；案件和列表里的提示。数据全部虚构
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { CaseNotices } from '@/components/cases/CaseNotices';
import { MaterialReminders } from '@/components/upload/MaterialReminders';
import { SupplementStep } from '@/components/upload/SupplementStep';
import type { Supplement } from '@/hooks/useSupplement';
import { noticeText } from './case-watch';
import { statusHints, unfinishedCount } from './case-list';
import { canSplit } from './material-split';
import { materialStatus, UNREAD_TYPE } from './materials';
import { shortTime } from './short-time';
import {
  allMaterials,
  alreadyListed,
  choicesChanged,
  countsText,
  keptNames,
  KEEP_ONE,
  noneKept,
  savedMaterials,
  supplementRequest,
  type SavedChoices,
  withSent,
} from './supplement';
import type { CaseMaterial, CaseState, CaseSummary, ParsedFile } from './types';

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

describe('没收到答复的那次提交，新增的材料是不是已在列表里', () => {
  const file = (filename: string, over: Partial<ParsedFile> = {}) =>
    ({ filename, identified_type: '合同', detected_type: '合同', is_scanned: false, page_count: 3, origin: null, text: '虚构正文', ...over }) as ParsedFile;
  const ADDED = [file('虚构新合同.pdf'), file('虚构补充协议.pdf', { identified_type: '补充协议' })];
  const FIRST = material('n1', '虚构新合同.pdf');
  const SECOND = material('n2', '虚构补充协议.pdf', { identified_type: '补充协议', in_case: false });
  const IN_CASE = [APPROVAL, CONTRACT];
  /** 案件里原来有两份；sent 是没收到答复的那次提交的，默认就是现在新增的这些 */
  const listed = (added: ParsedFile[], more: CaseMaterial[], sent: ParsedFile[] = added) =>
    alreadyListed(added, [...IN_CASE, ...more], withSent([], sent, IN_CASE));

  it('全在才算；只在一部分、一份都没有、没有这样的提交、没有新增的都不算', () => {
    expect(listed(ADDED, [FIRST, SECOND])).toBe(true);
    expect(listed(ADDED, [FIRST])).toBe(false);
    expect(listed(ADDED, [])).toBe(false);
    expect(listed(ADDED, [FIRST, SECOND], [])).toBe(false);
    expect(listed([], [FIRST])).toBe(false);
  });

  it('案件里原来就有同名的：不算送到；多出一份、后端编了号的才算', () => {
    const same = [file('虚构合同.pdf')];
    expect(listed(same, [])).toBe(false);
    expect(listed(same, [material('n1', '虚构合同(2).pdf')])).toBe(true);
    expect(listed(same, [material('n1', '虚构合同(旧).pdf')])).toBe(false);
  });

  it('名称一样、页数或类型等对不上的是另一份；一份只对一份', () => {
    expect(listed([file('虚构新合同.pdf', { page_count: 9 })], [FIRST])).toBe(false);
    expect(listed([file('虚构新合同.pdf', { identified_type: '战略合同' })], [FIRST])).toBe(false);
    const part = (pages: number[]) => ({ origin: { filename: '虚构合并.pdf', pages } });
    expect(listed([file('虚构新合同.pdf', part([1, 2]))], [material('n1', '虚构新合同.pdf', part([1, 2]))])).toBe(true);
    expect(listed([file('虚构新合同.pdf', part([1, 2]))], [material('n1', '虚构新合同.pdf', part([3, 4]))])).toBe(false);
    expect(listed([file('虚构新合同.pdf'), file('虚构新合同(2).pdf')], [FIRST])).toBe(false);
  });

  it('换成同名、同页数、同类型的另一份：不当成提交过的那份', () => {
    const scan = (file_id: string) => file('虚构新合同.pdf', { file_id, is_scanned: true, text: '' });
    const arrived = [material('n1', '虚构新合同.pdf', { is_scanned: true })];
    expect(listed([scan('f1')], arrived)).toBe(true);
    expect(listed([scan('f2')], arrived, [scan('f1')])).toBe(false);
    // Word 没有 file_id，按文字分；缺 file_id 和写成 null 是一回事
    const word = (text: string, over: Partial<ParsedFile> = {}) => file('虚构新合同.docx', { text, page_count: 1, ...over });
    const saved = [material('n1', '虚构新合同.docx', { page_count: 1 })];
    expect(listed([word('旧稿')], saved, [word('旧稿', { file_id: null })])).toBe(true);
    expect(listed([word('新稿')], saved, [word('旧稿')])).toBe(false);
  });

  it('两次没收到答复的合起来算；每份只在它提交之后多出来的里面找', () => {
    const once = withSent([], [ADDED[0]], IN_CASE);
    const twice = withSent(once, ADDED, IN_CASE);
    expect(alreadyListed(ADDED, [...IN_CASE, FIRST, SECOND], once)).toBe(false);
    expect(alreadyListed(ADDED, [...IN_CASE, FIRST, SECOND], twice)).toBe(true);
    // 第一次的已在案件里，换成同名的另一份再提交又没收到答复：列表里那份是换之前的
    const replaced = file('虚构新合同.pdf', { text: '另一份' });
    const sent = withSent(once, [replaced], [...IN_CASE, FIRST]);
    expect(alreadyListed([replaced], [...IN_CASE, FIRST], sent)).toBe(false);
    expect(alreadyListed([replaced], [...IN_CASE, FIRST, material('n2', '虚构新合同(2).pdf')], sent)).toBe(true);
    // 原样再点，后来又没收到答复：仍按第一次提交时的列表找
    expect(alreadyListed([ADDED[0]], [...IN_CASE, FIRST], withSent(once, [ADDED[0]], [...IN_CASE, FIRST]))).toBe(true);
  });
});

describe('补充材料页', () => {
  const page = (over: Partial<Supplement> = {}) => {
    const saved = savedMaterials([APPROVAL, CONTRACT], {});
    const supplement = {
      saved,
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
  const skeletonRows = (html: string) => html.split('size-7').length - 1;

  it('还在读：标题和添加文件一行先显示，但不能添加、不能提交；原来有几份就占几行', () => {
    const html = page({ saved: null, placeholderRows: 4 });
    expect(html).toContain('案件里已有的材料');
    expect(html).toContain('aria-label="正在读取已有的材料"');
    expect(skeletonRows(html)).toBe(4);
    expect(dropzoneOff(html)).toBe(true);
    expect(dropzoneOff(page())).toBe(false);
    expect(canStart(html)).toBe(false);
  });

  it('已有的材料没读到：写明原因，可以重试，不能提交；占的高度不变', () => {
    const html = page({ saved: null, loadError: '网络连接失败，请检查网络设置后重试', placeholderRows: 4 });
    expect(skeletonRows(html)).toBe(4);
    expect(html).not.toContain('正在读取已有的材料');
    expect(html).toContain('网络连接失败');
    expect(html).toContain('重试');
    expect(canStart(html)).toBe(false);
  });

  it('重新读取时、没读到时，缺材料的提醒按上一次的材料先留着；第一次打开还没有材料，不提醒', () => {
    const materials = allMaterials(savedMaterials([CONTRACT], {}), []);
    expect(page({ saved: null, placeholderRows: 1, materials })).toContain('缺少审批表');
    expect(page({ saved: null, placeholderRows: 1, materials, loadError: '网络连接失败' })).toContain('缺少审批表');
    expect(page({ saved: null, placeholderRows: 3, materials: [] })).not.toContain('缺少');
    expect(page({ saved: savedMaterials([CONTRACT], { b: { included: false } }), materials: [] })).toContain('缺少');
  });
});

describe('系统不读的材料', () => {
  const settlement = (over: Partial<ParsedFile> = {}) =>
    ({ filename: '虚构结算单.pdf', identified_type: UNREAD_TYPE, page_count: 5, upload_index: 0, ...over }) as ParsedFile;
  /** 「请改正类型」起的那半句 */
  const advice = (...materials: ParsedFile[]) =>
    /请改正类型([^<]*)</.exec(renderToStaticMarkup(createElement(MaterialReminders, { materials })))?.[1];
  const REUPLOAD = '；几份材料合在一份 PDF 里的，请去掉后重新上传再拆分。';

  it('这次上传的整份多页 PDF 能直接拆；案件里已有的不能拆，写明要重新上传', () => {
    expect(advice(settlement())).toBe('或先拆分。');
    expect(advice(settlement({ upload_index: null }))).toBe(REUPLOAD);
    const other = { filename: '虚构合并.pdf', identified_type: '合同', page_count: 9, upload_index: 0 } as ParsedFile;
    expect(advice(settlement({ upload_index: null }), other)).toBe(REUPLOAD); // 能拆的是别的材料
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
