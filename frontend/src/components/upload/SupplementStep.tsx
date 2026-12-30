// 补充材料页（#598）：列出案件已有的材料，去掉、改类型，加上新文件，再重新分析。上传、拆分、类型选择同上传页
import { ArrowRight, Loader2 } from 'lucide-react';
import { Notice } from '@/components/layout/Notice';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import type { Supplement } from '@/hooks/useSupplement';
import { contractsToCheck } from '@/lib/materials';
import { shortTime } from '@/lib/short-time';
import { countsText, KEEP_ONE } from '@/lib/supplement';
import { FileDropzone } from './FileDropzone';
import { MaterialList } from './MaterialRowParts';
import { MaterialReminders } from './MaterialReminders';
import { MaterialTable } from './MaterialTable';
import { SavedMaterialRow } from './SavedMaterialRow';
import { UploadFeedback } from './UploadFeedback';
import { UploadGuide } from './UploadGuide';

interface SupplementStepProps {
  supplement: Supplement;
  /** 案件到期清除的时间（秒级时间戳） */
  expiresAt: number;
  onBack: () => void;
}

/** 还没读到已有的材料：读取中先占位，读不到写明原因 */
function Unlisted({ error, onRetry }: { error: string | null; onRetry: () => void }) {
  if (!error) return <Skeleton aria-label="正在读取已有的材料" className="h-40 rounded-lg" />;
  return (
    <Notice
      tone="error"
      action={<Button variant="outline" size="sm" onClick={onRetry}>重试</Button>}
    >
      {error}
    </Notice>
  );
}

function Materials({ supplement }: { supplement: Supplement }) {
  const { saved, materials, upload, split } = supplement;
  const checkContracts = contractsToCheck(materials) > 0;
  if (!saved) return null;
  return (
    <>
      <FileDropzone onFiles={upload.addFiles} compact />
      <MaterialList title="案件里已有的材料">
        {saved.map((m) => (
          <SavedMaterialRow
            key={m.id}
            saved={m}
            checkContracts={checkContracts}
            onChoose={(choice) => supplement.choose(m.id, choice)}
          />
        ))}
      </MaterialList>
      {upload.files.length > 0 && (
        <MaterialTable
          title="新加的文件"
          files={upload.files}
          session={upload.session}
          sending={upload.sending}
          uploaded
          checkContracts={checkContracts}
          onRemove={upload.removeFile}
          onChangeType={upload.changeType}
          onSplit={split.open}
          onUndoSplit={split.undo}
        />
      )}
      <MaterialReminders materials={materials} />
    </>
  );
}

function SubmitButton({ supplement }: { supplement: Supplement }) {
  const { saved, upload, noneKept, starting } = supplement;
  const waiting = upload.pending.length;
  if (upload.loading || starting) {
    return (
      <Button disabled className="min-w-32">
        <Loader2 className="animate-spin" />
        {upload.loading ? '上传中…' : '正在提交…'}
      </Button>
    );
  }
  return (
    <Button
      className="min-w-32"
      disabled={!saved || (waiting === 0 && noneKept)}
      onClick={() => void (waiting > 0 ? upload.submit() : supplement.start())}
    >
      {waiting > 0 ? `上传新增的 ${waiting} 个文件` : '重新分析'}
      <ArrowRight />
    </Button>
  );
}

export function SupplementStep({ supplement, expiresAt, onBack }: SupplementStepProps) {
  const { saved, materials, upload, split, starting, refusal } = supplement;
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[1fr_300px]">
      <Card>
        <CardHeader>
          <CardTitle>补充材料</CardTitle>
          <CardDescription>
            {'按下面的全部材料重新分析，您改过的内容会保留。分析成功后换成新的结果，不能退回；去掉的材料同时删除。'}
            {`案件仍在 ${shortTime(expiresAt)} 到期清除。`}
          </CardDescription>
        </CardHeader>

        <CardContent className="flex flex-col gap-4">
          {/* 提交途中不能再动材料：受理后就离开本页，这时的改动进不了这次分析 */}
          <div className="flex flex-col gap-4 inert:opacity-60" inert={starting}>
            {!saved && <Unlisted error={supplement.loadError} onRetry={supplement.retryLoad} />}
            <Materials supplement={supplement} />
          </div>
          <UploadFeedback upload={upload} split={split} />

          {supplement.noneKept && <Notice tone="error">{KEEP_ONE}</Notice>}
          {refusal && (
            <Notice>
              <p className="font-semibold">{refusal.reason}</p>
              {refusal.canRetry && (
                <p>材料都还在，稍后直接再点一次「重新分析」即可，不用重新上传。</p>
              )}
            </Notice>
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
            <div className="flex items-center gap-3">
              <Button variant="outline" onClick={onBack} disabled={starting}>返回案件</Button>
              {saved && (
                <p className="text-xs text-muted-foreground">{countsText(saved, supplement.added)}</p>
              )}
            </div>
            <SubmitButton supplement={supplement} />
          </div>
        </CardContent>
      </Card>
      <div className="lg:sticky lg:top-[calc(var(--spacing-header)+1.5rem)]">
        <UploadGuide materials={saved && materials} />
      </div>
    </div>
  );
}
