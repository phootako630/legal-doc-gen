// 限了行数的文字有没有被截掉：截掉了才给「展开」。宽度一变行数就变，所以跟着尺寸重新量
import { useEffect, useRef, useState } from 'react';

export function useClamped<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [clamped, setClamped] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const observer = new ResizeObserver(() => setClamped(el.scrollHeight > el.clientHeight + 1));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return { ref, clamped };
}
