// 「我的案件」页面（#359）：本人发起、还没清除的案件，最新的在前；点开继续审核、回答问题或查看分析进度。
// 分析结束时状态自动更新（hooks/useCaseWatch）；分析失败的可以直接重新分析（#373）。
// 最上方是管理员分给本人的起诉要求（#413），最下方是已到期、还能补传定稿的案件（#453）
import { useEffect, useState } from 'react';
import { PageMessages } from '@/components/layout/PageMessages';
import { TableSkeleton } from '@/components/layout/TableSkeleton';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import type { CaseWatching } from '@/hooks/useCaseWatch';
import type { MyEntriesState } from '@/hooks/useMyEntries';
import { usePendingDrafts } from '@/hooks/usePendingDrafts';
import { CASE_RETENTION_DAYS } from '@/lib/guide-limits';
import { messageOf } from '@/lib/request';
import { ArrowLeft, Loader2, RefreshCw } from 'lucide-react';
import { AssignedEntries } from './AssignedEntries';
import { CaseTable, type CaseAction } from './CaseTable';
import { PendingDrafts } from './PendingDrafts';

interface MyCasesPageProps {
  list: Pick<CaseWatching, 'cases' | 'loading' | 'error' | 'reload'>;
  /** 管理员分给本人的起诉要求 */
  assigned: MyEntriesState;
  /** 页面上打开着的案件已保存到第几版；没有打开的为空 */
  savedVersion: number | undefined;
  /** 打开案件；打不开时抛中文错误 */
  onOpen: (runId: string) => Promise<void>;
  /** 重新分析，受理后返回；不能重新分析时抛中文错误 */
  onReanalyze: (runId: string) => Promise<void>;
  onBack: () => void;
}

export function MyCasesPage(props: MyCasesPageProps) {
  const { list, assigned, savedVersion, onOpen, onReanalyze, onBack } = props;
  const { cases, loading, error, reload } = list;
  const [busy, setBusy] = useState<CaseAction | null>(null);
  /** 打开、重新分析失败的原因：浮在页面底部，列表再长、点的是哪一行都看得到 */
  const [failure, setFailure] = useState<string | null>(null);
  const pending = usePendingDrafts();

  // 不等保存就先列出来；切到本页时还在存的修改（如改了被告名称）存上后版本会变，再取一次
  useEffect(() => {
    void reload();
  }, [reload, savedVersion]);

  const run = async ({ runId, action }: CaseAction) => {
    setBusy({ runId, action });
    setFailure(null);
    try {
      await (action === 'open' ? onOpen : onReanalyze)(runId);
      if (action === 'reanalyze') await reload();
    } catch (err) {
      void pending.reload(); // 刚到期的移到「待补传定稿」里
      await reload(); // 可能刚到期清除、或状态已经变了：列表换成最新的，再说明原因
      setFailure(messageOf(err));
    } finally {
      setBusy(null);
    }
  };
  const refresh = () => {
    setFailure(null);
    void reload();
    void assigned.reload();
    void pending.reload();
  };

  return (
    <div className="space-y-6">
      <AssignedEntries {...assigned} />
      <Card>
        <CardHeader className="flex flex-row items-start justify-between gap-4">
          <div className="space-y-1.5">
            <CardTitle className="text-base font-semibold">我的案件</CardTitle>
            {/* 列表没读到时换掉这一行说明，不另占一行，表格不跳动 */}
            {error ? (
              <p role="alert" className="text-sm text-destructive">
                {error}
              </p>
            ) : (
              <CardDescription>
                案件从发起起保留 {CASE_RETENTION_DAYS} 天，到期后不能再打开，请在此之前下载起诉状。
              </CardDescription>
            )}
          </div>
          <Button variant="outline" size="sm" onClick={refresh} disabled={loading} className="gap-1.5">
            {loading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <RefreshCw className="h-3.5 w-3.5" />
            )}
            刷新
          </Button>
        </CardHeader>
        <CardContent>
          {!cases && !error && <TableSkeleton label="正在读取案件列表" columns={6} tall />}
          {cases?.length === 0 && (
            <p className="py-6 text-center text-sm text-muted-foreground">
              还没有案件。上传材料、开始分析后，案件会出现在这里。
            </p>
          )}
          {cases && cases.length > 0 && (
            <CaseTable
              cases={cases}
              busy={busy}
              onOpen={(id) => void run({ runId: id, action: 'open' })}
              onReanalyze={(id) => void run({ runId: id, action: 'reanalyze' })}
              onDraftChanged={() => void reload()}
            />
          )}
        </CardContent>
      </Card>

      <Button variant="outline" onClick={onBack} className="gap-2">
        <ArrowLeft className="h-4 w-4" />
        返回起诉状生成
      </Button>
      {/* 放在最后：多数律师没有要补传的，不先占位；读到后才出现，也不会推动上面的内容 */}
      <PendingDrafts {...pending} offline={error !== null} />
      <PageMessages error={failure} onDismissError={() => setFailure(null)} />
    </div>
  );
}
