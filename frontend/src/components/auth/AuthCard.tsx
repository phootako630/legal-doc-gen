// 登录前页面的居中卡片：产品标志与名称 + 内容；邀请 / 重设链接页与离线页共用（手机宽度下收窄内边距）
import type { ReactNode } from 'react';
import { AppLogo } from '@/components/layout/AppLogo';
import { PRODUCT_NAME, PRODUCT_SUBTITLE } from '@/lib/product';

export function AuthCard({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-background px-4 py-6">
      <div className="w-full max-w-sm rounded-xl border border-border bg-white p-6 shadow-sm sm:p-8">
        <div className="mb-6 flex flex-col items-center gap-3 text-center">
          <AppLogo className="h-10 w-10" />
          <div>
            <h1 className="text-lg font-semibold text-foreground">{PRODUCT_NAME}</h1>
            <p className="text-xs text-muted-foreground">{PRODUCT_SUBTITLE}</p>
          </div>
        </div>
        {children}
      </div>
    </div>
  );
}
