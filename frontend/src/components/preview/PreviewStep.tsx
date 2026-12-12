// 第四步：预览与下载——左侧 A4 预览起诉状全文（高亮标记着色），右侧吸顶面板：提醒计数、图例、下载 Word 与返回
import { useState } from 'react';
import { Button } from '@/components/ui/button';
import { Loader2, Download, ArrowLeft, RotateCcw } from 'lucide-react';
import { ComplaintPreview } from './ComplaintPreview';
import { PreviewMarksPanel } from './PreviewMarksPanel';
import { ResetConfirmDialog } from './ResetConfirmDialog';
import { buildComplaintHtml, downloadAsWord } from '@/lib/html-doc-generator';
import { complaintFileName } from '@/lib/complaint-filename';
import { countComplaintMarks } from '@/lib/complaint-marks';

interface PreviewStepProps {
  complaintText: string;
  onBack: () => void;
  onReset: () => void;
}

export function PreviewStep({ complaintText, onBack, onReset }: PreviewStepProps) {
  const [downloading, setDownloading] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);
  const marks = countComplaintMarks(complaintText);

  const handleDownload = () => {
    setDownloading(true);
    try {
      // 合同约定仲裁时渲染器输出的是仲裁申请书（首行「仲 裁 申 请 书」）
      const isArbitration = complaintText.trimStart().startsWith('仲 裁');
      const docName = isArbitration ? '仲裁申请书' : '民事起诉状';
      const html = buildComplaintHtml(complaintText, { headerText: docName });
      // 文件名带当事人和日期（「原告诉被告起诉状_20261022.doc」），律师下载多份时不会混
      downloadAsWord(html, complaintFileName(complaintText));
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
      {/* 灰色托盘衬托 A4 纸张 */}
      <section
        aria-label="起诉状预览"
        className="overflow-hidden rounded-xl bg-muted/50 p-6 shadow-sm ring-1 ring-foreground/10"
      >
        <ComplaintPreview text={complaintText} />
      </section>

      <aside className="flex flex-col gap-4 lg:sticky lg:top-[calc(var(--spacing-header)+1.5rem)]">
        <div className="flex flex-col gap-2 rounded-xl bg-card p-4 shadow-sm ring-1 ring-foreground/10">
          <Button onClick={handleDownload} disabled={downloading} className="w-full gap-2">
            {downloading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                生成中…
              </>
            ) : (
              <>
                <Download className="h-4 w-4" />
                下载 Word 文档
              </>
            )}
          </Button>
          <div className="grid grid-cols-2 gap-2">
            <Button variant="outline" onClick={onBack} disabled={downloading} className="gap-1.5">
              <ArrowLeft className="h-4 w-4" />
              返回修改
            </Button>
            <Button
              variant="ghost"
              onClick={() => setConfirmReset(true)}
              disabled={downloading}
              className="gap-1.5 text-muted-foreground hover:text-foreground"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              重新开始
            </Button>
          </div>
        </div>

        <PreviewMarksPanel marks={marks} />
      </aside>

      <ResetConfirmDialog open={confirmReset} onOpenChange={setConfirmReset} onConfirm={onReset} />
    </div>
  );
}
