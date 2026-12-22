// 拆分合并文件：分段的分开 / 并回 / 归入，提交的划分每页恰好归一份，提示与材料列表替换。数据全部虚构
import { describe, expect, it } from 'vitest';
import {
  canSplit,
  initialSections,
  joinSection,
  materialNumber,
  mergeWithPrevious,
  pageList,
  replaceMaterial,
  setSectionType,
  splitAt,
  splitHint,
  startsFromSuggestion,
  toPieces,
  type Section,
} from './material-split';
import type { DocType, ParsedFile } from './types';

const material = (over: Partial<ParsedFile> = {}): ParsedFile => ({
  filename: '案件材料.pdf',
  identified_type: '审批表',
  text: '',
  is_scanned: true,
  page_count: 10,
  pages: [],
  upload_index: 0,
  ...over,
});
const root = (start: number, end: number, type: DocType = '合同'): Section => ({
  start,
  end,
  type,
  joinTo: null,
});

describe('分段', () => {
  it('从某页分开，再取消分开，恢复原样', () => {
    const one = initialSections(material(), []);
    const two = splitAt(one, 4);
    expect(two).toEqual([root(1, 3, '审批表'), root(4, 10, '未知')]);
    expect(mergeWithPrevious(two, 1)).toEqual(one);
    expect(splitAt(two, 4)).toEqual(two); // 已是首页
  });

  it('错放的一页归入所属的材料，提交时同一份带两段页码', () => {
    // 第 6 页是合同的一页，错放在验收报告里
    let s = [root(1, 1, '审批表'), root(2, 4), root(5, 10, '验收报告')];
    s = splitAt(splitAt(s, 6), 7);
    s = joinSection(s, 3, 2);
    s = joinSection(s, 4, 5);
    expect(s.map((x) => materialNumber(s, x))).toEqual([1, 2, 3, 2, 3]);
    expect(toPieces(s)).toEqual([
      { type: '审批表', ranges: [{ start: 1, end: 1 }] },
      { type: '合同', ranges: [{ start: 2, end: 4 }, { start: 6, end: 6 }] },
      { type: '验收报告', ranges: [{ start: 5, end: 5 }, { start: 7, end: 10 }] },
    ]);
  });

  it('可以归入排在后面的材料；被归入的材料再归入别的时，跟着一起走', () => {
    const s = [root(1, 1), root(2, 5, '审批表'), root(6, 10)];
    const joined = joinSection(s, 0, 6);
    expect(toPieces(joined)[1].ranges).toEqual([{ start: 1, end: 1 }, { start: 6, end: 10 }]);
    const chained = joinSection(joined, 2, 2);
    expect(toPieces(chained)).toEqual([
      { type: '审批表', ranges: [{ start: 1, end: 1 }, { start: 2, end: 5 }, { start: 6, end: 10 }] },
    ]);
  });

  it('并掉一段时，归入它的其他段不会落空', () => {
    const s = [root(1, 2), root(3, 5, '验收报告'), root(6, 8, '审批表'), { ...root(9, 10), joinTo: 3 }];
    const merged = mergeWithPrevious(s, 1);
    expect(toPieces(merged)[0].ranges).toEqual([{ start: 1, end: 5 }, { start: 9, end: 10 }]);
    // 上一段正好归入被并掉的这段：合起来自成一份，类型用被归入的那份的
    const back = mergeWithPrevious([{ ...root(1, 2), joinTo: 3 }, root(3, 10, '验收报告')], 1);
    expect(back).toEqual([root(1, 10, '验收报告')]);
  });

  it('任意操作后，提交的划分都恰好覆盖每一页一次', () => {
    let s = initialSections(material({ page_count: 30 }), []);
    for (let i = 0; i < 200; i += 1) {
      const at = (i * 7) % s.length;
      const op = i % 4;
      if (op === 0) s = splitAt(s, ((i * 11) % 30) + 1);
      else if (op === 1) {
        const target = s.filter((x) => x.joinTo === null)[i % s.filter((x) => x.joinTo === null).length];
        s = joinSection(s, at, target.start);
      } else if (op === 2 && i % 3 === 0) s = mergeWithPrevious(s, at);
      else s = setSectionType(s, at, '合同');
      const pages = toPieces(s)
        .flatMap((p) => p.ranges)
        .flatMap((r) => Array.from({ length: r.end - r.start + 1 }, (_, k) => r.start + k))
        .sort((a, b) => a - b);
      expect(pages).toEqual(Array.from({ length: 30 }, (_, k) => k + 1));
    }
  });

  it('重新拆分时恢复上次的划分与律师之后改的类型；没拆过用系统建议', () => {
    const part = (pages: number[], type: DocType) =>
      material({
        identified_type: type,
        page_count: pages.length,
        origin: { filename: '案件材料.pdf', pages },
      });
    const parts = [part([1, 2, 6], '合同'), part([3, 4, 5], '验收报告')];
    expect(initialSections(material(), parts)).toEqual([
      root(1, 2),
      root(3, 5, '验收报告'),
      { ...root(6, 6), joinTo: 1 },
    ]);
    const suggested = [{ start: 1, end: 3, type: '审批表' as const }, { start: 4, end: 10, type: '合同' as const }];
    const merged = material({ suggested_segments: suggested });
    expect(initialSections(merged, [])).toEqual([root(1, 3, '审批表'), root(4, 10)]);
    // 弹窗里「系统已按标题预先分好」只在确实填了系统建议时显示
    expect(startsFromSuggestion(merged, [merged])).toBe(true);
    expect(startsFromSuggestion(merged, parts)).toBe(false);
    expect(startsFromSuggestion(material(), [])).toBe(false);
  });
});

describe('提示与列表', () => {
  it('只有两页以上的 PDF 能拆，拆出来的不再单独拆', () => {
    expect(canSplit(material())).toBe(true);
    expect(canSplit(material({ page_count: 1 }))).toBe(false);
    expect(canSplit(material({ filename: '合同.docx' }))).toBe(false);
    expect(canSplit(material({ origin: { filename: '案件材料.pdf', pages: [1, 2] } }))).toBe(false);
  });

  it('像合并文件、审批表页数异常时提醒，普通材料不提醒', () => {
    const suggested = [{ start: 1, end: 3, type: '审批表' as const }, { start: 4, end: 10, type: '合同' as const }];
    expect(splitHint(material({ suggested_segments: suggested }))).toContain('合并了 2 份材料');
    expect(splitHint(material({ page_count: 60 }))).toContain('这份有 60 页');
    expect(splitHint(material({ page_count: 5 }))).toBeNull();
    expect(splitHint(material({ identified_type: '合同', page_count: 60 }))).toBeNull();
  });

  it('拆分、重新拆分、撤销都在原位置替换，不动别的材料', () => {
    const a = material({ filename: 'a.pdf', upload_index: 0 });
    const m = material({ upload_index: 1 });
    const b = material({ filename: 'b.pdf', upload_index: 2 });
    const parts = ['x.pdf', 'y.pdf'].map((filename) => material({ filename, upload_index: null }));
    const split = replaceMaterial([a, m, b], m, parts);
    expect(split.map((f) => f.filename)).toEqual(['a.pdf', 'x.pdf', 'y.pdf', 'b.pdf']);
    expect(replaceMaterial(split, m, [m])).toEqual([a, m, b]);
  });

  it('页码列表连号合并', () => {
    expect(pageList([2, 3, 4, 9])).toBe('2–4、9');
  });
});
