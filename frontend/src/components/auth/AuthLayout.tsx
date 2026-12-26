// 登录前页面的版式：电脑上左边标题和表单、右边井道画面，手机上画面收成顶部横幅。登录页、邀请 / 重设链接页、连不上服务器页共用
import type { ReactNode } from 'react';
import { AppLogo } from '@/components/layout/AppLogo';
import { PRODUCT_NAME, PRODUCT_NAME_LINES, PRODUCT_SUBTITLE } from '@/lib/product';
import { EMPTY_FORM, type FormProgress } from '@/lib/shaft-motion';
import { cn } from '@/lib/utils';
import { ShaftScene } from './ShaftScene';

interface AuthLayoutProps {
  /** 大标题；不传就是产品名（登录页）。传了则产品名改放在左上角标志旁 */
  title?: ReactNode;
  /** 页面底部的一句帮助 */
  help?: string;
  /** 表单填写进度，决定主轿厢的楼层；没有表单时不传 */
  progress?: FormProgress;
  children?: ReactNode;
}

export function AuthLayout({ title, help, progress = EMPTY_FORM, children }: AuthLayoutProps) {
  // 手机横屏、平板上没有左右分栏，内容限宽居中，不横贯整屏
  const column = cn('mx-auto w-full lg:mx-0', title ? 'max-w-md' : 'max-w-96');
  return (
    <div
      className={cn(
        'relative min-h-screen bg-white',
        // 手机横幅的高度：邀请页内容长，横幅矮一些，尽早露出表单
        title ? '[--banner:max(16vh,5.5rem)]' : '[--banner:28vh]',
      )}
    >
      <main className="flex flex-col gap-6 px-5 pt-[calc(var(--banner)+1.5rem)] pb-8 lg:min-h-screen lg:w-[42%] lg:gap-8 lg:py-10 lg:pr-12 lg:pl-[7vw]">
        <div className="absolute top-4 left-4 z-10 flex items-center gap-3 rounded-lg bg-white py-1.5 pr-3 pl-1.5 font-semibold text-primary lg:static lg:p-0">
          <AppLogo className="h-10 w-10" />
          {title ? (
            <div className="leading-tight">
              {PRODUCT_NAME}
              <p className="text-xs font-normal text-muted-foreground">{PRODUCT_SUBTITLE}</p>
            </div>
          ) : (
            PRODUCT_SUBTITLE
          )}
        </div>

        <div className={cn(column, 'space-y-6 lg:my-auto lg:space-y-8')}>
          {title ? (
            <h1 className="text-2xl leading-tight font-extrabold break-words text-primary lg:text-4xl">
              {title}
            </h1>
          ) : (
            <h1 className="text-3xl leading-tight font-extrabold text-primary lg:text-[3.25rem]">
              {PRODUCT_NAME_LINES.map((line) => (
                <span key={line} className="lg:block">
                  {line}
                </span>
              ))}
            </h1>
          )}
          {children}
        </div>

        {help && <p className={cn(column, 'text-xs text-muted-foreground')}>{help}</p>}
      </main>

      {/* 电脑上固定不动：左边内容超出一屏时只滚表单 */}
      <ShaftScene
        {...progress}
        className="absolute inset-x-0 top-0 h-(--banner) lg:fixed lg:inset-y-0 lg:left-[42%] lg:h-auto"
      />
    </div>
  );
}
