// 提交补充材料：先存完审核页的修改，再用存完之后的版本；没存上、材料和律师看到的不同都不提交，在别处改过的交出
// 最新内容（数据均为虚构）
import { expect, it, vi } from 'vitest';
import { CaseChangedError } from './api';
import type { LeaveRisk } from './opened-case';
import { submitAfterSaving, submitSaved } from './supplement-submit';
import type { CaseMaterial, CaseState } from './types';

const material = (id: string, over: Partial<CaseMaterial> = {}) =>
  ({ id, filename: `虚构${id}.pdf`, identified_type: '合同', in_case: true, included: true, ...over }) as CaseMaterial;

function setup(risk: LeaveRisk | null = null) {
  const listed = [material('甲'), material('乙')];
  /** listVersion 为空时，读到的列表就是案件此刻的版本 */
  const page = {
    version: 3 as number | null,
    current: true,
    materials: listed.map((m) => ({ ...m })),
    listVersion: null as number | null,
  };
  const options = {
    // 存完版本加一
    settle: vi.fn(async () => {
      if (!risk && page.version !== null) page.version += 1;
      return risk;
    }),
    confirmDiscard: vi.fn(async () => true),
    version: () => page.version,
    isCurrent: () => page.current,
    listed,
    fetchList: vi.fn(async () => ({
      version: page.listVersion ?? page.version ?? 0,
      expires_at: 9,
      materials: page.materials,
    })),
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

it('存的时候换了一页（在别处改过，已载入最新内容）：不问要不要放弃，也不提交', async () => {
  const t = setup(LOST);
  t.options.settle.mockImplementationOnce(async () => {
    t.page.current = false;
    return LOST;
  });
  expect(await t.run()).toEqual({ type: 'left' });
  expect(t.options.confirmDiscard).not.toHaveBeenCalled();
  expect(t.options.send).not.toHaveBeenCalled();
});

it('改选本案合同：同样先存完再提交，不用读材料列表', async () => {
  const t = setup();
  const submit = vi.fn(async () => ({ type: 'started' as const }));
  expect(await submitAfterSaving(t.options, submit)).toEqual({ type: 'started' });
  expect(submit).toHaveBeenCalledExactlyOnceWith(4);
  expect(t.options.fetchList).not.toHaveBeenCalled();
});

it('在别处改过、正在分析：交出最新内容；其他原因照样抛出', async () => {
  const latest = { status: 'analyzing' } as CaseState;
  const t = setup();
  t.options.send.mockRejectedValueOnce(new CaseChangedError('在别处改过', latest));
  expect(await t.run()).toEqual({ type: 'changed', latest });
  t.options.send.mockRejectedValueOnce(new Error('系统正在更新'));
  await expect(t.run()).rejects.toThrow('系统正在更新');
});

it('版本没变、材料多了一份（别处的补充没有分析成功）：不提交，交出新的列表', async () => {
  const t = setup();
  t.page.materials = [...t.page.materials, material('丙', { in_case: false })];
  const list = { version: 4, expires_at: 9, materials: t.page.materials };
  expect(await t.run()).toEqual({ type: 'relisted', list });
  expect(t.options.send).not.toHaveBeenCalled();
});

it('等保存的途中载入了别处的新版本，材料也不同了：不能拿旧列表配新版本提交', async () => {
  const t = setup();
  t.options.settle.mockImplementationOnce(async () => {
    t.page.version = 8;
    t.page.materials = [material('甲')];
    return null;
  });
  expect(await t.run()).toMatchObject({ type: 'relisted', list: { version: 8 } });
  expect(t.options.send).not.toHaveBeenCalled();
});

it('只是保存让版本加一，材料没变：照常提交', async () => {
  const t = setup();
  expect(await t.run()).toEqual({ type: 'started' });
  expect(t.options.fetchList).toHaveBeenCalledOnce();
});

it('版本也变了：照常提交，由后端拒绝并交出最新的案件', async () => {
  const t = setup();
  const latest = { status: 'review', version: 9 } as CaseState;
  t.page.materials = [material('甲')];
  t.page.listVersion = 9;
  t.options.send.mockRejectedValueOnce(new CaseChangedError('在别处改过', latest));
  expect(await t.run()).toEqual({ type: 'changed', latest });
  expect(t.options.send).toHaveBeenCalledExactlyOnceWith(4);
});

it('提交前再读列表：正在分析的交出最新内容，读不到抛原因，途中律师离开了都不提交', async () => {
  const t = setup();
  const latest = { status: 'analyzing' } as CaseState;
  t.options.fetchList.mockRejectedValueOnce(new CaseChangedError('正在分析', latest));
  expect(await t.run()).toEqual({ type: 'changed', latest });
  t.options.fetchList.mockRejectedValueOnce(new Error('读取已有材料失败'));
  await expect(t.run()).rejects.toThrow('读取已有材料失败');
  t.options.fetchList.mockImplementationOnce(async () => {
    t.page.current = false;
    return { version: 6, expires_at: 9, materials: t.page.materials };
  });
  expect(await t.run()).toEqual({ type: 'left' });
  expect(t.options.send).not.toHaveBeenCalled();
});
