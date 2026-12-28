// 管理员操作区：上传新版 Excel（先预览变更再确认）、恢复历史版本。只给管理员显示，后端另行校验角色
import { useCallback, useRef, useState } from 'react';
import { PageMessages } from '@/components/layout/PageMessages';
import { Button } from '@/components/ui/button';
import {
  formatBranchDate,
  previewBranchFile,
  restoreBranchVersion,
  saveBranchTable,
} from '@/lib/branch-api';
import type { BranchHistoryItem, BranchPreview, BranchTable } from '@/lib/types';
import { BranchImportPreview } from './BranchImportPreview';
import { BranchHistory } from './BranchHistory';
import { Loader2, Upload } from 'lucide-react';

interface BranchAdminPanelProps {
  currentVersion: string | null;
  onUpdated: (table: BranchTable) => void;
}

export function BranchAdminPanel({ currentVersion, onUpdated }: BranchAdminPanelProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState<BranchPreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const dismissError = useCallback(() => setError(null), []);
  const dismissNotice = useCallback(() => setNotice(null), []);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await action();
    } catch (err) {
      setError(err instanceof Error ? err.message : '操作失败');
    } finally {
      setBusy(false);
    }
  };

  const onFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (file) void run(async () => setPreview(await previewBranchFile(file)));
  };

  const confirm = () =>
    run(async () => {
      if (!preview) return;
      const table = await saveBranchTable(preview.entries, preview.source_file);
      setPreview(null);
      onUpdated(table);
      setNotice(`已更新为《${preview.source_file}》，共 ${table.entries.length} 家`);
    });

  const restore = (item: BranchHistoryItem) => {
    const label = `${formatBranchDate(item.updated_at)} 的版本（${item.source_file ?? '未知文件'}）`;
    if (!window.confirm(`确定把原告信息表恢复为 ${label} 吗？当前版本会存入历史。`)) return;
    void run(async () => {
      const table = await restoreBranchVersion(item.id);
      onUpdated(table);
      setNotice(`已恢复为 ${label}`);
    });
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => inputRef.current?.click()} disabled={busy} className="gap-2">
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Upload className="h-4 w-4" />}
          更新原告信息表（Excel）
        </Button>
        <input
          ref={inputRef}
          type="file"
          accept=".xls,.xlsx"
          aria-label="选择原告信息表"
          className="hidden"
          onChange={onFile}
        />
      </div>
      {preview && (
        <BranchImportPreview
          preview={preview}
          saving={busy}
          onConfirm={() => void confirm()}
          onCancel={() => setPreview(null)}
        />
      )}
      <BranchHistory refreshKey={currentVersion} busy={busy} onRestore={restore} />
      <PageMessages
        error={error}
        onDismissError={dismissError}
        notice={notice}
        onDismissNotice={dismissNotice}
      />
    </div>
  );
}
