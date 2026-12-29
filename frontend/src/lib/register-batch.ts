// 批量登记：从选中的附件文件名列出各条，改日期、一起指派，以及哪几条还不能保存。只读文件名，不读、不上传文件内容
import { parseAttachmentName } from './attachment-name';
import { looseText, type EntryValues, type Lawyer, type RegisterEntry } from './register';
import { shortDay } from './short-time';

/** 一次最多几条；= 后端 routers/register.py 的 _BATCH_MAX */
export const BATCH_MAX = 100;

export interface BatchRow extends Omit<EntryValues, 'note'> {
  key: number;
  /** 来自哪个附件；手工加的一条为空 */
  file: AttachmentFile | null;
  /** 管理员确认过：编号登记过，是再次要求起诉 */
  repeated: boolean;
  /** 单独改过收到日期，不跟着统一的日期变 */
  ownDay: boolean;
  /** 勾选了，准备一起指派 */
  checked: boolean;
}

/** 认同一个文件用的几项；File 对象本身就符合 */
export type AttachmentFile = Pick<File, 'name' | 'size' | 'lastModified'>;

export interface BatchItem extends EntryValues {
  allow_duplicate: boolean;
}

const nextKey = (rows: BatchRow[]) => Math.max(0, ...rows.map((r) => r.key)) + 1;

function newRow(key: number, day: string, file: AttachmentFile | null): BatchRow {
  const { contract_no, defendant } = file
    ? parseAttachmentName(file.name)
    : { contract_no: '', defendant: '' };
  return {
    key,
    file,
    contract_no,
    defendant,
    received_on: day,
    assignee: null,
    repeated: false,
    ownDay: false,
    checked: false,
  };
}

const sameFile = (a: AttachmentFile, b: AttachmentFile) =>
  a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;

/** 每个附件加一条；重复选的同一个文件跳过，超过上限的不加，都用 hint 说明 */
export function addFiles(
  rows: BatchRow[],
  files: AttachmentFile[],
  day: string,
): { rows: BatchRow[]; hint: string | null } {
  const next = [...rows];
  let again = 0;
  let over = 0;
  for (const file of files) {
    if (next.some((r) => r.file && sameFile(r.file, file))) again += 1;
    else if (next.length >= BATCH_MAX) over += 1;
    else next.push(newRow(nextKey(next), day, file));
  }
  const hints = [
    again > 0 && `${again} 个文件已经在列表里，没有重复添加。`,
    over > 0 && `一次最多登记 ${BATCH_MAX} 条，还有 ${over} 个文件没有添加，请保存后再选。`,
  ].filter(Boolean);
  return { rows: next, hint: hints.join('') || null };
}

export const addBlank = (rows: BatchRow[], day: string): BatchRow[] =>
  rows.length >= BATCH_MAX ? rows : [...rows, newRow(nextKey(rows), day, null)];

/** 改一条；换了合同编号，之前确认过的「再次要求起诉」不再算数；改了日期（选的与统一的相同也算），记下是单独改的 */
export function changeRow(rows: BatchRow[], key: number, change: Partial<BatchRow>): BatchRow[] {
  return rows.map((r) => {
    if (r.key !== key) return r;
    const renumbered = change.contract_no !== undefined && change.contract_no !== r.contract_no;
    return {
      ...r,
      ...change,
      ...(renumbered && { repeated: false }),
      ...(change.received_on !== undefined && { ownDay: true }),
    };
  });
}

/** 改统一的收到日期：单独改过日期的几条不跟着变 */
export const changeDay = (rows: BatchRow[], day: string): BatchRow[] =>
  rows.map((r) => (r.ownDay ? r : { ...r, received_on: day }));

/** 指派给勾选的几条，并取消勾选，接着勾下一批 */
export const assignChecked = (rows: BatchRow[], assignee: string): BatchRow[] =>
  rows.map((r) => (r.checked ? { ...r, assignee, checked: false } : r));

/** 合同编号重复在哪里：已有的登记，或这一批里前面的几条；没重复为空。比法与后端一致 */
function repeatText(rows: BatchRow[], index: number, entries: RegisterEntry[]): string | null {
  const no = looseText(rows[index].contract_no);
  if (!no) return null;
  const registered = entries.filter((e) => looseText(e.contract_no) === no);
  const days = [...new Set(registered.map((e) => e.received_on))].sort();
  if (days.length) return `已登记过（${days.map((d) => shortDay(d)).join('、')}收到）`;
  const before = rows.findIndex((r) => looseText(r.contract_no) === no);
  return before < index ? `与第 ${before + 1} 条编号相同` : null;
}

/**
 * 编号已经不重复的（前面那条移除了、换了编号），把确认过的「再次要求起诉」清掉。勾选框这时已经不显示，留着的话，
 * 别人抢先登记了同一编号，保存时就拦不住
 */
export const dropStaleRepeats = (rows: BatchRow[], entries: RegisterEntry[]): BatchRow[] =>
  rows.map((r, i) =>
    r.repeated && repeatText(rows, i, entries) === null ? { ...r, repeated: false } : r,
  );

/** 一条有什么要处理的 */
export interface RowIssues {
  noDefendant: boolean;
  noNumber: boolean;
  /** 编号重复在哪里；确认过再次要求起诉的也写着，但不拦保存 */
  repeat: string | null;
  /** 选好以后，那位律师的账号停用了 */
  inactive: boolean;
  /** 处理完才能保存 */
  blocked: boolean;
}

export function rowIssues(
  rows: BatchRow[],
  entries: RegisterEntry[],
  lawyers: Lawyer[],
): RowIssues[] {
  return rows.map((r, i) => {
    const noDefendant = !looseText(r.defendant);
    const noNumber = !looseText(r.contract_no);
    const repeat = repeatText(rows, i, entries);
    const inactive = r.assignee !== null && !lawyers.some((l) => l.username === r.assignee);
    const blocked = noDefendant || noNumber || inactive || (repeat !== null && !r.repeated);
    return { noDefendant, noNumber, repeat, inactive, blocked };
  });
}

/** 按列表的顺序提交：后端说「第几条」时与页面上的序号一致 */
export const batchItems = (rows: BatchRow[]): BatchItem[] =>
  rows.map(({ defendant, contract_no, received_on, assignee, repeated }) => ({
    defendant,
    contract_no,
    received_on,
    assignee,
    note: '',
    allow_duplicate: repeated,
  }));

/** 保存后的说明；elsewhere 是收到日期不在现在看的月份里的条数 */
export function savedText(added: number, elsewhere: number): string {
  if (!elsewhere) return `已登记 ${added} 条。`;
  const which = elsewhere === added ? '收到日期' : `其中 ${elsewhere} 条的收到日期`;
  return `已登记 ${added} 条。${which}不在现在看的月份，切换月份可以看到。`;
}
