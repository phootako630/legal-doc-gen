// 系统标志（法律天平图标）：页头与登录页共用；图形取自唯一来源 lib/scales-glyph.ts
import { GLYPH_SIZE, SCALES_GLYPH } from '@/lib/scales-glyph';
import { cn } from '@/lib/utils';

export function AppLogo({ className }: { className?: string }) {
  return (
    <div
      className={cn(
        'flex h-8 w-8 items-center justify-center rounded-md bg-primary text-primary-foreground',
        className,
      )}
    >
      <svg
        viewBox={`0 0 ${GLYPH_SIZE} ${GLYPH_SIZE}`}
        className="h-[62%] w-[62%] fill-current"
        aria-hidden
      >
        {SCALES_GLYPH.map((el, i) =>
          el.kind === 'circle' ? (
            <circle key={i} cx={el.cx} cy={el.cy} r={el.r} />
          ) : (
            <path key={i} d={el.d} />
          ),
        )}
      </svg>
    </div>
  );
}
