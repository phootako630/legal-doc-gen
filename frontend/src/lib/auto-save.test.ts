// 自动保存（#359）：合并提交、失败重试、登录过期后接着存、换人后不发、别处改过时停下并列出没存上的（数据均为虚构）
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  createAutoSave,
  isDirty,
  losesEdits,
  openState,
  retryDelay,
  type Edits,
  type LatestEdits,
  type SaveResult,
} from './auto-save';

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

const FAILED: SaveResult = { type: 'failed' };

/** 假服务器：默认按版本号存；replies 里有的先用 */
function setup(initial = openState(0, {})) {
  const server = { version: initial.version, edits: initial.saved };
  const sent: { version: number; edits: Edits }[] = [];
  const replies: (SaveResult | (() => SaveResult | Promise<SaveResult>))[] = [];
  const conflicts: { latest: LatestEdits; lost: Edits }[] = [];
  const store = (version: number, edits: Edits): SaveResult => {
    if (version !== server.version) return { type: 'conflict', latest: { ...server } };
    server.version += 1;
    server.edits = edits;
    return { type: 'saved', version: server.version };
  };
  const draft = { collect: () => {} };
  const saver = createAutoSave({
    initial,
    send: async (version, edits) => {
      sent.push({ version, edits });
      const reply = replies.shift();
      if (typeof reply === 'function') return reply();
      return reply ?? store(version, edits);
    },
    onChange: () => {},
    onConflict: (latest, lost) => void conflicts.push({ latest, lost }),
    collectDraft: () => draft.collect(),
  });
  return { saver, server, sent, replies, conflicts, store, draft };
}

const settle = () => vi.advanceTimersByTimeAsync(1_000);
const phase = (s: ReturnType<typeof setup>) => s.saver.state().phase;

describe('保存', () => {
  it('连续修改合并成一次提交，带全部修改和所见版本', async () => {
    const t = setup(openState(3, { a: '1' }));
    t.saver.update({ a: '1', b: '2' });
    await vi.advanceTimersByTimeAsync(200);
    t.saver.update({ a: '1', b: '23' });
    expect(phase(t)).toBe('saving');
    await settle();
    expect(t.sent).toEqual([{ version: 3, edits: { a: '1', b: '23' } }]);
    expect(t.saver.state()).toMatchObject({ phase: 'saved', version: 4 });
    expect(losesEdits(t.saver.state())).toBe(false);
  });

  it('正在提交时又改：存完接着存新的，不并发提交', async () => {
    const t = setup();
    let finish = () => {};
    t.replies.push(() => new Promise((r) => (finish = () => r(t.store(0, { a: '1' })))));
    t.saver.update({ a: '1' });
    await settle();
    t.saver.update({ a: '2' });
    await settle();
    expect(t.sent).toHaveLength(1);
    finish();
    await settle();
    expect(t.sent[1]).toEqual({ version: 1, edits: { a: '2' } });
    expect(t.server.edits).toEqual({ a: '2' });
    expect(phase(t)).toBe('saved');
  });

  it('没存上：提示、离开会丢，间隔递增地自动重试，恢复后自己存上', async () => {
    const t = setup();
    t.replies.push(FAILED, FAILED);
    t.saver.update({ a: '1' });
    await settle();
    expect(phase(t)).toBe('retrying');
    expect(losesEdits(t.saver.state())).toBe(true);
    t.saver.update({ a: '12' }); // 等待重试时又改：一起提交
    await vi.advanceTimersByTimeAsync(2_000);
    expect(t.sent).toHaveLength(2);
    await vi.advanceTimersByTimeAsync(5_000);
    expect(t.server.edits).toEqual({ a: '12' });
    expect(phase(t)).toBe('saved');
    expect([1, 2, 3, 4, 5, 9].map(retryDelay)).toEqual([2e3, 5e3, 1e4, 2e4, 3e4, 3e4]);
  });

  it('存上了但响应丢了：重试得到的冲突是自己造成的，不算别处改过', async () => {
    const t = setup();
    t.replies.push(() => {
      t.store(0, { a: '1' });
      return FAILED;
    });
    t.saver.update({ a: '1' });
    await settle();
    t.saver.update({ a: '12' });
    await vi.advanceTimersByTimeAsync(5_000);
    expect(t.conflicts).toEqual([]);
    expect(t.server).toEqual({ version: 2, edits: { a: '12' } });
    expect(phase(t)).toBe('saved');
  });
});

describe('别处改过', () => {
  it('停止保存，交出最新内容和没存上的修改', async () => {
    const t = setup(openState(1, { a: '1', b: '1' }));
    t.store(1, { a: '1', b: '别处改的', c: '一样' });
    t.saver.update({ a: '1', b: '我改的', c: '一样' });
    await settle();
    expect(t.conflicts).toEqual([
      { latest: { version: 2, edits: { a: '1', b: '别处改的', c: '一样' } }, lost: { b: '我改的' } },
    ]);
    t.saver.update({ a: '9' });
    await vi.advanceTimersByTimeAsync(60_000);
    expect(t.sent).toHaveLength(1);
    expect(t.server.version).toBe(2);
  });

  it('正在输入、还没确认的内容也列进没存上的', async () => {
    const t = setup();
    t.store(0, { b: '别处改的' });
    t.draft.collect = () => t.saver.update({ a: '1', d: '输到一半' });
    t.saver.update({ a: '1' });
    await settle();
    expect(t.conflicts[0].lost).toEqual({ a: '1', d: '输到一半' });
  });
});

describe('存不了', () => {
  it('已到期：不再重试，也不再拦着离开', async () => {
    const t = setup();
    t.replies.push({ type: 'expired' });
    t.saver.update({ a: '1' });
    await settle();
    t.saver.update({ a: '2' });
    await vi.advanceTimersByTimeAsync(120_000);
    expect(t.sent).toHaveLength(1);
    expect(phase(t)).toBe('expired');
    expect(losesEdits(t.saver.state())).toBe(false);
    expect(await t.saver.flush()).toBe(false);
  });

  it('登录过期：留着修改不重试，本人重新登录后接着存', async () => {
    const t = setup();
    t.replies.push({ type: 'login' });
    t.saver.update({ a: '1' });
    await settle();
    expect(phase(t)).toBe('login');
    expect(losesEdits(t.saver.state())).toBe(true);
    await vi.advanceTimersByTimeAsync(120_000);
    expect(t.sent).toHaveLength(1);
    t.saver.resume();
    await settle();
    expect(t.server.edits).toEqual({ a: '1' });
    expect(phase(t)).toBe('saved');
  });

  it.each([
    ['saving', true],
    ['retrying', true],
    ['login', true],
    ['conflict', true],
    ['expired', false],
  ] as const)('有修改没存上、状态为 %s：离开会丢？%s', (state, loses) => {
    expect(losesEdits({ ...openState(3, {}, { a: '1' }), phase: state })).toBe(loses);
  });

  it.each(['等待提交', '等待重试', '登录过期'])('%s时换人（stop）：之后什么都不发', async (when) => {
    const t = setup();
    if (when === '等待重试') t.replies.push(FAILED);
    if (when === '登录过期') t.replies.push({ type: 'login' });
    t.saver.update({ a: '1' });
    if (when !== '等待提交') await settle();
    const before = t.sent.length;
    t.saver.stop();
    t.saver.resume();
    t.saver.update({ a: '2' });
    expect(await t.saver.flush()).toBe(false);
    await vi.advanceTimersByTimeAsync(120_000);
    expect(t.sent).toHaveLength(before);
    expect(t.server.version).toBe(0);
  });

  it('提交途中离开案件：结果回来也不再触发任何动作', async () => {
    const t = setup();
    t.replies.push(() => ({ type: 'conflict', latest: { version: 5, edits: {} } }));
    t.saver.update({ a: '1' });
    vi.advanceTimersByTime(500);
    t.saver.stop();
    await settle();
    expect(t.conflicts).toEqual([]);
  });
});

describe('生成、切换案件前先存完（flush）', () => {
  it('没有修改直接通过；有修改不等合并时间，立即存', async () => {
    const t = setup();
    expect(await t.saver.flush()).toBe(true);
    t.saver.update({ a: '1' });
    expect(await t.saver.flush()).toBe(true);
    expect(t.server.edits).toEqual({ a: '1' });
  });

  it('提交途中又改的也要存完', async () => {
    const t = setup();
    t.replies.push(() => {
      t.saver.update({ a: '2' });
      return t.store(0, { a: '1' });
    });
    t.saver.update({ a: '1' });
    expect(await t.saver.flush()).toBe(true);
    expect(t.server.edits).toEqual({ a: '2' });
  });

  it('存不上就返回失败，不会一直等', async () => {
    const t = setup();
    t.replies.push(FAILED);
    t.saver.update({ a: '1' });
    expect(await t.saver.flush()).toBe(false);
    expect(isDirty(t.saver.state())).toBe(true);
  });
});

it('升级前存在浏览器里的修改：打开后自动补存', async () => {
  const t = setup(openState(0, {}, { a: '旧标签页里的' }));
  expect(phase(t)).toBe('saving');
  await settle();
  expect(t.server.edits).toEqual({ a: '旧标签页里的' });
});
