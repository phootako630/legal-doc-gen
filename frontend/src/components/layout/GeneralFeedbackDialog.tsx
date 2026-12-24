// 页头「意见反馈」按钮与弹窗（#324）：律师在任何一步选一个分类（功能异常 / 使用不便 / 改进建议）、写几句说明后提交。
// 所在步骤与会话号由页头从流程状态传入，律师不用填；请求体由 lib/general-feedback 构造。
// 失败时保留已写的文字并显示后端的中文原因，律师可以直接重试。审核页的字段反馈另见 review/FeedbackDialog。
import { useEffect, useRef, useState } from 'react';
import { CheckCircle2, Loader2, MessageSquareText, TriangleAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Textarea } from '@/components/ui/textarea';
import { submitGeneralFeedback } from '@/lib/api';
import {
  buildGeneralFeedback,
  commentLength,
  GENERAL_FEEDBACK_CATEGORIES,
  GENERAL_FEEDBACK_MAX_LENGTH,
  type GeneralFeedbackCategory,
} from '@/lib/general-feedback';
import { cn } from '@/lib/utils';
import type { FlowStep } from '@/lib/types';

interface GeneralFeedbackDialogProps {
  step: FlowStep | 'other';
  runId?: string | null;
}

export function GeneralFeedbackDialog({ step, runId }: GeneralFeedbackDialogProps) {
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState<GeneralFeedbackCategory | null>(null);
  const [comment, setComment] = useState('');
  const [sending, setSending] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // 每次关闭即结束一个「弹窗会话」：旧请求晚到的结果、旧的自动关闭定时器都不能动下一次打开的草稿
  const sessionRef = useRef(0);
  const closeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const clearCloseTimer = () => {
    if (closeTimerRef.current !== null) {
      clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  };
  useEffect(() => clearCloseTimer, []);

  // 提交成功后关闭才清空；没提交就关掉的草稿留着，再打开还在
  const handleOpenChange = (next: boolean) => {
    if (!next) {
      sessionRef.current += 1;
      clearCloseTimer();
      setSending(false);
      setError(null);
      if (done) {
        setCategory(null);
        setComment('');
        setDone(false);
      }
    }
    setOpen(next);
  };

  const length = commentLength(comment);
  const tooLong = length > GENERAL_FEEDBACK_MAX_LENGTH;
  // 超长时一边输入一边提示，不等点提交才知道
  const shownError = tooLong
    ? `说明不能超过 ${GENERAL_FEEDBACK_MAX_LENGTH} 字，请删减后再提交`
    : error;

  const handleSubmit = async () => {
    const built = buildGeneralFeedback({ category, comment, step, runId });
    if (!built.ok) {
      setError(built.error);
      return;
    }
    const session = sessionRef.current;
    setSending(true);
    setError(null);
    try {
      await submitGeneralFeedback(built.body);
      if (session !== sessionRef.current) return;
      setDone(true);
      setCategory(null);
      setComment('');
      clearCloseTimer();
      closeTimerRef.current = setTimeout(() => {
        if (session === sessionRef.current) {
          sessionRef.current += 1;
          setDone(false);
          setOpen(false);
        }
      }, 1500);
    } catch (e) {
      if (session !== sessionRef.current) return;
      setError(e instanceof Error ? e.message : '意见反馈提交失败，请重试');
    } finally {
      if (session === sessionRef.current) setSending(false);
    }
  };

  return (
    <>
      <Button
        variant="outline"
        size="sm"
        className="shrink-0 gap-1.5"
        onClick={() => setOpen(true)}
      >
        <MessageSquareText className="h-4 w-4" />
        <span className="max-sm:sr-only">意见反馈</span>
      </Button>
      <Dialog open={open} onOpenChange={handleOpenChange}>
        <DialogContent className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>意见反馈</DialogTitle>
            <DialogDescription>
              请描述遇到的问题或改进建议，提交后转给系统维护人员。当前所在页面会自动记录。
            </DialogDescription>
          </DialogHeader>

          {done ? (
            <p className="flex items-center gap-2 py-4 text-sm text-emerald-700">
              <CheckCircle2 className="h-4 w-4" />
              已收到，感谢反馈。
            </p>
          ) : (
            <div className="flex flex-col gap-3">
              <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="反馈分类">
                {GENERAL_FEEDBACK_CATEGORIES.map((c) => (
                  <button
                    key={c.value}
                    type="button"
                    role="radio"
                    aria-checked={category === c.value}
                    onClick={() => setCategory(c.value)}
                    className={cn(
                      'rounded-md border px-3 py-1.5 text-xs transition-colors',
                      category === c.value
                        ? 'border-primary bg-primary text-primary-foreground'
                        : 'border-border bg-white text-foreground hover:border-primary/50',
                    )}
                  >
                    {c.label}
                  </button>
                ))}
              </div>
              <Textarea
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                rows={4}
                className="max-h-60 overflow-y-auto"
                placeholder="说明（必填）：例如所在步骤、进行的操作和出现的情况"
                aria-label="说明"
              />
              <div className="flex items-start justify-between gap-3 text-xs">
                <p className="text-amber-700">请勿填写当事人名称、金额等案件信息。</p>
                <span
                  className={cn(
                    'shrink-0 tabular-nums',
                    tooLong ? 'text-destructive' : 'text-muted-foreground',
                  )}
                >
                  {length} / {GENERAL_FEEDBACK_MAX_LENGTH} 字
                </span>
              </div>
              {shownError && (
                <p className="flex items-center gap-1.5 text-xs text-destructive">
                  <TriangleAlert className="h-3.5 w-3.5 shrink-0" />
                  {shownError}
                </p>
              )}
            </div>
          )}

          {!done && (
            <DialogFooter>
              <Button variant="outline" onClick={() => handleOpenChange(false)} disabled={sending}>
                取消
              </Button>
              <Button
                onClick={handleSubmit}
                disabled={!category || sending || tooLong}
                className="gap-2"
              >
                {sending && <Loader2 className="h-4 w-4 animate-spin" />}
                提交
              </Button>
            </DialogFooter>
          )}
        </DialogContent>
      </Dialog>
    </>
  );
}
