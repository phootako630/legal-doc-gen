// 盯着本人的案件：什么时候查、什么时候取列表、提醒哪些案件、退出后不留名称（数据均为虚构）
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import {
  createCaseWatch,
  noticeText,
  RETRY_MS,
  WATCH_MS,
  type CaseNotice,
  type CaseWatchState,
} from './case-watch';
import type { CaseSummary, LlmProgress } from './types';

type Status = CaseSummary['status'];

function setup(initial: Record<string, Status> = {}) {
  const server = {
    cases: { ...initial } as Record<string, Status>,
    /** 案件的其他项，同列表接口返回的 */
    more: {} as Record<string, Partial<CaseSummary>>,
    down: false,
  };
  const t = {
    server,
    state: null as unknown as CaseWatchState,
    /** 下一次取列表前先等它 */
    gate: null as Promise<void> | null,
  };
  const fetchCases = vi.fn(async () => {
    const snapshot = Object.entries(server.cases).map(
      ([run_id, status]) =>
        ({ run_id, status, defendant_name: `虚构被告${run_id}`, ...server.more[run_id] }) as CaseSummary,
    );
    await t.gate;
    if (server.down) throw new Error('读取案件列表失败');
    return snapshot;
  });
  const fetchProgress = vi.fn(async (id: string) =>
    server.down ? null : ({ active: server.cases[id] === 'analyzing' } as LlmProgress),
  );
  const watch = createCaseWatch({ fetchCases, fetchProgress, onChange: (s) => (t.state = s) });
  const notices = () => t.state.notices.map((c) => `${c.run_id}:${c.status}`);
  const titles = () => t.state.notices.map((c) => noticeText(c).title);
  return Object.assign(t, { watch, fetchCases, fetchProgress, notices, titles });
}

const tick = (ms = WATCH_MS) => vi.advanceTimersByTimeAsync(ms);

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

it('没有案件在分析：取一次列表，之后什么都不查，已经分析完的不提醒', async () => {
  const t = setup({ a: 'review', b: 'failed' });
  t.watch.start();
  await tick(WATCH_MS * 20);
  expect(t.fetchCases).toHaveBeenCalledTimes(1);
  expect(t.fetchProgress).not.toHaveBeenCalled();
  expect(t.notices()).toEqual([]);
});

it('只查分析中的那几个；有跑完的才重新取列表，提醒一次', async () => {
  const t = setup({ a: 'analyzing', b: 'review' }); // 刷新页面前就在分析的
  t.watch.start();
  await tick(WATCH_MS * 5);
  expect(t.fetchCases).toHaveBeenCalledTimes(1);
  expect(new Set(t.fetchProgress.mock.calls.map((c) => c[0]))).toEqual(new Set(['a']));
  t.server.cases.a = 'review';
  await tick();
  expect(t.fetchCases).toHaveBeenCalledTimes(2);
  expect(t.notices()).toEqual(['a:review']);
  expect(t.state.cases?.map((c) => c.status)).toEqual(['review', 'review']);
  t.fetchProgress.mockClear();
  await tick(WATCH_MS * 5);
  expect(t.fetchProgress).not.toHaveBeenCalled(); // 都结束了：不再查
  t.watch.dismiss('a');
  await t.watch.reload();
  expect(t.notices()).toEqual([]); // 关掉的不再弹
});

it('刚受理的接着盯；几个同时结束都提醒到', async () => {
  const t = setup();
  t.watch.start();
  await tick(0);
  Object.assign(t.server.cases, { a: 'analyzing', b: 'analyzing', c: 'analyzing' });
  for (const id of ['a', 'b', 'c']) t.watch.track(id);
  await tick();
  Object.assign(t.server.cases, { a: 'review', b: 'pending' });
  await tick();
  t.server.cases.c = 'failed';
  await tick();
  expect(t.notices()).toEqual(['a:review', 'b:pending', 'c:failed']);
});

it('取列表的途中才受理的：这份列表里没有它，不能当成已经清除', async () => {
  const t = setup();
  let open = () => {};
  t.gate = new Promise((resolve) => (open = resolve));
  t.watch.start();
  t.server.cases.a = 'analyzing';
  t.watch.track('a');
  open();
  t.gate = null;
  await tick();
  t.server.cases.a = 'review';
  await tick();
  expect(t.notices()).toEqual(['a:review']);
});

it('正看着的案件不查、不提醒；离开后才结束的照样提醒', async () => {
  const t = setup({ a: 'analyzing', b: 'analyzing' });
  t.watch.show('a', false);
  t.watch.start();
  Object.assign(t.server.cases, { a: 'review', b: 'review' });
  await tick();
  expect(t.notices()).toEqual(['b:review']);
  t.watch.show('a', true); // 进度页载入了结果，内容就在眼前
  t.watch.show(null, false);
  await tick(WATCH_MS * 3);
  expect(t.notices()).toEqual(['b:review']);
  t.watch.show('b', true); // 打开了 b：它的提醒收起
  expect(t.notices()).toEqual([]);

  t.server.cases.c = 'analyzing';
  t.watch.track('c');
  t.watch.show('c', false);
  t.server.cases.c = 'failed';
  await tick();
  t.watch.show(null, false); // 结束后、结果载入前离开了进度页
  await tick();
  expect(t.notices()).toEqual(['c:failed']);
});

it('重新分析：原来的失败提醒收起，结束时再提醒', async () => {
  const t = setup({ a: 'analyzing' });
  t.watch.start();
  await tick(0);
  t.server.cases.a = 'failed';
  await tick();
  expect(t.notices()).toEqual(['a:failed']);
  t.server.cases.a = 'analyzing';
  t.watch.track('a');
  expect(t.notices()).toEqual([]);
  t.server.cases.a = 'review';
  await tick();
  expect(t.notices()).toEqual(['a:review']);
});

it('分析结束时已到期清除的不提醒；暂时读不出的也提醒，请律师打开看', async () => {
  const t = setup({ a: 'analyzing', b: 'analyzing' });
  t.watch.start();
  await tick(0);
  delete t.server.cases.a;
  t.server.cases.b = 'unreadable';
  await tick();
  expect(t.notices()).toEqual(['b:unreadable']);
});

it('断网：不当成分析结束，恢复后照样提醒；列表取不到隔久一点再取', async () => {
  const t = setup({ a: 'analyzing' });
  t.watch.start();
  await tick(0);
  t.server.down = true;
  await tick(WATCH_MS * 3);
  expect(t.fetchCases).toHaveBeenCalledTimes(1);
  t.server.cases.a = 'review';
  t.server.down = false;
  t.fetchCases.mockRejectedValueOnce(new Error('读取案件列表失败'));
  await tick();
  expect([t.state.error, t.notices()]).toEqual(['读取案件列表失败', []]);
  await tick(RETRY_MS - 1);
  expect(t.fetchCases).toHaveBeenCalledTimes(2);
  await tick(1);
  expect([t.state.error, t.notices()]).toEqual([null, ['a:review']]);
});

it('退出、登录过期：提醒与名称立即清掉，不再查；途中的结果也不用。本人回来后再提醒', async () => {
  const t = setup({ a: 'analyzing', b: 'analyzing' });
  t.watch.start();
  await tick(0);
  t.server.cases.a = 'review';
  await tick();
  expect(t.notices()).toEqual(['a:review']);

  let open = () => {};
  t.gate = new Promise((resolve) => (open = resolve));
  void t.watch.reload();
  t.watch.stop();
  expect(t.state).toEqual({ cases: null, loading: false, error: null, notices: [] });
  open();
  t.gate = null;
  t.fetchProgress.mockClear();
  t.server.cases.b = 'failed'; // 停下期间结束的
  await tick(WATCH_MS * 5);
  expect(t.state.cases).toBeNull();
  expect(t.fetchProgress).not.toHaveBeenCalled();

  t.watch.start();
  await tick(0);
  expect(t.notices().sort()).toEqual(['a:review', 'b:failed']);
});

it('文案：完成、等您选择、失败不同；失败的说明能不能重新分析', () => {
  const text = (status: Status, can_reanalyze = false) => {
    const { title, detail } = noticeText({ status, can_reanalyze } as CaseNotice);
    return `${title}，${detail}`;
  };
  expect(text('review')).toBe('分析完成，可以核对了');
  expect(text('pending')).toBe('有问题等您选择，回答后系统接着分析');
  expect(text('failed', true)).toBe('分析失败，打开后可以重新分析');
  expect(text('failed')).toBe('分析失败，请重新上传材料');
});

it('刷新后第一次没取到列表：隔一会儿再取，直到取到，分析结束照样提醒', async () => {
  const t = setup({ a: 'analyzing' });
  t.server.down = true;
  t.watch.start();
  await tick(WATCH_MS * 3);
  expect(t.fetchCases).toHaveBeenCalledTimes(4); // 每 WATCH_MS 一次，不更频繁
  t.server.down = false;
  await tick();
  t.server.cases.a = 'review';
  await tick();
  expect(t.notices()).toEqual(['a:review']);
  t.fetchCases.mockClear();
  await tick(RETRY_MS * 3);
  expect(t.fetchCases).not.toHaveBeenCalled();
});

it('取到过列表、后来没取到：没有案件在分析也接着重试，间隔久一点；取到就停', async () => {
  const t = setup({ a: 'review' });
  t.watch.start();
  await tick(0);
  t.server.down = true;
  await t.watch.reload();
  t.fetchCases.mockClear();
  await tick(RETRY_MS - 1);
  expect(t.fetchCases).not.toHaveBeenCalled();
  t.server.down = false;
  await tick(RETRY_MS * 4);
  expect(t.fetchCases).toHaveBeenCalledTimes(1);
  expect(t.state.error).toBeNull();
});

it('没取到列表时退出、登录过期：不再重试', async () => {
  const t = setup();
  t.server.down = true;
  t.watch.start();
  await tick(0);
  t.watch.stop();
  await tick(RETRY_MS * 3);
  expect(t.fetchCases).toHaveBeenCalledTimes(1);
});

it('作答没送到：正看着报错的不提醒；已经离开、之后才失败的照样提醒', async () => {
  const t = setup({ a: 'pending', b: 'pending' });
  t.watch.start();
  await tick(0);
  t.watch.show('a', true);
  t.watch.track('a');
  t.watch.recheck('a');
  await tick(0);
  t.watch.show(null, false);
  t.watch.track('b');
  t.watch.recheck('b');
  await tick(WATCH_MS * 3);
  expect(t.notices()).toEqual(['b:pending']);
});

it('答复丢了、后端其实在分析：以列表为准接着盯，离开后结束照样提醒', async () => {
  const t = setup({ a: 'failed', b: 'pending' });
  t.watch.start();
  await tick(0);
  t.server.cases.a = 'analyzing'; // 重新分析的答复丢了
  t.watch.recheck();
  t.watch.show('b', true); // 断点作答的答复丢了，律师还在这一页
  t.watch.track('b');
  t.server.cases.b = 'analyzing';
  t.watch.recheck('b');
  await tick(0);
  t.watch.show(null, false);
  Object.assign(t.server.cases, { a: 'review', b: 'review' });
  await tick();
  expect(t.notices().sort()).toEqual(['a:review', 'b:review']);
});

// 回答断点不清掉 supplement_failed：上次补充没成功的，之后每次分析结束它都为真（#625）
const NOT_SUPPLEMENTED = '补充的材料没有分析成功';

it('补充没成功后又回答断点：按案件实际状态提醒；再补充又没成功的，照样说没有分析成功', async () => {
  const t = setup({ a: 'pending' });
  t.watch.start();
  await tick(0);
  const run = async (supplementing: boolean, status: Status) => {
    t.server.cases.a = 'analyzing';
    t.server.more.a = { supplementing, supplement_failed: false };
    t.watch.track('a', supplementing);
    await tick();
    t.server.cases.a = status;
    t.server.more.a = { supplementing: false, supplement_failed: true };
    await tick();
    return t.titles();
  };
  expect(await run(true, 'pending')).toEqual([NOT_SUPPLEMENTED]);
  expect(await run(false, 'pending')).toEqual(['有问题等您选择']); // 又停在下一个断点，或这次没处理成功
  expect(await run(false, 'review')).toEqual(['分析完成']);
  expect(await run(true, 'review')).toEqual([NOT_SUPPLEMENTED]);
});

it('刷新页面后、或在另一个页面发起的：从列表得知这次在跑什么', async () => {
  const t = setup({ a: 'analyzing', b: 'analyzing' });
  t.server.more = { a: { supplementing: true }, b: { supplementing: false } };
  t.watch.start();
  await tick(0);
  Object.assign(t.server.cases, { a: 'review', b: 'review' });
  t.server.more = { a: { supplement_failed: true }, b: { supplement_failed: true } };
  await tick();
  expect(t.titles()).toEqual([NOT_SUPPLEMENTED, '分析完成']);
});

it('提醒还没看时重新取列表、退出再登录：这次等的是什么都不丢', async () => {
  const t = setup({ a: 'analyzing', b: 'analyzing' });
  t.server.more = { a: { supplementing: true }, b: { supplementing: false } };
  t.watch.start();
  await tick(0);
  Object.assign(t.server.cases, { a: 'review', b: 'review' });
  t.server.more = { a: { supplement_failed: true }, b: { supplement_failed: true } };
  await tick();
  await t.watch.reload();
  expect(t.titles()).toEqual([NOT_SUPPLEMENTED, '分析完成']);
  t.watch.stop();
  t.watch.start();
  await tick(0);
  expect(t.titles()).toEqual([NOT_SUPPLEMENTED, '分析完成']);
});

/** 补充没成功的提醒还没看，案件之后变成 next（中途没见过「分析中」），重新取列表后的提醒 */
const reloadedAfterFailure = async (before: Status, ...next: Status[]) => {
  const t = setup({ a: 'analyzing' });
  t.server.more.a = { supplementing: true };
  t.watch.start();
  await tick(0);
  t.server.cases.a = before;
  t.server.more.a = { supplement_failed: true };
  await tick();
  expect(t.titles()).toEqual([NOT_SUPPLEMENTED]);
  for (const status of next) {
    t.server.cases.a = status;
    await t.watch.reload();
  }
  return t.titles();
};

it('补充没成功的提醒还没看，断点在别处答完了：提醒改成分析完成', async () => {
  expect(await reloadedAfterFailure('pending', 'review')).toEqual(['分析完成']);
});

it('提醒还没看，只是在别处生成了起诉状、或一时读不出：没有又分析一次，仍说没有分析成功', async () => {
  expect(await reloadedAfterFailure('review', 'generated')).toEqual([NOT_SUPPLEMENTED]);
  expect(await reloadedAfterFailure('pending', 'unreadable', 'pending')).toEqual([NOT_SUPPLEMENTED]);
});

it('取列表的途中又发起了另一种：以发起时记下的为准，不被旧列表改掉', async () => {
  const t = setup({ a: 'analyzing' }); // 正在处理断点作答
  t.server.more.a = { supplementing: false };
  t.watch.start();
  await tick(0);
  let open = () => {};
  t.gate = new Promise((resolve) => (open = resolve));
  void t.watch.reload();
  t.watch.track('a', true); // 作答跑完，接着补充了材料
  open();
  t.gate = null;
  await tick();
  t.server.cases.a = 'review';
  t.server.more.a = { supplement_failed: true };
  await tick();
  expect(t.titles()).toEqual([NOT_SUPPLEMENTED]);
});
