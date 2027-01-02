// 载入最新内容前没存上的修改；断点作答没被接受时的说明：四种结果、各种取值怎么算「一样」，重新载入后留哪些说明，以及怎么算处理完（数据均为虚构）
import { describe, expect, it } from 'vitest';
import { edited, openState } from './auto-save';
import {
  answerNotice,
  noticesAfterEdit,
  noticesAfterLoad,
  reloadNotice,
  unresolvedLost,
  type ConflictNotice,
} from './conflict-notice';
import type { CaseState, Decisions } from './types';

const latest = (over: Partial<CaseState> = {}, fields: Record<string, unknown> = {}): CaseState =>
  ({
    status: 'review',
    version: 1,
    edits: {},
    extracted_fields: Object.fromEntries(
      Object.entries(fields).map(([k, value]) => [k, { value, src: '' }]),
    ),
    ...over,
  }) as unknown as CaseState;

/** 停在断点、版本没变 */
const asking = (key: string, fields: Record<string, unknown> = {}) =>
  latest({ status: 'pending', version: 0, pending: { field_keys: [key] } as never }, fields);

const answered = (decisions: Decisions) => ({ version: 0, decisions });

it('换成最新内容前列出没存上的修改：没有的、最新内容里已经有的不用说明（#598）', () => {
  const save = openState(1, { contract_no: '虚构-001' });
  const changed = edited(save, { contract_no: '虚构-改', project_site: '虚构路1号' });
  const analyzing = (edits: Record<string, string>) => latest({ status: 'analyzing', edits });
  expect(reloadNotice(changed, analyzing({ contract_no: '虚构-001' }))).toEqual({
    kind: 'edits',
    lost: { contract_no: '虚构-改', project_site: '虚构路1号' },
  });
  expect(reloadNotice(changed, analyzing({ contract_no: '虚构-改' }))).toEqual({
    kind: 'edits',
    lost: { project_site: '虚构路1号' },
  });
  expect(reloadNotice(changed, analyzing({ contract_no: '虚构-改', project_site: '虚构路1号' }))).toBeUndefined();
  expect(reloadNotice(save, analyzing({}))).toBeUndefined();
  expect(reloadNotice(null, analyzing({}))).toBeUndefined();
});

it('还在处理：等有了结果再说', () => {
  const submitted = answered({ payable_ratio: '95%' });
  expect(answerNotice(submitted, latest({ status: 'analyzing', version: 0 }))).toEqual({
    kind: 'waiting',
    submitted,
  });
});

it('版本没变：上一次回答没处理成功，要重新选', () => {
  const pending = asking('payable_ratio');
  expect(answerNotice(answered({ payable_ratio: '95%' }), pending)).toEqual({ kind: 'retry' });
});

it('版本没变但已经在问下一个问题：上一次回答其实生效了，只对照选择', () => {
  const next = asking('payable_ratio', { elevator_qty: '8' });
  expect(answerNotice(answered({ elevator_qty: '8' }), next)).toBeNull();
  expect(answerNotice(answered({ elevator_qty: '10' }), next)).toEqual({
    kind: 'answered',
    lost: { elevator_qty: '10' },
  });
});

it('采用的就是这次选的：不用说明', () => {
  const now = latest({}, { payable_ratio: '95%', elevator_qty: null });
  expect(answerNotice(answered({ payable_ratio: '95%', elevator_qty: null }), now)).toBeNull();
  // 停在下一个断点时也能对照
  const next = latest({ status: 'pending' }, { elevator_qty: '8' });
  expect(answerNotice(answered({ elevator_qty: '8' }), next)).toBeNull();
});

it('采用的不是这次选的：只列出没生效的字段', () => {
  const now = latest({}, { elevator_qty: '8', payable_ratio: '100%', total_amount: 1 });
  const submitted = answered({ elevator_qty: '8', payable_ratio: '95%', total_amount: null });
  expect(answerNotice(submitted, now)).toEqual({
    kind: 'answered',
    lost: { payable_ratio: '95%', total_amount: '' },
  });
});

it.each([
  ['数字与字符串', '894934', 894934, true],
  ['前后空格', ' 95% ', '95%', true],
  ['留空与 null', null, null, true],
  ['留空与空字符串', null, '', true],
  ['留空与 0', null, 0, false],
  ['选了值、采用的是留空', '95%', null, false],
])('取值算不算一样：%s', (_name, chosen, value, same) => {
  const notice = answerNotice(answered({ f: chosen }), latest({}, { f: value }));
  expect(notice === null).toBe(same);
});

it('字段不存在按留空算', () => {
  expect(answerNotice(answered({ f: null }), latest())).toBeNull();
  expect(answerNotice(answered({ f: '8' }), latest())).toEqual({ kind: 'answered', lost: { f: '8' } });
});

it('之后律师又在审核页改过的，以改过的为准', () => {
  const now = latest({ edits: { f: '97%' }, version: 2 }, { f: '95%' });
  expect(answerNotice(answered({ f: '97%' }), now)).toBeNull();
  expect(answerNotice(answered({ f: '95%' }), now)).toEqual({ kind: 'answered', lost: { f: '95%' } });
  const cleared = latest({ edits: { f: '' }, version: 2 }, { f: '95%' });
  expect(answerNotice(answered({ f: null }), cleared)).toBeNull();
});

it('等到结果后重新载入：对照当时的选择', () => {
  const waiting: ConflictNotice[] = [{ kind: 'waiting', submitted: answered({ f: '95%' }) }];
  const still = latest({ status: 'analyzing', version: 0 });
  expect(noticesAfterLoad(waiting, still)).toEqual(waiting);
  expect(noticesAfterLoad(waiting, latest({}, { f: '95%' }))).toEqual([]);
  expect(noticesAfterLoad(waiting, latest({}, { f: '100%' }))).toEqual([
    { kind: 'answered', lost: { f: '95%' } },
  ]);
  expect(noticesAfterLoad(waiting, asking('f'))).toEqual([
    { kind: 'retry' },
  ]);
});

it('没点「知道了」的说明一直留着，同一种的合并；重新选过后不再请律师重选', () => {
  const first: ConflictNotice = { kind: 'answered', lost: { elevator_qty: '10' } };
  const edits: ConflictNotice = { kind: 'edits', lost: { contract_no: '虚构-改' } };
  const submitted = answered({ payable_ratio: '95%' });
  expect(noticesAfterLoad([first, { kind: 'retry' }], latest())).toEqual([first]);
  expect(noticesAfterLoad([first], latest(), { kind: 'waiting', submitted })).toHaveLength(2);
  const second: ConflictNotice = { kind: 'answered', lost: { payable_ratio: '95%' } };
  expect(noticesAfterLoad([first, edits], latest(), second)).toEqual([
    { kind: 'answered', lost: { elevator_qty: '10', payable_ratio: '95%' } },
    edits,
  ]);
});

it.each(['supplement', 'rechoose'] as const)('补充材料、改选没提交的说明（%s）：分析完重新载入后还在，不重复', (kind) => {
  const notice: ConflictNotice = { kind };
  expect(noticesAfterLoad([], latest({ status: 'analyzing' }), notice)).toEqual([notice]);
  expect(noticesAfterLoad([notice], latest())).toEqual([notice]);
  expect(noticesAfterLoad([notice], latest(), notice)).toEqual([notice]);
  expect(unresolvedLost([notice])).toEqual([]); // 没有要重新填的内容，离开不用问
});

describe('离开前还有哪些内容没处理', () => {
  const edits: ConflictNotice = { kind: 'edits', lost: { contract_no: '虚构-改', site: '' } };
  const chosen: ConflictNotice = { kind: 'answered', lost: { payable_ratio: '95%' } };
  const plain: ConflictNotice = { kind: 'edits', lost: {} };
  const waiting: ConflictNotice = { kind: 'waiting', submitted: answered({ f: '1' }) };

  it('只有列出了内容的说明才算', () => {
    expect(unresolvedLost([edits, waiting, chosen])).toEqual([edits, chosen]);
    expect(unresolvedLost([plain, waiting, { kind: 'retry' }])).toEqual([]);
  });

  it('重新填一项去掉一项，不要求填成同样的值；全部填过整条去掉', () => {
    const one = noticesAfterEdit([edits, chosen], {}, { contract_no: '虚构-另一个' });
    expect(one).toEqual([{ kind: 'edits', lost: { site: '' } }, chosen]);
    const filled = { contract_no: '虚构-另一个', site: '虚构工地' };
    expect(noticesAfterEdit(one, { contract_no: '虚构-另一个' }, filled)).toEqual([chosen]);
  });

  it('原来就改过、这次没动的字段不算重新填', () => {
    const before = { contract_no: '别处改的' };
    expect(noticesAfterEdit([edits], before, { ...before, other: '1' })).toEqual([edits]);
  });

  it('改别的字段、没列内容的说明都不受影响', () => {
    const all = [edits, plain, waiting, { kind: 'retry' } as const];
    expect(noticesAfterEdit(all, {}, { other: '1' })).toEqual(all);
    expect(noticesAfterEdit([plain], {}, { contract_no: '1' })).toEqual([plain]);
  });
});

it('选本案合同的，对照实际采用的选择；不同的写明这次选的是什么', () => {
  const chosen = { choice: 'single', contract: 'a.pdf' } as const;
  const submitted = answered({ case_contract: chosen });
  expect(answerNotice(submitted, latest({ version: 1, contract_choice: { ...chosen } }))).toBeNull();
  expect(answerNotice(submitted, latest({ version: 1, contract_choice: { choice: 'unsure' } }))).toEqual({
    kind: 'answered',
    lost: { case_contract: '只诉其中一份合同（《a.pdf》）' },
  });
});
