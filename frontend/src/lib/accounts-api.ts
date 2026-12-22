// 账号管理 API 客户端（仅管理员，后端逐个接口校验角色）：账号列表、邀请、重设链接、停用、改资料、改角色
import type { AccountLinkKind, Person } from './account-links';
import { errorOf, post, type Role } from './auth-api';
import { noteServerError } from './error-report';
import { apiFetch, noteLoginRequired } from './page-account';

export interface Account {
  username: string;
  display_name: string | null;
  phone: string | null;
  role: Role;
  active: boolean;
  last_login_at: number | null;
}

export interface Invite {
  id: string;
  display_name: string;
  phone: string;
  expires_at: number;
  expired: boolean;
}

/** 刚生成的链接：token 只返回这一次，之后只能重新生成 */
export interface IssuedLink {
  id: string;
  kind: AccountLinkKind;
  display_name: string;
  token: string;
  expires_at: number;
}

export interface AccountList {
  accounts: Account[];
  invites: Invite[];
}

async function send(path: string, body: unknown, fallback: string): Promise<Response> {
  const res = await post(`/accounts${path}`, body);
  noteLoginRequired(res);
  if (!res.ok) throw await errorOf(res, fallback);
  return res;
}

export async function fetchAccounts(): Promise<AccountList> {
  const url = '/api/auth/accounts';
  let res: Response;
  try {
    res = await apiFetch(url);
  } catch {
    throw new Error('网络连接失败，请检查网络设置后重试');
  }
  noteLoginRequired(res);
  noteServerError(url, res);
  if (!res.ok) throw await errorOf(res, '读取账号列表失败');
  return res.json() as Promise<AccountList>;
}

export async function createInvites(people: Person[]): Promise<IssuedLink[]> {
  const res = await send('/invites', { people }, '生成邀请链接失败');
  return res.json() as Promise<IssuedLink[]>;
}

export async function renewInvite(id: string): Promise<IssuedLink> {
  const res = await send('/invites/renew', { id }, '重新生成失败');
  return res.json() as Promise<IssuedLink>;
}

export async function revokeInvite(id: string): Promise<void> {
  await send('/invites/revoke', { id }, '作废失败');
}

export async function createResetLink(username: string): Promise<IssuedLink> {
  const res = await send('/reset-link', { username }, '生成重设链接失败');
  return res.json() as Promise<IssuedLink>;
}

export async function saveProfile(username: string, person: Person): Promise<void> {
  await send('/profile', { username, ...person }, '保存失败');
}

export async function setAccountActive(username: string, active: boolean): Promise<void> {
  await send('/active', { username, active }, active ? '启用失败' : '停用失败');
}

export async function setAccountRole(username: string, role: Role): Promise<void> {
  await send('/role', { username, role }, '修改角色失败');
}
