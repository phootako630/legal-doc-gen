// 「我的案件」页面（#359）：本人发起、还没清除的案件，最新的在前；点开继续审核、回答问题或查看分析进度
import { useCallback, useEffect, useRef, useState } from 'react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { fetchCases } from '@/lib/api';
import type { CaseSummary } from '@/lib/types';
import { ArrowLeft, Loader2, RefreshCw } from 'lucide-react';
import { CaseTable } from './CaseTable';

interface MyCasesPageProps {
  /** 页面上打开着的案件已保存到第几版；没有打开的为空 */
  savedVersion: number | undefined;
  /** 打开案件；打不开时抛中文错误 */
  onOpen: (runId: string) => Promise<void>;
  onBack: () => void;
}

const messageOf = (err: unknown) => (err instanceof Error ? err.message : '操作失败，请重试');

export function MyCasesPage({ savedVersion, onOpen, onBack }: MyCasesPageProps) {
  const [cases, setCases] = useState<CaseSummary[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [opening, setOpening] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // 先后发出的请求不一定按顺序返回：只用最后一次的结果
  const latest = useRef(0);
  const reload = useCallback(async () => {
    const seq = ++latest.current;
    setLoading(true);
    try {
      const next = await fetchCases();
      if (seq !== latest.current) return;
      setCases(next);
      setError(null);
    } catch (err) {
      if (seq === latest.current) setError(messageOf(err));
    } finally {
      if (seq === latest.current) setLoading(false);
    }
  }, []);
  // 不等保存就先列出来；切到本页时还在存的修改（如改了被告名称）存上后版本会变，再取一次
  useEffect(() => {
    void reload();
  }, [reload, savedVersion]);

  const open = async (runId: string) => {
    setOpening(runId);
    try {
      await onOpen(runId);
    } catch (err) {
      await reload(); // 可能刚到期清除：列表换成最新的，再说明原因
      setError(messageOf(err));
    } finally {
      setOpening(null);
    }
  };

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader className="flex flex-row items-start justify-between gap-4">
          <div className="space-y-1.5">
            <CardTitle className="text-base font-semibold">我的案件</CardTitle>
            <CardDescription>
              只列出您自己发起的案件，别人看不到。审核页的修改会自动保存。案件从发起起保留 7
              天，到期连同材料一起清除，请在此之前下载起诉状。
            </CardDescription>
          </div>
          <Button variant="outline" size="sm" onClick={reload} disabled={loading} className="gap-1.5">
            {loading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <RefreshCw className="h-3.5 w-3.5" />
            )}
            刷新
          </Button>
        </CardHeader>
        <CardContent className="space-y-4">
          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          {!cases && !error && <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />}
          {cases?.length === 0 && (
            <p className="py-6 text-center text-sm text-muted-foreground">
              还没有案件。上传材料、开始分析后，案件会出现在这里。
            </p>
          )}
          {cases && cases.length > 0 && (
            <CaseTable cases={cases} opening={opening} onOpen={(id) => void open(id)} />
          )}
        </CardContent>
      </Card>

      <Button variant="outline" onClick={onBack} className="gap-2">
        <ArrowLeft className="h-4 w-4" />
        返回起诉状生成
      </Button>
    </div>
  );
}
