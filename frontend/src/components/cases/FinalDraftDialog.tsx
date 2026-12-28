// 交定稿的窗口（#452），预览页、「我的案件」与到期后补传（#453）共用：先说明用途、保留多久、谁能看到，再上传、标记未修改或撤回；
// 文件里找不到本案的合同编号和被告名称时，先请律师确认是不是本案的
import { useRef } from 'react';
import { Loader2, Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { useFinalDraft } from '@/hooks/useFinalDraft';
import {
  FINAL_DRAFT_NOTICE,
  finalDraftView,
  LATE_DRAFT_NOTICE,
  lateDraftView,
  submittedElsewhereView,
} from '@/lib/final-draft';
import type { FinalDraft } from '@/lib/types';
import { cn } from '@/lib/utils';
import { Notice } from './Notice';

interface FinalDraftDialogProps {
  runId: string;
  /** 被告名称，认得出是哪个案件 */
  name: string;
  /** 现在的定稿状态 */
  current: FinalDraft | null | undefined;
  /** 案件已到期，这是补传：交上后不能再更换、撤回 */
  late?: boolean;
  /** 交上、标记未修改或撤回成功，或补传时发现已经交过后调用；列表怎么更新由打开窗口的一方决定 */
  onChanged: () => void;
  onClose: () => void;
}

export function FinalDraftDialog(props: FinalDraftDialogProps) {
  const { runId, name, current, late = false, onChanged, onClose } = props;
  const input = useRef<HTMLInputElement>(null);
  const draft = useFinalDraft(runId, late, onChanged);
  const latest = draft.saved ?? current;
  const view = draft.taken
    ? submittedElsewhereView(draft.taken)
    : latest && (late ? lateDraftView(latest) : finalDraftView(latest));
  if (!view) return null;
  const { busy, error, doubt } = draft;
  // 还在传时不关：关掉就看不到有没有传上；正在问是不是本案的，关掉就是「不是」
  const close = () => {
    if (doubt) doubt.answer(false);
    else if (!busy) onClose();
  };
  const spinner = <Loader2 className="animate-spin" />;

  return (
    <Dialog open onOpenChange={(open) => !open && close()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>定稿：{name}</DialogTitle>
          <DialogDescription
            role="status"
            className={cn(
              view.tone === 'done' && 'text-status-ok',
              view.tone === 'warn' && 'text-amber-800',
            )}
          >
            {view.status}
          </DialogDescription>
        </DialogHeader>
        <ul className="flex list-disc flex-col gap-1.5 pl-4 text-xs leading-relaxed text-muted-foreground">
          {(late ? LATE_DRAFT_NOTICE : FINAL_DRAFT_NOTICE).map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
        {error && (
          <p role="alert" className="text-sm text-destructive [overflow-wrap:anywhere]">
            {error}
          </p>
        )}
        <input
          ref={input}
          type="file"
          accept=".docx"
          aria-label="选择定稿文件"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            e.target.value = ''; // 改完同一个文件还能再选
            if (file) draft.upload(file);
          }}
        />
        {doubt ? (
          <>
            <Notice>
              <p role="alert">{doubt.reason}</p>
            </Notice>
            <DialogFooter>
              <Button variant="outline" onClick={() => doubt.answer(false)}>
                不是本案的，不保存
              </Button>
              <Button onClick={() => doubt.answer(true)}>是本案的，保存</Button>
            </DialogFooter>
          </>
        ) : (
          <DialogFooter>
            {view.withdraw && (
              <Button
                variant="destructive"
                className="sm:mr-auto"
                disabled={busy !== null}
                onClick={draft.withdraw}
              >
                {busy === 'withdraw' && spinner}
                {view.withdraw}
              </Button>
            )}
            {view.canMarkUnmodified && (
              <Button variant="outline" disabled={busy !== null} onClick={draft.markUnmodified}>
                {busy === 'unmodified' && spinner}
                未修改，直接使用
              </Button>
            )}
            {view.upload ? (
              <Button disabled={busy !== null} onClick={() => input.current?.click()}>
                {busy === 'upload' ? spinner : <Upload />}
                {view.upload}
              </Button>
            ) : (
              <Button onClick={onClose}>关闭</Button>
            )}
          </DialogFooter>
        )}
      </DialogContent>
    </Dialog>
  );
}
