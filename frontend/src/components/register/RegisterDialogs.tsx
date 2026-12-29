// 起诉登记表的弹窗：新增、批量登记、补登记、编辑、核对案件、指派记录、同一被告的登记、把案件关联到已有登记，以及它们保存时的处理
import { useEffect } from 'react';
import {
  assigneeChoices,
  entryValues,
  type EntryValues,
  type Register,
  type RegisterCase,
  type RegisterEntry,
} from '@/lib/register';
import type { DefendantIndex } from '@/lib/same-defendant';
import { addEntries, addEntry, dismissCase, linkCase, updateEntry } from '@/lib/register-api';
import { savedText, type BatchItem } from '@/lib/register-batch';
import { shortDay } from '@/lib/short-time';
import { AssignmentDialog } from './AssignmentDialog';
import { BatchDialog } from './BatchDialog';
import { CheckDialog } from './CheckDialog';
import { EntryDialog } from './EntryDialog';
import { LinkDialog } from './LinkDialog';
import { SameDefendantDialog } from './SameDefendantDialog';

export type Opened =
  | { kind: 'add'; from?: RegisterCase }
  | { kind: 'edit' | 'check' | 'history'; entry: RegisterEntry }
  | { kind: 'batch' }
  | { kind: 'same'; id: string }
  | { kind: 'link'; target: RegisterCase };

interface RegisterDialogsProps {
  opened: Opened;
  data: Register;
  busy: boolean;
  /** 执行一项操作并刷新；返回是否成功 */
  run: (action: () => Promise<string | void>) => Promise<boolean>;
  defendants: DefendantIndex<RegisterEntry>;
  /** 在表格里定位到这一条，并关掉弹窗 */
  onShow: (entry: RegisterEntry) => void;
  /** 这一天收到的，在不在现在看的月份里 */
  isShown: (day: string) => boolean;
  onClose: () => void;
}

export function RegisterDialogs(props: RegisterDialogsProps) {
  const { opened, data, busy, run, defendants, onShow, isShown, onClose } = props;
  const { entries, lawyers, today } = data;

  // 开着时表格可能刷新：每次从最新的数据里取，不用再提示的就关掉
  const group = opened.kind === 'same' ? defendants.groupOf(opened.id) : null;
  const outdated = opened.kind === 'same' && !group;
  useEffect(() => {
    if (outdated) onClose();
  }, [outdated, onClose]);

  const save = async (values: EntryValues, allowDuplicate: boolean) => {
    // 失败要留在弹窗里说明，所以先保存、成功后再刷新
    if (opened.kind === 'edit') await updateEntry(opened.entry, values, allowDuplicate);
    else if (opened.kind === 'add') await addEntry(values, allowDuplicate, opened.from?.ref);
    const elsewhere = !isShown(values.received_on);
    await run(async () =>
      `已保存「${values.defendant}」。${elsewhere ? `收到日期是${shortDay(values.received_on, today)}，切换到那个月可以看到。` : ''}`,
    );
  };

  const saveBatch = async (items: BatchItem[]) => {
    try {
      await addEntries(items);
    } catch (err) {
      // 多半是别人刚登记过或停用了账号：刷新后，弹窗里就能看出是哪几条
      void run(async () => {});
      throw err;
    }
    const elsewhere = items.filter((i) => !isShown(i.received_on)).length;
    await run(async () => savedText(items.length, elsewhere));
  };

  const finish = (action: () => Promise<void>) => void run(action).then(onClose);

  return (
    <>
      {opened.kind === 'add' && (
        <EntryDialog
          title={opened.from ? '补登记' : '新增登记'}
          description={
            opened.from
              ? '被告和合同编号取自系统里的案件，请核对，并填上收到邮件的日期。'
              : '一封邮件里有几份合同的，每份合同各登记一条。'
          }
          initial={{
            defendant: opened.from?.defendant ?? '',
            contract_no: opened.from?.contract_no ?? '',
            received_on: opened.from ? '' : today,
            note: '',
            assignee: null,
          }}
          lawyers={lawyers}
          canPaste={!opened.from}
          unfinishedOf={(defendant) => defendants.unfinishedOf(defendant)}
          today={today}
          onSave={save}
          onClose={onClose}
        />
      )}
      {opened.kind === 'batch' && (
        <BatchDialog
          entries={entries}
          lawyers={lawyers}
          unfinishedOf={(defendant) => defendants.unfinishedOf(defendant)}
          today={today}
          onSave={saveBatch}
          onClose={onClose}
        />
      )}
      {opened.kind === 'edit' && (
        <EntryDialog
          title="编辑登记"
          description="改了合同编号后，会按新编号重新找对应的案件。"
          initial={entryValues(opened.entry)}
          lawyers={assigneeChoices(lawyers, opened.entry.assignee)}
          unfinishedOf={(defendant) => defendants.unfinishedOf(defendant, opened.entry.id)}
          today={today}
          onSave={save}
          onClose={onClose}
        />
      )}
      {opened.kind === 'check' && (
        <CheckDialog
          entry={opened.entry}
          busy={busy}
          onSame={(c) => finish(() => linkCase(opened.entry, c.ref))}
          onDifferent={(c) => finish(() => dismissCase(opened.entry, c.ref))}
          onClose={onClose}
        />
      )}
      {opened.kind === 'history' && (
        <AssignmentDialog entry={opened.entry} today={today} onClose={onClose} />
      )}
      {group && (
        <SameDefendantDialog group={group} today={today} onShow={onShow} onClose={onClose} />
      )}
      {opened.kind === 'link' && (
        <LinkDialog
          target={opened.target}
          entries={entries}
          busy={busy}
          onChoose={(e) => finish(() => linkCase(e, opened.target.ref))}
          onClose={onClose}
        />
      )}
    </>
  );
}
