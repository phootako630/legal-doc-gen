// 审核页「联系人」一栏：联系人列表 ⇄ 一行文字「姓名（电话）；姓名（电话）」。律师改的是这行文字，写回时再拆成列表（#276）
import { isUncertainSource } from './ocr-source';
import type { ExtractedFields, FieldValue } from './types';

type Contact = ExtractedFields['contacts'][number];

// LLM 返回的结构不可信：条目本身、name/phone、其 value 都可能是 null 或缺失，
// 必须防御性访问——曾因某条目 name 为 null 直接读 .value 导致审核页整页白屏
type LooseNode = { value?: string | number | null; src?: string | null } | null | undefined;
type LooseContact = { name?: LooseNode; phone?: LooseNode } | null | undefined;

/** 没有取到的姓名或电话在这行文字里的写法 */
const UNKNOWN = '？';

/** 一位联系人的显示文字；姓名电话都拿不到的没有展示价值，返回 null */
function contactText(contact: LooseContact): string | null {
  const name = contact?.name?.value;
  const phone = contact?.phone?.value;
  if (name == null && phone == null) return null;
  return `${name ?? UNKNOWN}（${phone ?? UNKNOWN}）`;
}

/** 字段表里显示的文字；一位都没有时为 null */
export function contactsText(contacts: ExtractedFields['contacts'] | null | undefined): string | null {
  const parts = ((contacts ?? []) as LooseContact[])
    .map(contactText)
    .filter((text) => text !== null);
  return parts.length > 0 ? parts.join('；') : null;
}

const DIGIT = String.raw`[\d０-９]`;
/** 括起来的 3–4 位区号 */
const AREA_CODE = String.raw`[（(]${DIGIT}{3,4}[）)][\s\-－—]*`;
// 电话：可带 + 或括起来的区号，只含数字（半角、全角）、空格和常见分隔符，至少 5 位数字
const PHONE = String.raw`(?:${AREA_CODE})?[+＋]?${DIGIT}(?:[\s\-－—/、]*${DIGIT}){4,}`;
/** 括号里是电话、「？」或空的才算「（电话）」，「张三（项目经理）」这类说明不当成电话 */
const BRACKET = String.raw`[（(]\s*(${PHONE}|[？?])?\s*[）)]`;
/** 「姓名（电话）」 */
const BRACKETED_RE = new RegExp(`^([^（）()]*)${BRACKET}$`);
/** 「姓名 电话」；只写电话的，姓名为空 */
const SPACED_RE = new RegExp(String.raw`^([^\d０-９+＋（）()]*?)[\s：:，,]*(${PHONE})$`);

function split(text: string): { name: string; phone: string } {
  const m = BRACKETED_RE.exec(text) ?? SPACED_RE.exec(text);
  // 认不出写法的整段放进姓名：起诉状照律师写的原样出现，不丢字
  return m ? { name: m[1].trim(), phone: (m[2] ?? '').trim() } : { name: text, phone: '' };
}

/** 一位联系人的前后可能出现的标点，写在正则的 [] 里用；换行也算 */
const EDGE = String.raw`；;，,、。.\n`;
const EDGES_RE = new RegExp(String.raw`^[\s${EDGE}]+|[\s${EDGE}]+$`, 'g');
/** 「（电话）」后面的逗号、顿号、句号才是两位之间的分隔：「张三（项目经理），13800000001」是一位 */
const AFTER_PHONE_RE = new RegExp(String.raw`(${BRACKET})\s*[，,、。.]`, 'g');
/** 用「；」或换行隔开的一段；同一对括号里的不隔开，电话中间换行的还是一位 */
const SEGMENT_RE = /(?:[（(][^（）()]*[）)]|[^；;\n])+/g;

function segments(text: string): string[] {
  return (text.replace(AFTER_PHONE_RE, '$1；').match(SEGMENT_RE) ?? [])
    .map((part) => part.replace(EDGES_RE, ''))
    .filter((part) => part !== '');
}

/** 出处还要核实，且有值；没有值的出处不影响起诉状标不标待核实 */
function isUnverified(node: LooseNode): boolean {
  return node?.value != null && isUncertainSource(node.src ?? '');
}

function isUnverifiedContact(contact: LooseContact): boolean {
  return isUnverified(contact?.name) || isUnverified(contact?.phone);
}

const escapeRe = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/**
 * 从律师改过的文字里找出没改动的原联系人，换成原条目；剩下的文字留给后面拆。先找再拆：原姓名、原电话里本来就可能有
 * 「；」或换行，先拆就对不上了。显示文字长的先找，免得「李四（…）」占了「张三、李四（…）」的后半截；几条显示文字相同时
 * 先用要核实的那条。前后要有标点或到头才算，「小张三（…）」里的「张三（…）」是改过的。
 */
function takeUnchanged(text: string, original: LooseContact[]): (string | Contact)[] {
  const known = original
    .map((contact) => ({ contact, shown: contactText(contact)?.trim() ?? '' }))
    .filter(({ shown }) => shown !== '')
    .sort(
      (a, b) =>
        b.shown.length - a.shown.length ||
        Number(isUnverifiedContact(b.contact)) - Number(isUnverifiedContact(a.contact)),
    );
  const pieces: (string | Contact)[] = [text];
  for (const { contact, shown } of known) {
    // 不用后行断言 (?<=)，原因见 account-links.ts
    const re = new RegExp(String.raw`((?:^|[${EDGE}])\s*)${escapeRe(shown)}(?=\s*(?:$|[${EDGE}]))`);
    for (const [i, piece] of pieces.entries()) {
      const m = typeof piece === 'string' ? re.exec(piece) : null;
      if (!m) continue;
      const before = m.input.slice(0, m.index + m[1].length);
      pieces.splice(i, 1, before, contact as Contact, m.input.slice(m.index + m[0].length));
      break;
    }
  }
  return pieces;
}

/**
 * 律师改过的文字拆回联系人列表，出处写 src；几位之间用「；」、换行，或「（电话）」后面的逗号、顿号、句号隔开。
 * 清空了为空列表，起诉状写【待补充】。
 * 改过的那一位，不管改了哪里，整位算律师核对过，姓名和电话的出处都写 src，不再标待核实：与审核页其他栏一样，
 * 改过就算核对过（见 applyEditMap）。
 * 没改动的那几位沿用 original 里的原样：电话是扫描识别的，改了别人的电话不等于核对过这一位，起诉状仍要标待核实。
 */
export function parseContacts(
  text: string,
  original: ExtractedFields['contacts'] | null | undefined,
  src: string,
): Contact[] {
  const node = (part: string): FieldValue => ({
    value: part === '' || part === UNKNOWN || part === '?' ? null : part,
    src,
  });
  const parse = (part: string): Contact => {
    const { name, phone } = split(part);
    return { name: node(name), phone: node(phone) };
  };
  return takeUnchanged(text, original ?? [])
    .flatMap((piece) => (typeof piece === 'string' ? segments(piece).map(parse) : [piece]))
    .filter((c) => contactText(c) !== null);
}
