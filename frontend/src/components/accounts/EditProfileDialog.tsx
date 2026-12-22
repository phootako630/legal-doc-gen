// 改姓名和手机号的弹窗；老账号在这里补登手机号，之后原账号名和手机号都能登录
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
import type { Person } from '@/lib/account-links';
import type { Account } from '@/lib/accounts-api';

interface EditProfileDialogProps {
  account: Account;
  /** 失败时抛出中文错误 */
  onSave: (person: Person) => Promise<void>;
  onClose: () => void;
}

export function EditProfileDialog({ account, onSave, onClose }: EditProfileDialogProps) {
  const [name, setName] = useState(account.display_name ?? '');
  const [phone, setPhone] = useState(account.phone ?? '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await onSave({ display_name: name, phone });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : '保存失败，请重试');
      setSaving(false);
    }
  };

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>改资料</DialogTitle>
          <DialogDescription>
            {account.phone
              ? '改了手机号后，要用新手机号登录；密码和案件不变。'
              : `补上手机号后，用原账号名「${account.username}」和手机号都能登录；密码和案件不变。`}
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={submit} className="space-y-3">
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">姓名</span>
            <Input value={name} onChange={(e) => setName(e.target.value)} className="h-9" />
          </label>
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">手机号</span>
            <Input
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              inputMode="tel"
              className="h-9"
            />
          </label>
          {error && (
            <p role="alert" className="flex items-start gap-1.5 text-sm text-destructive">
              <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0" />
              {error}
            </p>
          )}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose} disabled={saving}>
              取消
            </Button>
            <Button type="submit" disabled={saving || !name.trim()} className="gap-2">
              {saving && <Loader2 className="h-4 w-4 animate-spin" />}
              保存
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
