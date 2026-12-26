// 「同一被告」的测试：哪几条算、什么时候提示、归不归不同律师、提示怎么写。名称、编号均为虚构
import { describe, expect, it } from 'vitest';
import type { MyEntry } from './my-entries';
import { STATUS_ORDER, UNFINISHED, type RegisterEntry } from './register';
import {
  defendantIndex,
  differentLawyers,
  fillingHint,
  groupHint,
  ownHint,
} from './same-defendant';

const NAME = '南京虚构置业有限公司';
const jia = { username: 'jia', name: '虚构甲律师', active: true };
const yi = { username: 'yi', name: '虚构乙律师', active: false };

const entry = (id: string, over: Partial<RegisterEntry> = {}) =>
  ({
    id,
    defendant: NAME,
    contract_no: `AH${id}`,
    received_on: '2026-12-01',
    status: 'not_started',
    assignee: null,
    lawyer: null,
    ...over,
  }) as RegisterEntry;

const ids = (entries: { id: string }[]) => entries.map((e) => e.id);

describe('同一被告', () => {
  it('两条都没完成的互相提示；一条完成后都不提示，点不开', () => {
    const [a, b] = [entry('1'), entry('2')];
    const before = defendantIndex([a, b]);
    expect(ids(before.unfinishedOthers(a))).toEqual(['2']);
    expect(ids(before.unfinishedOthers(b))).toEqual(['1']);

    const done = entry('2', { status: 'ignored' });
    const after = defendantIndex([a, done]);
    for (const e of [a, done]) {
      expect(after.unfinishedOthers(e)).toEqual([]);
      expect(after.groupOf(e.id)).toBeNull();
    }
  });

  it('没完成的四种状态都算，完成的三种都不算', () => {
    const a = entry('a');
    const hinted = STATUS_ORDER.filter((status) => {
      const other = entry('b', { status });
      const { unfinishedOthers } = defendantIndex([a, other]);
      expect(unfinishedOthers(other)).toHaveLength(unfinishedOthers(a).length);
      return unfinishedOthers(a).length;
    });
    expect(hinted).toEqual(UNFINISHED);
  });

  it('不计空格、大小写、全角半角、看不见的字符；多字、少字、分公司的不算', () => {
    const name = '南京虚构（ABC）置业有限公司';
    const same = ['南京虚构(abc)置业有限公司', ' 南京 虚构（ＡＢＣ）置业有限公司\u200b'];
    const different = [`${name}苏州分公司`, '南京虚构（ABC）置业', NAME];
    const all = [...same, ...different].map((defendant, i) => entry(`${i}`, { defendant }));
    expect(ids(defendantIndex(all).unfinishedOf(name))).toEqual(['0', '1']);
    expect(ids(defendantIndex(all).unfinishedOf(name, '0'))).toEqual(['1']);
  });

  it('跨月份也算；点开后没完成的、完成的分开，都是最近收到的在前，点开的那条不置顶', () => {
    const all = [
      entry('done', { received_on: '2026-08-01', status: 'generated' }),
      entry('me', { received_on: '2026-09-30', status: 'expired' }),
      entry('new', { received_on: '2026-12-01' }),
      entry('done2', { received_on: '2026-10-01', status: 'external' }),
      entry('old', { received_on: '2026-07-02' }),
    ];
    const group = defendantIndex(all).groupOf('me');
    expect(group?.entry.id).toBe('me');
    expect(ids(group?.unfinished ?? [])).toEqual(['new', 'me', 'old']);
    expect(ids(group?.finished ?? [])).toEqual(['done2', 'done']);
  });

  it('点开的是最新的一条；登记已删除的点不开', () => {
    const [a, b] = [entry('1', { status: 'in_progress' }), entry('2')];
    expect(defendantIndex([a, b]).groupOf('1')?.entry.status).toBe('in_progress');
    expect(defendantIndex([b, entry('3')]).groupOf('1')).toBeNull();
  });

  it('同一合同登记了两条的也提示：按登记算，不按合同算', () => {
    const [a, b] = [entry('1', { contract_no: 'AH9' }), entry('2', { contract_no: 'AH9' })];
    expect(defendantIndex([a, b]).unfinishedOthers(a)).toHaveLength(1);
  });

  it('没填被告名称的什么都不算', () => {
    const blank = entry('1', { defendant: ' ' });
    const { unfinishedOf } = defendantIndex([blank, entry('2', { defendant: '' })]);
    expect(unfinishedOf('　')).toEqual([]);
  });
});

describe('归不归不同律师', () => {
  it('有人办了的按经办律师，没有的按指派律师；没指派的不算一位', () => {
    const byJia = entry('1', { assignee: jia });
    expect(differentLawyers([byJia, entry('2')])).toEqual([]);
    expect(differentLawyers([byJia, entry('2', { assignee: yi })])).toEqual([jia.name, yi.name]);
    // 指派给乙，实际是甲在办
    expect(differentLawyers([byJia, entry('2', { assignee: yi, lawyer: jia.name })])).toEqual([]);
    const doneByYi = entry('2', { assignee: jia, lawyer: yi.name });
    expect(differentLawyers([byJia, doneByYi])).toEqual([jia.name, yi.name]);
  });
});

describe('提示怎么写', () => {
  it('点开后写明有几条没完成的，含点开的那条', () => {
    const group = defendantIndex([entry('1'), entry('2')]).groupOf('1');
    expect(group && groupHint(group)).toBe(
      `${NAME}有 2 条没完成的登记，可能需要合并起诉，请律师确认。`,
    );
  });

  it('填写登记时写明已有哪几条、经办还是指派，不说应当合并', () => {
    expect(fillingHint([])).toBeNull();
    const text = fillingHint([
      entry('1', { assignee: jia }),
      entry('2', { assignee: jia, lawyer: yi.name }),
      entry('3'),
    ]);
    expect(text).toContain('AH1（指派：虚构甲律师）、AH2（经办：虚构乙律师）、AH3（没指派）。');
    expect(text).toContain('可能需要合并起诉，请律师确认');
    expect(text).toContain('不影响保存');
  });

  it('太多时只列前几条', () => {
    const many = ['1', '2', '3', '4', '5'].map((id) => entry(id));
    expect(fillingHint(many)).toContain('AH3（没指派） 等 5 件。');
    expect(ownHint(many.slice(0, 3))).not.toContain('等');
  });

  it('律师只比分给本人的，另有几件也只数这些', () => {
    // 后端只返回分给本人的（tests/test_register_assignee.py）；别人名下还有的，这里拿不到，也不提
    const own = ['1', '2'].map((id) => entry(id) as unknown as MyEntry);
    const { unfinishedOthers } = defendantIndex(own);
    expect(ownHint(unfinishedOthers(own[0]))).toBe(
      '分给您的起诉要求里，同一被告另有 1 件：AH2。可能需要合并起诉，请您确认。',
    );
    expect(defendantIndex(own.slice(0, 1)).unfinishedOthers(own[0])).toEqual([]);
  });
});
