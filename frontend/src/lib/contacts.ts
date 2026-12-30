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
/**
 * 拆之前，原联系人的显示文字先换成记号（takeUnchanged）。记号是一个私用区字符加「（00000）」，材料里不会有；样子还是
 * 「姓名（电话）」，照样能拆，又不会被原文里的「；」、换行拆坏
 */
const MARK_BASE = 0xe000;
const MARK_PHONE = '（00000）';
const markOf = (index: number) => String.fromCharCode(MARK_BASE + index) + MARK_PHONE;
const MARK = `[\uE000-\uF8FF]${MARK_PHONE}`;
/** 连接词。「和」也是姓，只在 GAP 里算 */
const AND = '(?:以及|及|与|或)';
/** 没改动的联系人前后只多了标点、符号、空格的，仍是没改动；前面多了连接词的也是 */
const ONLY_MARK_RE = new RegExp(
  String.raw`^(?:[^\p{L}\d０-９]|${AND})*(${MARK})[^\p{L}\d０-９]*$`,
  'u',
);
/** 没改动的联系人前面有逗号、顿号、句号就隔开，前面那位没写电话也算：「王五、张三（13800000001）」 */
const BEFORE_MARK_RE = new RegExp(
  String.raw`[，,、。.](?=(?:[^\p{L}\d０-９${EDGE}]|${AND})*${MARK})`,
  'u',
);
/** 序号「1、」「2.」「（3）」「4）」「⑤」「六、」；后面紧跟数字的可能是号码，不算 */
const SERIAL =
  String.raw`(?:[（(]?(?:${DIGIT}{1,2}|[一二三四五六七八九十]{1,2})[.．、)）]|[①-⑳])\s*(?=[^\s\d０-９])`;
/** 一段开头的序号和「以及」；「及」「与」也是姓，不去 */
const PREFIX_RE = new RegExp(String.raw`^(?:${SERIAL})?(?:以及\s*)?`);
const ANY_AND = `(?:${AND}|和)`;
/**
 * 「（电话）」与下一位之间：连接词，空格和符号（不含 EDGE；左引号、左括号归下一位），或什么都没有。连接词紧贴「）」或前后
 * 都有空格才算，「张三（…） 和小明（…）」空格已经隔开，「和小明」是姓名
 */
const GAP = String.raw`(?:${ANY_AND}\s*|\s+${ANY_AND}\s+|[^\p{L}\d０-９\p{Ps}\p{Pi}）)${EDGE}]*)`;
/** 看两位在哪里隔开时用，比 BRACKET 宽：括号里有 5 位以上数字就算电话，可以有分机、遮挡、说明；「（项目经理）」不算 */
const PHONE_NOTE = String.raw`(?:${BRACKET}|[（(](?:[^（）()\d０-９]*${DIGIT}){5}[^（）()]*[）)])`;
/**
 * 下一位的「姓名（电话）」，中间可以有「（项目经理）」这类说明。只有连接词、符号的不算姓名：「张三（号码）和（号码）」是
 * 一位有两个号码。分不清姓名和说明，「张三（号码）备用电话（号码）」会多出一位「备用电话」
 */
const NEXT =
  String.raw`(?!(?:${ANY_AND}\s*)?[（(])[\p{L}\d０-９\p{Ps}\p{Pi}？?\uE000-\uF8FF][^（）()${EDGE}]*` +
  String.raw`(?:[（(][^（）()\d０-９]*[）)]\s*)?${PHONE_NOTE}`;
/**
 * 「；」和换行以外，几位之间的分隔，只在「（电话）」后面才算：逗号、顿号、句号；或后面紧跟着下一位的「姓名（电话）」。
 * 「张三（项目经理），13800000001」「张三（13800000001）项目经理」都是一位
 */
const BETWEEN_RE = new RegExp(
  String.raw`(${PHONE_NOTE})(?:\s*[，,、。.]|${GAP}(?=(?:${SERIAL})?${NEXT}))`,
  'gu',
);
/** 用「；」或换行隔开的一段；同一对括号里的不隔开，电话中间换行的还是一位 */
const SEGMENT_RE = /(?:[（(][^（）()]*[）)]|[^；;\n])+/g;

function segments(text: string): string[] {
  return (text.replace(BETWEEN_RE, '$1；').match(SEGMENT_RE) ?? [])
    .flatMap((part) => part.replace(EDGES_RE, '').replace(PREFIX_RE, '').split(BEFORE_MARK_RE))
    .map((part) => part.replace(EDGES_RE, '').replace(ONLY_MARK_RE, '$1'))
    .filter((part) => part !== '');
}

/** 出处还要核实，且有值；没有值的出处不影响起诉状标不标待核实 */
function isUnverified(node: LooseNode): boolean {
  return node?.value != null && isUncertainSource(node.src ?? '');
}

function isUnverifiedContact(contact: LooseContact): boolean {
  return isUnverified(contact?.name) || isUnverified(contact?.phone);
}

/**
 * 把律师改过的文字拆成一位一段，没改动的原联系人换成原条目。先认再拆：原姓名、原电话里本来就可能有「；」、换行或
 * 另一个「（电话）」，先拆就对不上了。原联系人都换成记号后再拆，记号单独成一段（旁边只多了标点、符号、
 * 连接词、序号也算）才是没改动；「小张三（…）」里的「张三（…）」是改过的，换回原来的文字。显示文字长的先换，免得
 * 「李四（…）」占了「张三、李四（…）」的后半截；几条显示文字相同时先用要核实的那条，每条只用一次。
 */
function takeUnchanged(text: string, original: LooseContact[]): (string | Contact)[] {
  const byText = new Map<string, LooseContact[]>();
  for (const contact of original) {
    const shown = contactText(contact)?.trim();
    if (shown) byText.set(shown, [...(byText.get(shown) ?? []), contact]);
  }
  const known = [...byText.keys()].sort((a, b) => b.length - a.length);
  const marked = known.reduce((rest, shown, i) => rest.split(shown).join(markOf(i)), text);
  return segments(marked).map((part) => {
    const index = known.findIndex((_, i) => markOf(i) === part);
    const same = byText.get(known[index]) ?? [];
    if (same.length > 0) {
      const [contact] = same.splice(Math.max(same.findIndex(isUnverifiedContact), 0), 1);
      return contact as Contact;
    }
    return part.replace(new RegExp(MARK, 'g'), (mark) => known[mark.charCodeAt(0) - MARK_BASE] ?? mark);
  });
}

/**
 * 律师改过的文字拆回联系人列表，出处写 src；几位之间用「；」或换行隔开，别的隔法见 BETWEEN_RE、BEFORE_MARK_RE。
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
    .map((part) => (typeof part === 'string' ? parse(part) : part))
    .filter((c) => contactText(c) !== null);
}
