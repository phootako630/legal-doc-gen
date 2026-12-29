// 审核页「联系人」一栏：联系人列表 ⇄ 一行文字「姓名（电话）；姓名（电话）」。律师改的是这行文字，写回时再拆成列表（#276）
import type { ExtractedFields, FieldValue } from './types';

type Contact = ExtractedFields['contacts'][number];

// LLM 返回的结构不可信：条目本身、name/phone、其 value 都可能是 null 或缺失，
// 必须防御性访问——曾因某条目 name 为 null 直接读 .value 导致审核页整页白屏
type LooseFieldValue = { value?: string | number | null } | null | undefined;
type LooseContact = { name?: LooseFieldValue; phone?: LooseFieldValue } | null | undefined;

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

// 电话：数字开头或带 + / 区号括号，只含数字、空格和常见分隔符，至少 5 位数字
const PHONE = String.raw`[+＋]?\d(?:[\s\-－—/、]*\d){4,}`;
/** 「姓名（电话）」：括号里是电话或「？」才拆，「张三（项目经理）」这类说明不当成电话 */
const BRACKETED_RE = new RegExp(String.raw`^([^（）()]*)[（(]\s*(${PHONE}|[？?])?\s*[）)]$`);
/** 「姓名 电话」；只写电话的，姓名为空 */
const SPACED_RE = new RegExp(String.raw`^([^\d+＋（）()]*?)[\s：:，,]*(${PHONE})$`);

function split(text: string): { name: string; phone: string } {
  const m = BRACKETED_RE.exec(text) ?? SPACED_RE.exec(text);
  // 认不出写法的整段放进姓名：起诉状照律师写的原样出现，不丢字
  return m ? { name: m[1].trim(), phone: (m[2] ?? '').trim() } : { name: text, phone: '' };
}

/**
 * 律师改过的文字拆回联系人列表，出处写 src；几位之间用「；」或换行隔开。清空了为空列表，起诉状写【待补充】。
 * 没改动的那几位沿用 original 里的原样：电话是扫描识别的，改了别人的电话不等于核对过这一位，起诉状仍要标待核实。
 */
export function parseContacts(
  text: string,
  original: ExtractedFields['contacts'] | null | undefined,
  src: string,
): Contact[] {
  const untouched = new Map((original ?? []).map((c) => [contactText(c), c]));
  const node = (part: string): FieldValue => ({
    value: part === '' || part === UNKNOWN || part === '?' ? null : part,
    src,
  });
  return text
    .split(/[；;\n]/)
    .map((part) => part.trim())
    .filter((part) => part !== '')
    .map((part) => {
      const same = untouched.get(part);
      if (same) return same;
      const { name, phone } = split(part);
      return { name: node(name), phone: node(phone) };
    })
    .filter((c) => contactText(c) !== null);
}
