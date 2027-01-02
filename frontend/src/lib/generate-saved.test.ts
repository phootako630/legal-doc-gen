// 生成起诉状：请求的内容与版本号一致；生成期间自己又改就用新内容重来，别处改过就停下（数据均为虚构）
import { expect, it, vi } from 'vitest';
import { CaseChangedError } from './api';
import { openState, type Edits } from './auto-save';
import { generatedCase, generateSaved } from './generate-saved';
import type { CaseState } from './types';

/** 简化的自动保存：flush 把页面上的修改存到「服务器」，版本加一 */
function setup() {
  const server = { version: 3, edits: {} as Edits };
  let state = openState(server.version, server.edits);
  let opened = true;
  let canStore = true;
  const t = {
    server,
    sent: [] as Array<{ version: number; edits: Edits }>,
    type: (edits: Edits) => (state = { ...state, local: edits }),
    leave: () => (opened = false),
    failStore: () => (canStore = false),
    /** 每次请求返回前发生的事 */
    during: [] as Array<() => void>,
  };
  const saver = {
    state: () => state,
    flush: vi.fn(async () => {
      if (!canStore) return false;
      if (state.local !== state.saved) {
        server.version = state.version + 1;
        server.edits = state.local;
        state = { ...state, version: server.version, saved: state.local };
      }
      return true;
    }),
  };
  const request = async (edits: Edits, version: number) => {
    t.sent.push({ version, edits });
    t.during.shift()?.();
    if (version !== server.version) {
      throw new CaseChangedError('已改过', { ...server } as unknown as CaseState);
    }
    return `正文：${JSON.stringify(edits)}`;
  };
  const collectDraft = vi.fn();
  const run = () => generateSaved({ saver, isCurrent: () => opened, collectDraft, request });
  return { ...t, saver, collectDraft, run };
}

/** 生成期间自己又改、并且已经自动存上 */
const editAndStore = (t: ReturnType<typeof setup>, edits: Edits) => () => {
  t.type(edits);
  void t.saver.flush();
};

it('先收下正在输入的、存完，再用存好的内容和它的版本号生成', async () => {
  const t = setup();
  t.collectDraft.mockImplementationOnce(() => t.type({ a: '刚输入的' }));
  expect(await t.run()).toEqual({
    type: 'done',
    version: 4,
    complaint: '正文：{"a":"刚输入的"}',
  });
  expect(t.sent).toEqual([{ version: 4, edits: { a: '刚输入的' } }]);
});

it('生成期间自己又改了：不算别处改过，用新内容重来', async () => {
  const t = setup();
  t.during.push(editAndStore(t, { a: '途中改的' }));
  expect(await t.run()).toMatchObject({ type: 'done', version: 4 });
  expect(t.sent).toEqual([
    { version: 3, edits: {} },
    { version: 4, edits: { a: '途中改的' } },
  ]);
});

it('一直边生成边改：到上限停下，说明原因', async () => {
  const t = setup();
  for (let i = 0; i < 9; i++) t.during.push(editAndStore(t, { a: String(i) }));
  await expect(t.run()).rejects.toThrow('生成期间内容一直在修改');
  expect(t.sent).toHaveLength(3);
});

it('别处改过：停下，交回最新内容', async () => {
  const t = setup();
  const latest = { version: 4, edits: { a: '别处改的' } };
  t.during.push(() => Object.assign(t.server, latest));
  expect(await t.run()).toEqual({ type: 'changed', latest });
  expect(t.sent).toHaveLength(1);
});

it('最后一次机会才遇到别处改过：说的是别处改过，不是一直在改', async () => {
  const t = setup();
  t.during.push(editAndStore(t, { a: '1' }), editAndStore(t, { a: '2' }));
  t.during.push(() => Object.assign(t.server, { version: 9 }));
  expect(await t.run()).toMatchObject({ type: 'changed', latest: { version: 9 } });
});

it('被拒但版本没变：不是自己改的，不重来', async () => {
  const t = setup();
  const latest = { version: 3 } as CaseState;
  const request = vi.fn().mockRejectedValue(new CaseChangedError('不能生成', latest));
  const { saver, collectDraft } = t;
  const outcome = await generateSaved({ saver, collectDraft, isCurrent: () => true, request });
  expect(outcome).toEqual({ type: 'changed', latest });
  expect(request).toHaveBeenCalledTimes(1);
});

it('存不上：不生成', async () => {
  const t = setup();
  t.failStore();
  await expect(t.run()).rejects.toThrow('有修改还没存上');
  expect(t.sent).toEqual([]);
});

it('等待期间离开了案件：结果不再使用', async () => {
  const t = setup();
  t.during.push(t.leave);
  expect(await t.run()).toEqual({ type: 'left' });
});

it('请求失败：原因原样抛出，不重来', async () => {
  const t = setup();
  t.during.push(() => {
    throw new Error('虚构故障');
  });
  await expect(t.run()).rejects.toThrow('虚构故障');
  expect(t.sent).toHaveLength(1);
});

it('生成成功后的案件：记下生成的版本，不再是重新分析之前生成的，改选之前改过的几栏不再要核对', () => {
  const before = {
    run_id: 'a'.repeat(32),
    status: 'review',
    generated_version: null,
    generated_before_supplement: true,
    edits_before_choice: { contract_no: '虚构-改' },
  } as unknown as CaseState;
  expect(generatedCase(before, 4)).toEqual({
    run_id: before.run_id,
    status: 'generated',
    generated_version: 4,
    generated_before_supplement: false,
    edits_before_choice: {},
  });
});
