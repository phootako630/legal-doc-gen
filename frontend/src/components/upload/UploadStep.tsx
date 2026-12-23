// 第一步：上传案件材料
import { Suspense, lazy } from 'react';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { FileDropzone } from './FileDropzone';
import { FileList } from './FileList';
import { InternetToggle } from './InternetToggle';
import { MaterialReview } from './MaterialReview';
import { UploadProgressPanel } from './UploadProgressPanel';
import { BranchTableNotice } from '@/components/branches/BranchTableNotice';
import type { UploadDraft } from '@/hooks/useUploadDraft';
import { materialStatus } from '@/lib/materials';
import { ACCEPTED_FORMATS_LABEL, formatMB } from '@/lib/upload-limits';
import type { DocType } from '@/lib/types';
import { Loader2, TriangleAlert, ArrowRight } from 'lucide-react';

// PDF.js 只在律师点「拆分」后才下载
const MaterialSplitDialog = lazy(() => import('./MaterialSplitDialog'));

interface UploadStepProps {
  draft: UploadDraft;
  onOpenBranches: () => void;
}

export function UploadStep({ draft, onOpenBranches }: UploadStepProps) {
  const { upload, split, starting, refusal } = draft;
  const { files, pending, session, loading, updateMaterials } = upload;
  const uploadResult = session?.result ?? null;

  const changeType = (idx: number, type: DocType) =>
    updateMaterials((all) => all.map((f, i) => (i === idx ? { ...f, identified_type: type } : f)));

  // 按律师确认后的类型重算材料是否齐全，再进入分析
  const status = uploadResult ? materialStatus(uploadResult.files) : null;
  const submit = uploadResult && pending.length === 0 ? draft.start : upload.submit;

  return (
    <Card className="shadow-sm">
      <CardHeader className="border-b border-border pb-5">
        <CardTitle className="text-base font-semibold">上传案件材料</CardTitle>
        <CardDescription>
          请上传<strong className="font-medium text-foreground/80">审批表</strong>、
          <strong className="font-medium text-foreground/80">安装合同</strong>及
          <strong className="font-medium text-foreground/80">验收报告</strong>，
          支持 {ACCEPTED_FORMATS_LABEL}
        </CardDescription>
      </CardHeader>

      <CardContent className="flex flex-col gap-5 pt-6">
        <BranchTableNotice onOpen={onOpenBranches} />
        {/* 提交途中不能再动材料：受理后就离开本页，这时的改动进不了这次分析 */}
        <div className="flex flex-col gap-5 inert:opacity-60" inert={starting}>
          <FileDropzone onFiles={upload.addFiles} />

          {files.length > 0 && <FileList files={files} onRemove={upload.removeFile} />}

          {uploadResult && (
            <MaterialReview
              files={uploadResult.files}
              onChangeType={changeType}
              onSplit={split.open}
              onUndoSplit={split.undo}
            />
          )}
          <InternetToggle checked={draft.internetAllowed} onChange={draft.setInternetAllowed} />
        </div>
        {split.target && (
          <Suspense fallback={null}>
            <MaterialSplitDialog
              target={split.target}
              submitting={split.submitting}
              error={split.error}
              onEdit={split.edit}
              onConfirm={() => void split.confirm()}
              onClose={split.close}
            />
          </Suspense>
        )}

        {loading && <UploadProgressPanel progress={upload.progress} />}

        {/* 错误提示 */}
        {upload.error && (
          <div className="flex items-start gap-2.5 rounded-lg border border-destructive/25 bg-destructive/8 px-4 py-3 text-sm text-destructive">
            <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{upload.error}</span>
          </div>
        )}

        {/* 文件处理失败提示（如 OCR 出错）：必须让律师看到具体原因，而不是只看到"材料缺失" */}
        {uploadResult && uploadResult.warnings.length > 0 && (
          <Alert variant="destructive" className="border-red-300 bg-red-50 text-red-900">
            <TriangleAlert className="h-4 w-4 text-red-600" />
            <AlertDescription>
              <span className="font-semibold">以下文件处理失败，内容可能未读取：</span>
              <ul className="mt-1 list-disc space-y-0.5 pl-5">
                {uploadResult.warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </AlertDescription>
          </Alert>
        )}

        {/* 同名材料自动编号（#121）：出处和材料面板按新名称区分 */}
        {uploadResult && (uploadResult.renamed?.length ?? 0) > 0 && (
          <Alert className="border-amber-300 bg-amber-50 text-amber-900">
            <TriangleAlert className="h-4 w-4 text-amber-600" />
            <AlertDescription>
              <span className="font-semibold">有同名材料，已自动编号区分：</span>
              <ul className="mt-1 list-disc space-y-0.5 pl-5">
                {uploadResult.renamed?.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            </AlertDescription>
          </Alert>
        )}

        {refusal && (
          <Alert role="alert" className="border-amber-300 bg-amber-50 text-amber-900">
            <TriangleAlert className="h-4 w-4 text-amber-600" />
            <AlertDescription className="text-amber-900">
              <p className="font-semibold">{refusal.reason}</p>
              {refusal.canRetry && (
                <p>材料都还在，稍后直接再点一次「开始分析」即可，不用重新上传。</p>
              )}
            </AlertDescription>
          </Alert>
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
            className="min-w-32 gap-2"
          >
            {loading || starting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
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
                <ArrowRight className="h-4 w-4" />
              </>
            )}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
