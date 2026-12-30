// 补充材料页（#598）：已有材料的去留与类型、和新加的合起来、提交什么；案件和列表里的提示。数据全部虚构
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { CaseNotices } from '@/components/cases/CaseNotices';
import { SupplementStep } from '@/components/upload/SupplementStep';
import type { Supplement } from '@/hooks/useSupplement';
import { noticeText } from './case-watch';
import { statusHints, unfinishedCount } from './case-list';
import { canSplit } from './material-split';
import { materialStatus } from './materials';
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

  it('案件原有的至少留一份：只剩上次没成功加的、新加的都不够', () => {
    expect(noneKept(savedMaterials(ALL, {}))).toBe(false);
    const none: SavedChoices = { a: { included: false }, b: { included: false } };
    expect(noneKept(savedMaterials(ALL, none))).toBe(true);
    expect(noneKept(savedMaterials(ALL, { ...none, c: { included: true } }))).toBe(false);
  });
});

describe('和新加的合起来', () => {
  const saved = savedMaterials(ALL, { b: { included: false }, d: { included: false } });

  it('去掉的不参与：缺什么、名称、提交的都只看保留的和新加的', () => {
    expect(allMaterials(saved, [REPORT]).map((m) => m.filename)).toEqual(['虚构审批表.pdf', '虚构新报告.pdf']);
    expect(materialStatus(allMaterials(saved, [REPORT])).missing).toEqual(['合同']);
    expect(keptNames(saved)).toEqual(['虚构审批表.pdf']);
    expect(supplementRequest(7, saved, [REPORT])).toEqual({
      version: 7,
      kept: [{ id: 'a', identified_type: '审批表' }],
      added: [REPORT],
    });
  });

  it('写明保留、去掉、新加几份，没有的不写', () => {
    expect(countsText(saved, [REPORT, REPORT])).toBe('保留 1 份，去掉 3 份，新加 2 份');
    expect(countsText(savedMaterials([CONTRACT], {}), [])).toBe('保留 1 份');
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

  it('已有的材料没读到：写明原因，可以重试，不能提交', () => {
    const html = page({ saved: null, loadError: '网络连接失败，请检查网络设置后重试' });
    expect(html).toContain('网络连接失败');
    expect(html).toContain('重试');
    expect(canStart(html)).toBe(false);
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
    expect(notices(failed, 'preview')).toContain('回到上一页点「补充材料」');
    expect(notices({ ...failed, supplement_failure: null })).toContain('没有分析成功，案件');
    expect(notices({ generated_before_supplement: true })).toContain('补充材料之前生成的');
    expect(notices({})).not.toContain('补充');
  });
});
