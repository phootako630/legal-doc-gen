// 提交补充材料：先存完审核页的修改，再用存完之后的版本；没存上不提交，在别处改过的交出最新内容（数据均为虚构）
import { expect, it, vi } from 'vitest';
import { CaseChangedError } from './api';
import type { LeaveRisk } from './opened-case';
import { submitSaved } from './supplement-submit';
import type { CaseState } from './types';

function setup(risk: LeaveRisk | null = null) {
  const page = { version: 3 as number | null, current: true };
  const options = {
    // 存完版本加一
    settle: vi.fn(async () => {
      if (!risk && page.version !== null) page.version += 1;
      return risk;
    }),
    confirmDiscard: vi.fn(async () => true),
    version: () => page.version,
    isCurrent: () => page.current,
    send: vi.fn<(version: number) => Promise<void>>(async () => {}),
  };
  return { page, options, run: () => submitSaved(options) };
}
const LOST: LeaveRisk = { reason: 'lost', notices: [{ kind: 'edits', lost: { contract_no: '虚构-改' } }] };

it('先存完，用存完之后的版本提交', async () => {
  const t = setup();
  expect(await t.run()).toEqual({ type: 'started' });
  expect(t.options.send).toHaveBeenCalledExactlyOnceWith(4);
});

it('修改没存上：不提交，也不问要不要放弃', async () => {
  const t = setup({ reason: 'edits' });
  await expect(t.run()).rejects.toThrow('有修改还没存上');
  expect(t.options.confirmDiscard).not.toHaveBeenCalled();
  expect(t.options.send).not.toHaveBeenCalled();
});

it('有没生效的内容还没处理：先问律师，留下就不提交', async () => {
  const t = setup(LOST);
  t.options.confirmDiscard.mockResolvedValueOnce(false);
  expect(await t.run()).toEqual({ type: 'left' });
  expect(t.options.send).not.toHaveBeenCalled();
  expect(await t.run()).toEqual({ type: 'started' });
});

it('等保存的途中律师离开了、案件关掉了：不提交', async () => {
  const left = setup();
  left.page.current = false;
  expect(await left.run()).toEqual({ type: 'left' });
  const closed = setup();
  closed.page.version = null;
  expect(await closed.run()).toEqual({ type: 'left' });
  expect(left.options.send).not.toHaveBeenCalled();
  expect(closed.options.send).not.toHaveBeenCalled();
});

it('在别处改过、正在分析：交出最新内容；其他原因照样抛出', async () => {
  const latest = { status: 'analyzing' } as CaseState;
  const t = setup();
  t.options.send.mockRejectedValueOnce(new CaseChangedError('在别处改过', latest));
  expect(await t.run()).toEqual({ type: 'changed', latest });
  t.options.send.mockRejectedValueOnce(new Error('系统正在更新'));
  await expect(t.run()).rejects.toThrow('系统正在更新');
});
