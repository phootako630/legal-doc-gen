// 「原告信息表」页面：所有人可查看、下载；管理员可上传新版本或恢复历史版本
import { useEffect, useState } from 'react';
import { TableSkeleton } from '@/components/layout/TableSkeleton';
import { Skeleton } from '@/components/ui/skeleton';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button, buttonVariants } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { BRANCH_EXPORT_URL, fetchBranchTable, formatBranchDate } from '@/lib/branch-api';
import type { BranchTable } from '@/lib/types';
import { BranchAdminPanel } from './BranchAdminPanel';
import { BranchList } from './BranchList';
import { ArrowLeft, Download, TriangleAlert } from 'lucide-react';

/** 「（上传人：xxx）」；没有记录上传人（本地开发或旧版本）时为空 */
const uploader = (user?: string | null) => (user ? `（上传人：${user}）` : '');

interface BranchTablePageProps {
  /** 管理员才显示上传新版本、恢复历史版本 */
  isAdmin: boolean;
  onBack: () => void;
}

export function BranchTablePage({ isAdmin, onBack }: BranchTablePageProps) {
  const [table, setTable] = useState<BranchTable | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetchBranchTable()
      .then(setTable)
      .catch((e: Error) => setError(e.message));
  }, []);

  const loading = !table && !error;
  const hasTable = !!table && table.entries.length > 0;

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle className="text-base font-semibold">当前版本与维护</CardTitle>
          <CardDescription>
            生成起诉状时，原告的统一社会信用代码、法定代表人 / 负责人、住所地都从这张表自动填入。
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          {loading && (
            <div className="flex h-8 items-center justify-between gap-3">
              <Skeleton className="h-4 w-96" />
              <Skeleton className="h-8 w-36" />
            </div>
          )}

          {table && (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm text-muted-foreground">
                {hasTable
                  ? `当前版本：${formatBranchDate(table.updated_at)} 更新${uploader(table.uploaded_by)} · 来源《${table.source_file ?? '未知文件'}》 · 共 ${table.entries.length} 家`
                  : '尚未上传原告信息表，起诉状中原告的这几项会留【待补充】'}
              </p>
              {hasTable && (
                <a
                  href={BRANCH_EXPORT_URL}
                  download
                  className={cn(buttonVariants({ variant: 'outline' }), 'gap-2')}
                >
                  <Download className="h-4 w-4" />
                  下载当前 Excel
                </a>
              )}
            </div>
          )}

          {hasTable && table.stale && (
            <Alert className="border-amber-200 bg-amber-50">
              <TriangleAlert className="h-4 w-4 text-amber-600" />
              <AlertDescription className="text-amber-900">
                此表已超过 {table.stale_days} 天未更新，负责人可能已变更，请管理员核对后上传新版本。
              </AlertDescription>
            </Alert>
          )}

          {isAdmin && (
            <div className="border-t border-border pt-4">
              <BranchAdminPanel
                currentVersion={table?.updated_at ?? null}
                onUpdated={(next) => {
                  setTable(next);
                  setError(null); // 打开页面时没读到的原因，现在已经有表了
                }}
              />
            </div>
          )}
        </CardContent>
      </Card>

      {(loading || hasTable) && (
        <Card>
          <CardContent className="pt-2">
            {hasTable ? (
              <BranchList entries={table.entries} />
            ) : (
              <TableSkeleton label="正在读取原告信息表" columns={4} rows={8} />
            )}
          </CardContent>
        </Card>
      )}

      <Button variant="outline" onClick={onBack} className="gap-2">
        <ArrowLeft className="h-4 w-4" />
        返回起诉状生成
      </Button>
    </div>
  );
}
