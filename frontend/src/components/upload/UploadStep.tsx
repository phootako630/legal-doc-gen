// 第一步：上传案件材料
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Notice } from '@/components/layout/Notice';
import { FileDropzone } from './FileDropzone';
import { MaterialReminders } from './MaterialReminders';
import { MaterialTable } from './MaterialTable';
import { UploadFeedback } from './UploadFeedback';
import { BranchTableNotice } from '@/components/branches/BranchTableNotice';
import type { UploadDraft } from '@/hooks/useUploadDraft';
import { contractsToCheck, materialStatus } from '@/lib/materials';
import { formatMB } from '@/lib/upload-limits';
import { Loader2, ArrowRight } from 'lucide-react';

interface UploadStepProps {
  draft: UploadDraft;
  onOpenBranches: () => void;
}

export function UploadStep({ draft, onOpenBranches }: UploadStepProps) {
  const { upload, split, starting, refusal } = draft;
  const { files, pending, sending, session, loading } = upload;
  const uploadResult = session?.result ?? null;

  // 按律师确认后的类型重算材料是否齐全，再进入分析
  const status = uploadResult ? materialStatus(uploadResult.files) : null;
  const submit = uploadResult && pending.length === 0 ? draft.start : upload.submit;

  return (
    <Card>
      <CardHeader>
        <CardTitle>上传案件材料</CardTitle>
      </CardHeader>

      <CardContent className="flex flex-col gap-4">
        <BranchTableNotice onOpen={onOpenBranches} />
        {/* 提交途中不能再动材料：受理后就离开本页，这时的改动进不了这次分析 */}
        <div className="flex flex-col gap-4 inert:opacity-60" inert={starting}>
          <FileDropzone onFiles={upload.addFiles} compact={files.length > 0} />

          {files.length > 0 && (
            <div className="flex flex-col gap-2">
              <MaterialTable
                title={session ? '请确认每份材料的类型' : '已选文件'}
                files={files}
                session={session}
                sending={sending}
                uploaded={session !== null}
                checkContracts={contractsToCheck(uploadResult?.files ?? []) > 0}
                onRemove={upload.removeFile}
                onChangeType={upload.changeType}
                onSplit={split.open}
                onUndoSplit={split.undo}
              />
              {uploadResult && <MaterialReminders materials={uploadResult.files} />}
            </div>
          )}
        </div>
        <UploadFeedback upload={upload} split={split} />

        {refusal && (
          <Notice>
            <p className="font-semibold">{refusal.reason}</p>
            {refusal.canRetry && (
              <p>材料都还在，稍后直接再点一次「开始分析」即可，不用重新上传。</p>
            )}
          </Notice>
        )}

        {/* 提交 */}
        <div className="flex items-center justify-between border-t border-border pt-4">
          <p className="text-xs text-muted-foreground">
            {files.length === 0
              ? '尚未选择文件'
              : `已选择 ${files.length} 个文件，共 ${formatMB(files.reduce((n, f) => n + f.size, 0))}`}
          </p>
          <Button
            onClick={() => void submit()}
            disabled={loading || starting || files.length === 0}
            className="min-w-32"
          >
            {loading || starting ? (
              <>
                <Loader2 className="animate-spin" />
                {loading ? '上传中…' : '正在提交…'}
              </>
            ) : (
              <>
                {!uploadResult
                  ? '上传并识别'
                  : pending.length > 0
                    ? `上传新增的 ${pending.length} 个文件`
                    : status?.canProceed
                    ? '确认材料，开始分析'
                    : '材料不全，仍然分析'}
                <ArrowRight />
              </>
            )}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
