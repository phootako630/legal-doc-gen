// 本标签页的案件进度：只还给发起案件的账号；换人清掉、没登录时不清；登录状态变化后案件归谁（数据均为虚构）
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import {
  loadCaseSession,
  nextCaseOwner,
  saveAnalyzeSession,
  saveCaseSession,
} from './case-session';

const store = new Map<string, string>();

beforeEach(() => {
  store.clear();
  vi.stubGlobal('sessionStorage', {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
    removeItem: (k: string) => void store.delete(k),
  });
});
afterEach(() => vi.unstubAllGlobals());

it('同一账号读回案件和修改', () => {
  saveCaseSession('jia', 'run-1', { contract_no: '虚构-改' });
  expect(loadCaseSession('jia')).toMatchObject({
    owner: 'jia',
    runId: 'run-1',
    analyzeKey: null,
    edits: { contract_no: '虚构-改' },
  });
  saveAnalyzeSession('jia', 'key-1');
  expect(loadCaseSession('jia')).toMatchObject({ runId: null, analyzeKey: 'key-1' });
});

it('换了账号：不给，并清掉上一个人的记录', () => {
  saveCaseSession('jia', 'run-1', { contract_no: '虚构-改' });
  expect(loadCaseSession('yi')).toBeNull();
  expect(store.size).toBe(0);
});

it('还没登录：不给，但留着等本人重新登录', () => {
  saveCaseSession('jia', 'run-1', { contract_no: '虚构-改' });
  expect(loadCaseSession(null)).toBeNull();
  expect(loadCaseSession('jia')?.edits).toEqual({ contract_no: '虚构-改' });
});

it('没写所属账号的旧记录照常返回，免得更新当天丢修改', () => {
  const [key] = (saveCaseSession('jia', 'run-1', {}), [...store.keys()]);
  store.set(key, JSON.stringify({ runId: 'run-0', analyzeKey: null, edits: { a: '1' }, savedAt: 1 }));
  expect(loadCaseSession('jia')).toMatchObject({ owner: null, runId: 'run-0', edits: { a: '1' } });
});

it('未开启登录（没有账号）时照常读回', () => {
  saveCaseSession(null, 'run-1', {});
  expect(loadCaseSession(null)?.runId).toBe('run-1');
});

it('案件归谁：过期、退出后仍是原来的人，换人登录才变', () => {
  expect(nextCaseOwner(null, null)).toBeNull(); // 打开页面还没登录、未开启登录
  expect(nextCaseOwner(null, 'jia')).toBe('jia');
  expect(nextCaseOwner('jia', null)).toBe('jia');
  expect(nextCaseOwner('jia', 'jia')).toBe('jia');
  expect(nextCaseOwner('jia', 'yi')).toBe('yi');
});
