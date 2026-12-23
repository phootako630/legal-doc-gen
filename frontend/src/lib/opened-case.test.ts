// 离开、替换页面上打开的案件：等保存的途中内容还会变，每一步都要按最新的判断（数据均为虚构）
import { expect, it, vi } from 'vitest';
import { edited, openState, type Edits } from './auto-save';
import type { ConflictNotice } from './conflict-notice';
import { leaveRisk, replaceOpened, settleOpened, type OpenedCase } from './opened-case';
import type { CaseState } from './types';

const LOST: ConflictNotice = { kind: 'edits', lost: { a: '没存上的' } };

/** 打开的案件：flush 存上页面上的修改，存之前先执行 before */
function openCase(runId: string, notices: ConflictNotice[] = []) {
  let state = openState(1, {});
  const c = {
    type: (edits: Edits) => (state = edited(state, edits)),
    expire: () => (state = { ...state, phase: 'expired' as const }),
    canStore: true,
    before: [] as Array<() => void>,
    opened: { runId, notices } as OpenedCase,
  };
  c.opened.saver = {
    state: () => state,
    flush: vi.fn(async () => {
      c.before.shift()?.();
      if (!c.canStore) return false;
      state = openState(state.version + 1, state.local);
      return true;
    }),
  };
  return c;
}

/** 页面上现在打开的案件，可以中途换掉 */
function page(first: OpenedCase | null) {
  const p = { opened: first, cancelled: false, collectDraft: vi.fn() };
  const settle = () =>
    settleOpened({
      current: () => p.opened,
      collectDraft: p.collectDraft,
      cancelled: () => p.cancelled,
    });
  return Object.assign(p, { settle });
}

it('没打开案件、都存上了：离开不丢东西', () => {
  expect(leaveRisk(null)).toBeNull();
  expect(leaveRisk(openCase('甲').opened)).toBeNull();
});

it('有修改没存上优先于没处理的说明；到期的怎么也存不上，不再拦', () => {
  const c = openCase('甲', [LOST]);
  expect(leaveRisk(c.opened)).toEqual({ reason: 'lost', notices: [LOST] });
  c.type({ a: '1' });
  expect(leaveRisk(c.opened)).toEqual({ reason: 'edits' });
  c.expire();
  expect(leaveRisk(c.opened)).toEqual({ reason: 'lost', notices: [LOST] });
});

it('离开前：先收下正在输入的，再存', async () => {
  const c = openCase('甲');
  const p = page(c.opened);
  p.collectDraft.mockImplementationOnce(() => c.type({ a: '刚输入的' }));
  expect(await p.settle()).toBeNull();
  expect(c.opened.saver.state().saved).toEqual({ a: '刚输入的' });
});

it('等保存时又改了：接着存，存完才能离开', async () => {
  const c = openCase('甲');
  const p = page(c.opened);
  c.type({ a: '1' });
  p.collectDraft.mockImplementationOnce(() => {});
  p.collectDraft.mockImplementationOnce(() => c.type({ a: '2' }));
  expect(await p.settle()).toBeNull();
  expect(c.opened.saver.state().saved).toEqual({ a: '2' });
});

it('存不上：不重复存，返回会丢修改', async () => {
  const c = openCase('甲');
  c.type({ a: '1' });
  c.canStore = false;
  expect(await page(c.opened).settle()).toEqual({ reason: 'edits' });
  expect(c.opened.saver.flush).toHaveBeenCalledTimes(1);
});

it('保存时发现别处改过、载入了最新内容：按最新内容的说明判断', async () => {
  const c = openCase('甲');
  const p = page(c.opened);
  c.type({ a: '1' });
  c.canStore = false;
  c.before.push(() => (p.opened = openCase('甲', [LOST]).opened));
  expect(await p.settle()).toEqual({ reason: 'lost', notices: [LOST] });
});

it('已经不离开了：不再收下正在输入的，也不存', async () => {
  const c = openCase('甲');
  c.type({ a: '1' });
  const p = page(c.opened);
  p.cancelled = true;
  expect(await p.settle()).toBeNull();
  expect(p.collectDraft).not.toHaveBeenCalled();
  expect(c.opened.saver.flush).not.toHaveBeenCalled();
});

/** 从列表打开「乙」；confirm 是律师对「仍要离开」的回答 */
function replace(p: ReturnType<typeof page>, id = '乙', confirm = true) {
  const latest = { run_id: id } as CaseState;
  const confirmDiscard = vi.fn(async () => confirm);
  const fetchCase = vi.fn(async () => latest);
  const run = () =>
    replaceOpened({
      id,
      current: () => p.opened,
      settle: p.settle,
      confirmDiscard,
      fetchCase,
      cancelled: () => p.cancelled,
    });
  return { run, confirmDiscard, fetchCase, latest };
}

it('没有会丢的：直接打开', async () => {
  const r = replace(page(openCase('甲').opened));
  expect(await r.run()).toEqual({ type: 'open', caseState: r.latest });
  expect(r.confirmDiscard).not.toHaveBeenCalled();
});

it('会丢东西：先问律师，留下就不打开；答应放弃后不问第二次', async () => {
  const stay = replace(page(openCase('甲', [LOST]).opened), '乙', false);
  expect(await stay.run()).toEqual({ type: 'left' });
  expect(stay.fetchCase).not.toHaveBeenCalled();
  const leave = replace(page(openCase('甲', [LOST]).opened));
  expect(await leave.run()).toMatchObject({ type: 'open' });
  expect(leave.confirmDiscard).toHaveBeenCalledTimes(1);
});

it('取案件的途中又改了、存不上：载入前再问', async () => {
  const c = openCase('甲');
  const r = replace(page(c.opened), '乙', false);
  r.fetchCase.mockImplementationOnce(async () => {
    c.type({ a: '途中改的' });
    c.canStore = false;
    return r.latest;
  });
  expect(await r.run()).toEqual({ type: 'left' });
  expect(r.confirmDiscard).toHaveBeenCalledWith({ reason: 'edits' });
});

it('打开的就是页面上这个：有修改没存上就留着，否则重新取', async () => {
  const c = openCase('甲', [LOST]);
  c.type({ a: '1' });
  c.canStore = false;
  const kept = replace(page(c.opened), '甲');
  expect(await kept.run()).toEqual({ type: 'kept' });
  expect(kept.fetchCase).not.toHaveBeenCalled();
  const again = replace(page(openCase('甲', [LOST]).opened), '甲');
  expect(await again.run()).toMatchObject({ type: 'open' });
  expect(again.confirmDiscard).not.toHaveBeenCalled();
});

it('取案件的途中取消：不载入；取不到：原因原样抛出', async () => {
  const p = page(openCase('甲').opened);
  const r = replace(p);
  r.fetchCase.mockImplementationOnce(async () => {
    p.cancelled = true;
    return r.latest;
  });
  expect(await r.run()).toEqual({ type: 'left' });
  p.cancelled = false;
  r.fetchCase.mockRejectedValueOnce(new Error('虚构故障'));
  await expect(r.run()).rejects.toThrow('虚构故障');
});
