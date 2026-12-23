// 起诉登记表的主体：工具栏、表格、导入比对、没登记的案件，以及各项操作的弹窗与确认
import { useState } from 'react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { useRegisterTable } from '@/hooks/useRegisterTable';
import {
  earlierUnfinished,
  OVERDUE_DAYS,
  REGISTER_RETENTION_DAYS,
  type EntryValues,
  type ImportItem,
  type ImportPreview as Preview,
  type Register,
  type RegisterCase,
  type RegisterEntry,
} from '@/lib/register';
import {
  addEntry,
  deleteEntry,
  dismissCase,
  exportEntries,
  linkCase,
  markEntry,
  previewImport,
  saveImport,
  unlinkCases,
  updateEntry,
} from '@/lib/register-api';
import { CheckDialog } from './CheckDialog';
import { EntryDialog } from './EntryDialog';
import { ImportPreview } from './ImportPreview';
import { LinkDialog } from './LinkDialog';
import { RegisterTable } from './RegisterTable';
import { RegisterToolbar } from './RegisterToolbar';
import { UnregisteredCases } from './UnregisteredCases';

type Opened =
  | { kind: 'add'; from?: RegisterCase }
  | { kind: 'edit' | 'check'; entry: RegisterEntry }
  | { kind: 'link'; target: RegisterCase };

interface RegisterBoardProps {
  data: Register;
  busy: boolean;
  /** 执行一项操作并刷新；返回是否成功 */
  run: (action: () => Promise<string | void>) => Promise<boolean>;
}

export function RegisterBoard({ data, busy, run }: RegisterBoardProps) {
  const { entries, today, unregistered } = data;
  const view = useRegisterTable(data);
  const [opened, setOpened] = useState<Opened | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const close = () => setOpened(null);

  const shown = view.table.getRowModel().rows.map((r) => r.id);
  const lawyers = [...new Set(entries.flatMap((e) => e.lawyer ?? []))].sort((a, b) =>
    a.localeCompare(b, 'zh'),
  );

  const save = async (values: EntryValues, allowDuplicate: boolean) => {
    // 失败要留在弹窗里说明，所以先保存、成功后再刷新
    if (opened?.kind === 'edit') await updateEntry(opened.entry, values, allowDuplicate);
    else if (opened?.kind === 'add') await addEntry(values, allowDuplicate, opened.from?.ref);
    const elsewhere = view.month && !values.received_on.startsWith(view.month);
    await run(async () =>
      `已保存「${values.defendant}」。${elsewhere ? `收到日期是 ${values.received_on}，切换到那个月可以看到。` : ''}`,
    );
  };

  const remove = (e: RegisterEntry) => {
    if (!window.confirm(`确定删除「${e.defendant}」（${e.contract_no}）这条登记吗？删除后不能恢复。`)) return;
    void run(() => deleteEntry(e));
  };
  const finish = (action: () => Promise<void>) => void run(action).then(close);
  const differ = (e: RegisterEntry, c: RegisterCase) => {
    if (!window.confirm('确定不是同一件吗？确定后，这条登记不再提示核对这个案件，也不会自动算上它，不能撤销。')) return;
    finish(() => dismissCase(e, c.ref));
  };

  const importFile = (file: File) => {
    setPreview(null);
    void run(async () => setPreview(await previewImport(file)));
  };
  const confirmImport = async (items: ImportItem[]) => {
    const saved = await run(async () => {
      const { added, updated } = await saveImport(items);
      return `已导入：新增 ${added} 条，更新 ${updated} 条。`;
    });
    if (saved) setPreview(null);
  };

  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle className="text-base font-semibold">起诉登记表</CardTitle>
          <CardDescription>
            收到要求起诉的邮件后在这里登记。律师在系统里分析、生成起诉状后，状态按合同编号自动更新，不能手改；状态只说明系统里做没做过，不代表已经起诉或立案。收到超过{' '}
            {OVERDUE_DAYS} 天还没开始的标红。完成 {REGISTER_RETENTION_DAYS} 天后自动删除，需要长期保存请导出。
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <RegisterToolbar
            month={view.month}
            currentMonth={today.slice(0, 7)}
            earlier={earlierUnfinished(entries, today).length}
            shown={shown.length}
            total={entries.length}
            filtered={view.filterCount > 0}
            busy={busy}
            onMonth={view.setMonth}
            onCurrentMonth={view.showCurrentMonth}
            onEarlier={view.showEarlier}
            onAll={view.showAll}
            onAdd={() => setOpened({ kind: 'add' })}
            onFile={importFile}
            onExport={() => void run(() => exportEntries(shown, today))}
          />
          {preview && (
            <ImportPreview
              preview={preview}
              saving={busy}
              onConfirm={(items) => void confirmImport(items)}
              onCancel={() => setPreview(null)}
            />
          )}
          <RegisterTable
            table={view.table}
            lawyers={lawyers}
            today={today}
            busy={busy}
            onEdit={(entry) => setOpened({ kind: 'edit', entry })}
            onCheck={(entry) => setOpened({ kind: 'check', entry })}
            onMark={(e, mark) => void run(() => markEntry(e, mark))}
            onUnlink={(e) => void run(() => unlinkCases(e))}
            onDelete={remove}
          />
        </CardContent>
      </Card>

      {unregistered.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base font-semibold">
              系统里有、登记表里没有的（{unregistered.length} 件）
            </CardTitle>
            <CardDescription>
              这些案件生成过起诉状，但没有对上任何一条登记。可以补登，或对到已有的登记；不处理的，生成{' '}
              {REGISTER_RETENTION_DAYS} 天后自动删除。
            </CardDescription>
          </CardHeader>
          <CardContent>
            <UnregisteredCases
              cases={unregistered}
              busy={busy}
              onAdd={(from) => setOpened({ kind: 'add', from })}
              onLink={(target) => setOpened({ kind: 'link', target })}
            />
          </CardContent>
        </Card>
      )}

      {opened?.kind === 'add' && (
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
          }}
          canPaste={!opened.from}
          today={today}
          onSave={save}
          onClose={close}
        />
      )}
      {opened?.kind === 'edit' && (
        <EntryDialog
          title="编辑登记"
          description="改了合同编号后，会按新编号重新找对应的案件。"
          initial={opened.entry}
          today={today}
          onSave={save}
          onClose={close}
        />
      )}
      {opened?.kind === 'check' && (
        <CheckDialog
          entry={opened.entry}
          busy={busy}
          onSame={(c) => finish(() => linkCase(opened.entry, c.ref))}
          onDifferent={(c) => differ(opened.entry, c)}
          onClose={close}
        />
      )}
      {opened?.kind === 'link' && (
        <LinkDialog
          target={opened.target}
          entries={entries}
          busy={busy}
          onChoose={(e) => finish(() => linkCase(e, opened.target.ref))}
          onClose={close}
        />
      )}
    </>
  );
}
