// 打开分析失败的案件：说明原因，能接着分析的重新分析，材料没留下来的请律师重新上传
import { useState } from 'react';
import { Loader2, RotateCcw, TriangleAlert, Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import type { CaseState } from '@/lib/types';

interface FailedCaseProps {
  caseState: CaseState;
  /** 受理后页面转到进度页；没受理抛中文原因 */
  onReanalyze: () => Promise<void>;
  onReupload: () => void;
}

export function FailedCase({ caseState, onReanalyze, onReupload }: FailedCaseProps) {
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const reanalyze = async () => {
    setSubmitting(true);
    setError(null);
    try {
      await onReanalyze();
    } catch (err) {
      setError(err instanceof Error ? err.message : '没能重新分析，请重试');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Card className="shadow-sm">
      <CardContent className="flex flex-col items-center gap-4 py-12 text-center">
        <TriangleAlert className="h-8 w-8 text-destructive" />
        <h2 className="text-base font-semibold">这个案件没有分析完</h2>
        <p className="max-w-md text-sm leading-relaxed text-muted-foreground">
          {caseState.failure ? `原因：${caseState.failure}。` : '分析途中出错或被中断。'}
          {caseState.can_reanalyze
            ? '重新分析会从中断的地方接着做，不用重新上传材料；还是不行的话，请重新上传。'
            : '材料没有保留下来，请重新上传，系统会作为一个新案件分析；这个案件到期后自动清除。'}
        </p>
        <div className="flex gap-3">
          {caseState.can_reanalyze && (
            <Button onClick={() => void reanalyze()} disabled={submitting} className="gap-2">
              {submitting ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <RotateCcw className="h-4 w-4" />
              )}
              重新分析
            </Button>
          )}
          <Button
            variant={caseState.can_reanalyze ? 'outline' : 'default'}
            onClick={onReupload}
            className="gap-2"
          >
            <Upload className="h-4 w-4" />
            重新上传材料
          </Button>
        </div>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
