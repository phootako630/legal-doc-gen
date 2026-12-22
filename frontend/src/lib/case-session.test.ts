// 本标签页正在做的案件：只还给发起案件的账号；换人清掉、没登录时不清；升级前存的修改何时补存（数据均为虚构）
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import {
  editsToMigrate,
  loadCaseSession,
  nextCaseOwner,
  saveCaseSession,
  type SavedCaseSession,
} from './case-session';

const KEY = 'complaint-case-session';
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

const session = (over: Partial<SavedCaseSession> = {}): SavedCaseSession => ({
  owner: 'jia',
  runId: 'run-1',
  analyzeKey: null,
  edits: null,
  ...over,
});

/** 升级前的页面写下的记录 */
const oldRecord = (over: object = {}) =>
  store.set(
    KEY,
    JSON.stringify({ ...session({ edits: { contract_no: '虚构-改' } }), savedAt: 1, ...over }),
  );

it('同一账号读回正在做的案件或分析', () => {
  saveCaseSession(session());
  expect(loadCaseSession('jia')).toEqual(session());
  const analyzing = session({ runId: null, analyzeKey: 'key-1' });
  saveCaseSession(analyzing);
  expect(loadCaseSession('jia')).toEqual(analyzing);
});

it('换了账号：不给，并清掉上一个人的记录（连同没存上的修改）', () => {
  oldRecord();
  expect(loadCaseSession('yi')).toBeNull();
  expect(store.size).toBe(0);
});

it('还没登录：不给，但留着等本人重新登录', () => {
  saveCaseSession(session());
  expect(loadCaseSession(null)).toBeNull();
  expect(loadCaseSession('jia')?.runId).toBe('run-1');
});

it('升级前存的修改能读回；没写所属账号的更旧记录也返回，由后端把关', () => {
  oldRecord();
  expect(loadCaseSession('jia')?.edits).toEqual({ contract_no: '虚构-改' });
  oldRecord({ owner: undefined });
  expect(loadCaseSession('jia')).toMatchObject({ owner: null, edits: { contract_no: '虚构-改' } });
  oldRecord({ edits: {} });
  expect(loadCaseSession('jia')?.edits).toBeNull();
});

it('未开启登录（没有账号）时照常读回', () => {
  saveCaseSession(session({ owner: null }));
  expect(loadCaseSession(null)?.runId).toBe('run-1');
});

it('补存旧修改：服务器上已有修改的不覆盖，还不能审核的案件不补', () => {
  const old = session({ edits: { contract_no: '虚构-改' } });
  const server = { status: 'review', edits: {}, version: 0 };
  expect(editsToMigrate(old, server)).toEqual({ contract_no: '虚构-改' });
  expect(editsToMigrate(old, { ...server, status: 'generated' })).not.toBeNull();
  expect(editsToMigrate(old, { ...server, edits: { contract_no: '别处改的' }, version: 1 })).toBeNull();
  expect(editsToMigrate(old, { ...server, status: 'pending' })).toBeNull();
  expect(editsToMigrate(session(), server)).toBeNull();
});

it('案件归谁：过期、退出后仍是原来的人，换人登录才变', () => {
  expect(nextCaseOwner(null, null)).toBeNull(); // 打开页面还没登录、未开启登录
  expect(nextCaseOwner(null, 'jia')).toBe('jia');
  expect(nextCaseOwner('jia', null)).toBe('jia');
  expect(nextCaseOwner('jia', 'jia')).toBe('jia');
  expect(nextCaseOwner('jia', 'yi')).toBe('yi');
});
