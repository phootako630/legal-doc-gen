// 邀请 / 重设链接与批量邀请的纯函数：从网址读令牌、拼链接、解析粘贴的名单、检查新密码
//
// 令牌放在网址 # 之后：浏览器不会把这一段发给服务器，不进访问日志。

/** 与后端 config.PASSWORD_MIN_LENGTH 一致；后端仍会再校验 */
export const PASSWORD_MIN_LENGTH = 10;

export type AccountLinkKind = 'invite' | 'reset';

export function buildAccountLink(kind: AccountLinkKind, token: string, origin: string): string {
  return `${origin}/#${kind}=${token}`;
}

/** 网址里的令牌；末尾误粘的标点、汉字忽略 */
export function readAccountLinkToken(hash: string): string | null {
  return hash.match(/^#(?:invite|reset)=([A-Za-z0-9_-]+)/)?.[1] ?? null;
}

export interface Person {
  display_name: string;
  phone: string;
}

/** 一次最多邀请的人数，与后端 routers/accounts.py 的 MAX_INVITES_PER_REQUEST 一致；超过时后端整批拒绝 */
export const MAX_INVITES_PER_REQUEST = 50;

// 号码里允许夹空格和短横线，前面可带 +86；两侧不能再接数字，免得从更长的一串里截出一个手机号。
// 不用后行断言 (?<!)：旧版 iOS（微信内置浏览器）不认识，会让整个页面打不开
const PHONE = /(?:^|\D)((?:(?:\+|00)?86[\s-]*)?1[3-9](?:[\s-]*\d){9})(?!\d)/;
// 写错位数的号码也要从姓名里分出来，交给后端指出「第几位的手机号不对」。少于 5 位的当作序号，不算号码
const DIGITS = /\+?\d(?:[\s-]*\d){4,}/;
// 行首的项目符号和序号：- 、1. 、1、 、1) 、(1)
const ORDINAL = /^[\s•*-]*(?:\(?\d{1,2}(?!\d)[\s.)-]*)?/;

/** 认不出是谁的一行：原文和原因。没有姓名、手机号两项，类型上就不能当 Person 提交 */
export interface UnclearLine {
  line: string;
  problem: string;
}

export type ParsedPerson = Person | UnclearLine;

/**
 * 粘贴的名单 → 逐人的姓名和手机号，生成前给管理员核对。每行一位，姓名、手机号谁在前都行；空行忽略。
 * 手机号格式对不对由后端判断。
 */
export function parsePeople(text: string): ParsedPerson[] {
  return text
    .normalize('NFKC')
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const phone = line.match(PHONE)?.[1] ?? line.match(DIGITS)?.[0] ?? '';
      const rest = line.replace(phone, ' ');
      if (phone && DIGITS.test(rest))
        return { line, problem: '这一行有两个号码，请换行，一人一行' };
      const name = rest
        .replace(/[([【]\s*[)\]】]/g, ' ')
        .replace(/[,，、;；:：|]+/g, ' ')
        .trim()
        .replace(ORDINAL, '')
        .replace(/[\s-]+$/, '')
        .replace(/\s+/g, ' ');
      return { display_name: name, phone };
    });
}

/** 名单可以整批提交时返回其中的人；空名单、有认不出的行、人数超过上限时返回 null */
export function invitablePeople(parsed: ParsedPerson[]): Person[] | null {
  const people = parsed.filter((p): p is Person => !('problem' in p));
  const ok = people.length > 0 && people.length === parsed.length && !tooManyPeople(parsed);
  return ok ? people : null;
}

/** 人数超过上限时的提示；没超过返回 null */
export function tooManyPeople(parsed: ParsedPerson[]): string | null {
  if (parsed.length <= MAX_INVITES_PER_REQUEST) return null;
  return `一次最多 ${MAX_INVITES_PER_REQUEST} 位，请分批粘贴（现在有 ${parsed.length} 位）`;
}

/** 新密码的问题；没有问题返回 null */
export function newPasswordProblem(password: string, confirm: string): string | null {
  if (password.length < PASSWORD_MIN_LENGTH) return `密码至少 ${PASSWORD_MIN_LENGTH} 位`;
  if (password !== confirm) return '两次输入的密码不一致';
  return null;
}

/** 秒级时间戳 → 「2026年12月22日 15:30」（北京时间） */
export function formatTime(seconds: number): string {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(new Date(seconds * 1000));
  const get = (type: Intl.DateTimeFormatPartTypes) => parts.find((p) => p.type === type)?.value;
  return `${get('year')}年${Number(get('month'))}月${Number(get('day'))}日 ${get('hour')}:${get('minute')}`;
}
