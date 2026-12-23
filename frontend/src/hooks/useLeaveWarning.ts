// 刷新或关闭页面会丢东西时，浏览器先弹「确定离开？」：有材料还没传完、或有修改没存上。其余时候不打扰
import { useEffect, useRef } from 'react';

/** wouldLose 在律师要离开的那一刻才调用，按当时的情况判断 */
export function useLeaveWarning(wouldLose: () => boolean): void {
  const latest = useRef(wouldLose);
  latest.current = wouldLose;
  useEffect(() => {
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      if (!latest.current()) return;
      e.preventDefault();
      // 旧版浏览器需要设置 returnValue 才会弹窗；提示文字由浏览器决定，自定义文字不会显示
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
  }, []);
}
