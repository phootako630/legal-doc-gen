// 「账号管理」页（仅管理员）：邀请律师、待开通的邀请、账号列表。只管账号，打不开别人的案件
import { useState } from 'react';
import { Loader2, RefreshCw } from 'lucide-react';
import { PageMessages } from '@/components/layout/PageMessages';
import { TableSkeleton } from '@/components/layout/TableSkeleton';
import { Button } from '@/components/ui/button';
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import { Skeleton } from '@/components/ui/skeleton';
import { useAccounts } from '@/hooks/useAccounts';
import {
  createInvites,
  createResetLink,
  renewInvite,
  revokeInvite,
  saveProfile,
  setAccountActive,
  setAccountRole,
  type Account,
  type Invite,
  type IssuedLink,
} from '@/lib/accounts-api';
import type { Person } from '@/lib/account-links';
import { AccountTable } from './AccountTable';
import { EditProfileDialog } from './EditProfileDialog';
import { InviteForm } from './InviteForm';
import { InviteTable } from './InviteTable';
import { IssuedLinksDialog } from './IssuedLinksDialog';

interface AccountsPageProps {
  /** 当前登录的内部账号名：改到自己时要刷新页面上的姓名和权限 */
  selfUsername: string | null;
  onSelfChanged: () => Promise<void>;
}

const nameOf = (a: Account) => a.display_name ?? a.username;

export function AccountsPage({ selfUsername, onSelfChanged }: AccountsPageProps) {
  const { data, error, busy, run, refresh, dismissError } = useAccounts();
  const [issued, setIssued] = useState<IssuedLink[]>([]);
  const [editing, setEditing] = useState<Account | null>(null);

  // 首次读取还没返回时也算在读取：这时再点刷新，先发后到的旧结果会盖掉新的
  const loading = busy || (!data && !error);

  /** 一次都没读到、正在读（包括失败后再点刷新）：还不知道有没有待开通的邀请，账号卡片连标题一起用骨架，
      免得先写出「账号」再被插进来的邀请往下推 */
  const reading = !data && loading;

  const refreshSelf = async (account: Account) => {
    if (account.username === selfUsername) await onSelfChanged();
  };
  const change = async (account: Account, action: () => Promise<void>) => {
    if (await run(action)) await refreshSelf(account);
  };

  const invite = (people: Person[]) => run(async () => setIssued(await createInvites(people)));

  const renew = (item: Invite) => {
    if (!item.expired && !window.confirm(`重新生成后，之前发给「${item.display_name}」的链接就不能用了。确定吗？`))
      return;
    void run(async () => setIssued([await renewInvite(item.id)]));
  };

  const revoke = (item: Invite) => {
    if (!window.confirm(`确定作废「${item.display_name}」的邀请吗？作废后链接打不开。`)) return;
    void run(() => revokeInvite(item.id));
  };

  const resetPassword = (account: Account) =>
    void run(async () => setIssued([await createResetLink(account.username)]));

  const toggleRole = (account: Account) => {
    const promote = account.role !== 'admin';
    const question = promote
      ? `确定把「${nameOf(account)}」设为管理员吗？管理员可以邀请和停用账号、更新原告信息表、维护起诉登记表。`
      : `确定取消「${nameOf(account)}」的管理员吗？`;
    if (!window.confirm(question)) return;
    void change(account, () => setAccountRole(account.username, promote ? 'admin' : 'lawyer'));
  };

  const toggleActive = (account: Account) => {
    if (
      account.active &&
      !window.confirm(`确定停用「${nameOf(account)}」吗？会立即退出这个账号的所有登录；之后可以重新启用。`)
    )
      return;
    void change(account, () => setAccountActive(account.username, !account.active));
  };

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle className="text-base font-semibold">邀请律师</CardTitle>
          <CardDescription>
            把生成的链接用微信发给本人，对方点开后自己设密码，之后用手机号登录。
          </CardDescription>
        </CardHeader>
        <CardContent>
          <InviteForm busy={busy} onSubmit={invite} />
        </CardContent>
      </Card>

      {data && data.invites.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base font-semibold">待开通的邀请</CardTitle>
            <CardDescription>
              链接只在生成时显示一次；找不到了就重新生成，旧链接随之失效。
            </CardDescription>
          </CardHeader>
          <CardContent>
            <InviteTable invites={data.invites} busy={busy} onRenew={renew} onRevoke={revoke} />
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          {reading ? (
            <>
              {/* 连同上下边距与「刷新」、说明各自的行高一致，下面的表格换上时不移位 */}
              <Skeleton className="my-1 h-5 w-24" />
              <Skeleton className="my-1.25 h-4 w-96" />
            </>
          ) : (
            <>
              <CardTitle className="text-base font-semibold">账号</CardTitle>
              <CardDescription>
                律师忘记密码时，在「⋯」里点「重设密码」，把链接发给本人。管理员打不开其他律师的案件。
              </CardDescription>
            </>
          )}
          {/* 同时更新上面的「待开通的邀请」：律师开通后从那里移到账号列表。第一次读取时不显示；没读到、再点刷新时
              一直在，不会中途消失、丢掉焦点 */}
          {(data || error || busy) && (
            <CardAction>
              <Button
                variant="outline"
                size="sm"
                disabled={loading}
                focusableWhenDisabled
                onClick={() => void refresh()}
                className="aria-disabled:pointer-events-none aria-disabled:opacity-50"
              >
                {loading ? <Loader2 className="animate-spin" /> : <RefreshCw />}
                刷新
              </Button>
            </CardAction>
          )}
        </CardHeader>
        <CardContent>
          {data ? (
            <AccountTable
              accounts={data.accounts}
              busy={busy}
              onEdit={setEditing}
              onResetPassword={resetPassword}
              onToggleRole={toggleRole}
              onToggleActive={toggleActive}
            />
          ) : reading ? (
            <TableSkeleton label="正在读取账号" columns={6} rows={8} />
          ) : (
            // 邀请和重新读取都失败时有两个原因，各占一行
            <p role="alert" className="text-sm whitespace-pre-line text-destructive">
              {error}
            </p>
          )}
        </CardContent>
      </Card>

      {/* 一次都没读到时，原因写在上面的卡片里 */}
      <PageMessages error={data ? error : null} onDismissError={dismissError} />
      {issued.length > 0 && <IssuedLinksDialog links={issued} onClose={() => setIssued([])} />}
      {editing && (
        <EditProfileDialog
          account={editing}
          onSave={async (person) => {
            await saveProfile(editing.username, person);
            await refresh();
            await refreshSelf(editing);
          }}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}
