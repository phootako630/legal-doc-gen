// 新增、编辑、补登一条登记的弹窗。新增时可以粘贴附件文件名，拆出合同编号和被告名称，管理员核对后保存
import { useState } from 'react';
import { Loader2, TriangleAlert } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { parseAttachmentName, type EntryValues } from '@/lib/register';
import { isDuplicate } from '@/lib/register-api';
import { messageOf } from '@/lib/request';

interface EntryDialogProps {
  title: string;
  description: string;
  initial: EntryValues;
  /** 新增时显示「粘贴附件文件名」 */
  canPaste?: boolean;
  today: string;
  /** 失败时抛出中文错误；allowDuplicate 为管理员确认过合同编号重复 */
  onSave: (values: EntryValues, allowDuplicate: boolean) => Promise<void>;
  onClose: () => void;
}

function pasteHint(name: string): string | null {
  if (!name.trim()) return null;
  const { contract_no, defendant } = parseAttachmentName(name);
  if (contract_no && defendant) return '已填入合同编号和被告名称，请核对。';
  if (contract_no) return '只认出合同编号，被告名称请自己填。';
  if (defendant) return '只认出被告名称，合同编号请自己填。';
  return '没认出合同编号和被告名称，请自己填。';
}

export function EntryDialog(props: EntryDialogProps) {
  const { title, description, initial, canPaste, today, onSave, onClose } = props;
  const [values, setValues] = useState(initial);
  const [pasted, setPasted] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [duplicate, setDuplicate] = useState(false);

  const set = (change: Partial<EntryValues>) => {
    setValues((v) => ({ ...v, ...change }));
    // 改了编号就重新检查是否登记过
    if (change.contract_no !== undefined) setDuplicate(false);
  };
  const paste = (name: string) => {
    setPasted(name);
    const { contract_no, defendant } = parseAttachmentName(name);
    set({ ...(contract_no && { contract_no }), ...(defendant && { defendant }) });
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await onSave(values, duplicate);
      onClose();
    } catch (err) {
      setDuplicate(isDuplicate(err));
      setError(messageOf(err));
      setSaving(false);
    }
  };

  const hint = pasteHint(pasted);
  const ready = values.defendant.trim() && values.contract_no.trim() && values.received_on;
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-3">
          {canPaste && (
            <label className="block space-y-1.5 rounded-lg bg-muted/50 p-3">
              <span className="text-sm font-medium">粘贴附件文件名（可以不填）</span>
              <Input
                value={pasted}
                onChange={(e) => paste(e.target.value)}
                placeholder="如 AH9000001南京虚构置业有限公司诉讼审批表.pdf"
                className="h-9 bg-background"
              />
              {hint && <span className="block text-xs text-muted-foreground">{hint}</span>}
            </label>
          )}
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">被告名称</span>
            <Input
              value={values.defendant}
              onChange={(e) => set({ defendant: e.target.value })}
              className="h-9"
            />
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block space-y-1.5">
              <span className="text-sm font-medium">合同编号</span>
              <Input
                value={values.contract_no}
                onChange={(e) => set({ contract_no: e.target.value })}
                className="h-9"
              />
            </label>
            <label className="block space-y-1.5">
              <span className="text-sm font-medium">收到邮件日期</span>
              <Input
                type="date"
                max={today}
                value={values.received_on}
                onChange={(e) => set({ received_on: e.target.value })}
                className="h-9"
              />
            </label>
          </div>
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">备注（可以不填）</span>
            <Textarea value={values.note} onChange={(e) => set({ note: e.target.value })} />
          </label>
          {error && (
            <p role="alert" className="flex items-start gap-1.5 text-sm text-destructive">
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
              {error}
              {duplicate && '。如果是同一合同再次要求起诉，可以仍然保存。'}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={saving}>
              取消
            </Button>
            <Button type="submit" disabled={saving || !ready} className="gap-2">
              {saving && <Loader2 className="h-4 w-4 animate-spin" />}
              {duplicate ? '仍然保存' : '保存'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
