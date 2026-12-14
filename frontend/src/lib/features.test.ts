// 功能开关读取（#246）：审核工作区开关默认关闭，读不到、旧后端、值不是 true 一律按关闭（审核页照旧弹窗）
import { describe, expect, it } from 'vitest';
import { loadFeatures } from './features';

const json = (body: unknown, status = 200) => async () =>
  new Response(JSON.stringify(body), { status });

describe('loadFeatures', () => {
  it('接口失败、旧后端没有该接口、值不是 true → 审核工作区关闭', async () => {
    const off = { reviewWorkspace: false };
    expect(await loadFeatures(json({ review_workspace: false }))).toEqual(off);
    expect(await loadFeatures(json({ detail: 'Not Found' }, 404))).toEqual(off);
    expect(await loadFeatures(json({}))).toEqual(off);
    expect(await loadFeatures(json({ review_workspace: 'true' }))).toEqual(off);
    expect(
      await loadFeatures(async () => {
        throw new TypeError('Failed to fetch');
      }),
    ).toEqual(off);
    expect(await loadFeatures(async () => new Response('<html>', { status: 200 }))).toEqual(off);
  });

  it('后端打开开关 → 审核工作区打开', async () => {
    expect(await loadFeatures(json({ review_workspace: true }))).toEqual({ reviewWorkspace: true });
  });
});
