// 起诉登记表的主体：工具栏、提醒、筛选、表格、导入比对、没登记的案件，以及各项操作
import { useEffect, useMemo, useRef, useState } from 'react';
import { useRegisterTable } from '@/hooks/useRegisterTable';
import {
  earlierUnfinished,
  needsReassign,
  type ImportItem,
  type ImportPreview as Preview,
  type Register,
  type RegisterEntry,
} from '@/lib/register';
import {
  deleteEntry,
  exportEntries,
  markEntry,
  previewImport,
  saveImport,
  unlinkCases,
} from '@/lib/register-api';
import {
  countByMonth,
  coversDay,
  monthOfDay,
  personOptions,
  type Period,
} from '@/lib/register-filter';
import { defendantIndex } from '@/lib/same-defendant';
import { ImportPreview } from './ImportPreview';
import { RegisterDialogs, type Opened } from './RegisterDialogs';
import { RegisterEmpty } from './RegisterEmpty';
import { RegisterFilterBar } from './RegisterFilterBar';
import { RegisterReminders } from './RegisterReminders';
import { RegisterTable } from './RegisterTable';
import { RegisterToolbar } from './RegisterToolbar';
import { UnregisteredCases } from './UnregisteredCases';

interface RegisterBoardProps {
  data: Register;
  busy: boolean;
  /** 执行一项操作并刷新；返回是否成功 */
  run: (action: () => Promise<string | void>) => Promise<boolean>;
}

export function RegisterBoard({ data, busy, run }: RegisterBoardProps) {
  const { entries, lawyers, today, unregistered } = data;
  const view = useRegisterTable(data);
  const { filters } = view;
  const currentMonth = monthOfDay(today);
  const [opened, setOpened] = useState<Opened | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const defendants = useMemo(() => defendantIndex(entries), [entries]);

  // 从「同一被告的登记」跳到某一条：先让它出现在表格里，再滚过去、焦点落在那一行
  const [target, setTarget] = useState<{ id: string } | null>(null);
  const targetRow = useRef<HTMLTableRowElement>(null);
  useEffect(() => {
    if (!target) return;
    targetRow.current?.scrollIntoView({ block: 'center' });
    targetRow.current?.focus({ preventScroll: true });
  }, [target]);
  const showEntry = (entry: RegisterEntry) => {
    view.reveal(entry);
    setTarget({ id: entry.id });
    setOpened(null);
  };

  // 「清除筛选」和空状态里的按钮点完就消失，焦点要有去处
  const searchInput = useRef<HTMLInputElement>(null);
  const monthButton = useRef<HTMLButtonElement>(null);
  const clearFilters = () => {
    view.clear();
    searchInput.current?.focus();
  };
  const showPeriod = (period: Period) => {
    view.change({ period });
    monthButton.current?.focus();
  };

  const shown = view.table.getRowModel().rows.map((r) => r.id);

  const remove = (e: RegisterEntry) => {
    if (!window.confirm(`确定删除「${e.defendant}」（${e.contract_no}）这条登记吗？删除后不能恢复。`)) return;
    void run(() => deleteEntry(e));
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
      <div className="space-y-4">
        <RegisterToolbar
          period={filters.period}
          currentMonth={currentMonth}
          counts={countByMonth(entries)}
          shown={shown.length}
          busy={busy}
          monthRef={monthButton}
          onPeriod={(period) => view.change({ period })}
          onRefresh={() => void run(async () => {})}
          onAdd={() => setOpened({ kind: 'add' })}
          onBatch={() => setOpened({ kind: 'batch' })}
          onFile={importFile}
          onExport={() => void run(() => exportEntries(shown, today))}
        />
        {preview && (
          <ImportPreview
            preview={preview}
            lawyers={lawyers}
            saving={busy}
            onConfirm={(items) => void confirmImport(items)}
            onCancel={() => setPreview(null)}
          />
        )}
        <RegisterReminders
          earlier={earlierUnfinished(entries, today).length}
          reassign={needsReassign(entries).length}
          onShow={view.showOnly}
        />
        <RegisterFilterBar
          filters={filters}
          tabs={view.tabs}
          people={personOptions(entries, filters.person)}
          searchRef={searchInput}
          onChange={view.change}
          onClear={clearFilters}
        />
        <RegisterTable
          table={view.table}
          today={today}
          busy={busy}
          defendants={defendants}
          onSameDefendant={({ id }) => setOpened({ kind: 'same', id })}
          targetId={target?.id ?? null}
          targetRef={targetRow}
          empty={
            <RegisterEmpty
              filters={filters}
              currentMonth={currentMonth}
              busy={busy}
              onPeriod={showPeriod}
              onClear={clearFilters}
              onAdd={() => setOpened({ kind: 'add' })}
            />
          }
          onEdit={(entry) => setOpened({ kind: 'edit', entry })}
          onCheck={(entry) => setOpened({ kind: 'check', entry })}
          onMark={(e, mark) => void run(() => markEntry(e, mark))}
          onUnlink={(e) =>
            void run(async () => {
              await unlinkCases(e);
              return `已取消「${e.defendant}」的关联，改为按合同编号自动匹配案件。`;
            })
          }
          onHistory={(entry) => setOpened({ kind: 'history', entry })}
          onDelete={remove}
        />
      </div>

      {unregistered.length > 0 && (
        <UnregisteredCases
          cases={unregistered}
          busy={busy}
          onAdd={(from) => setOpened({ kind: 'add', from })}
          onLink={(target) => setOpened({ kind: 'link', target })}
        />
      )}

      {opened && (
        <RegisterDialogs
          opened={opened}
          data={data}
          busy={busy}
          run={run}
          defendants={defendants}
          onShow={showEntry}
          isShown={(day) => coversDay(filters.period, day)}
          onClose={() => setOpened(null)}
        />
      )}
    </>
  );
}
