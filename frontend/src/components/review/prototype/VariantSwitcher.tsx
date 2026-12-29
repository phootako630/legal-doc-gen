// 【原型，勿合并】?variant= 切换：now 现状 / A 需处理清单 / B 只改排版。切换条只在开发环境显示
import { useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';

const VARIANTS = { now: '现状', A: '需处理清单', B: '只改排版' } as const;
export type Variant = keyof typeof VARIANTS;
const KEYS = Object.keys(VARIANTS) as Variant[];

// eslint-disable-next-line react-refresh/only-export-components -- 原型
export function useVariant() {
  const [variant, setVariant] = useState<Variant>(() => {
    const v = new URLSearchParams(window.location?.search).get('variant');
    return KEYS.find((k) => k === v) ?? 'now';
  });
  const change = (v: Variant) => {
    const url = new URL(window.location.href);
    url.searchParams.set('variant', v);
    window.history.replaceState(null, '', url);
    setVariant(v);
  };
  return [variant, change] as const;
}

export function VariantSwitcher({ variant, onChange }: { variant: Variant; onChange: (v: Variant) => void }) {
  if (!import.meta.env.DEV) return null;
  const step = (d: number) => onChange(KEYS[(KEYS.indexOf(variant) + d + KEYS.length) % KEYS.length]);
  return (
    <div data-prototype-switcher className="fixed bottom-4 left-1/2 z-50 flex -translate-x-1/2 items-center gap-3 rounded-lg bg-foreground px-4 py-2 text-sm text-background">
      <button type="button" className="rounded-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50" aria-label="上一个方案" onClick={() => step(-1)}><ChevronLeft className="size-4" /></button>
      原型 {variant}：{VARIANTS[variant]}
      <button type="button" className="rounded-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50" aria-label="下一个方案" onClick={() => step(1)}><ChevronRight className="size-4" /></button>
    </div>
  );
}
