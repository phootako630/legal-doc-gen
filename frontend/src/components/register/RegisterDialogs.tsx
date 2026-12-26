// 起诉登记表的弹窗：新增、补登、编辑、核对案件、指派记录、同一被告的登记、把案件对到已有登记，以及它们保存时的处理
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
import { addEntry, dismissCase, linkCase, updateEntry } from '@/lib/register-api';
import { AssignmentDialog } from './AssignmentDialog';
import { CheckDialog } from './CheckDialog';
import { EntryDialog } from './EntryDialog';
import { LinkDialog } from './LinkDialog';
import { SameDefendantDialog } from './SameDefendantDialog';

export type Opened =
  | { kind: 'add'; from?: RegisterCase }
  | { kind: 'edit' | 'check' | 'history'; entry: RegisterEntry }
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
      `已保存「${values.defendant}」。${elsewhere ? `收到日期是 ${values.received_on}，切换到那个月可以看到。` : ''}`,
    );
  };

  const finish = (action: () => Promise<void>) => void run(action).then(onClose);
  const differ = (e: RegisterEntry, c: RegisterCase) => {
    if (!window.confirm('确定不是同一件吗？确定后，这条登记不再提示核对这个案件，也不会自动算上它，不能撤销。')) return;
    finish(() => dismissCase(e, c.ref));
  };

  return (
    <>
      {opened.kind === 'add' && (
        <EntryDialog
          title={opened.from ? '补登' : '新增登记'}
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
          onDifferent={(c) => differ(opened.entry, c)}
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
