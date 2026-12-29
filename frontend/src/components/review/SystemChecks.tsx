// 断点页的「核对结果」：代码校验的各项结论（#216）。审核页改用「需处理」清单（AttentionPanel）
import type { ValidationCheck } from '@/lib/types';

/** 圆点颜色：绿=通过，琥珀=通过但需留意，橙=冲突，灰=信息不足未校验 */
function dotColor(c: ValidationCheck): string {
  if (!c.applicable) return 'bg-muted-foreground/50';
  if (!c.passed) return 'bg-status-conflict';
  return c.needs_review ? 'bg-status-review' : 'bg-status-ok';
}

function textColor(c: ValidationCheck): string {
  if (c.is_conflict) return 'text-status-conflict font-medium';
  return c.needs_review ? 'text-status-review' : 'text-foreground/80';
}

export function SystemChecks({ validations }: { validations: ValidationCheck[] }) {
  // 本案没有的情况（如没有转引战略合同）不列；该核对却没读到的照样列出
  const shown = validations.filter((c) => c.applicable || !c.passed);
  if (shown.length === 0) return <p className="text-sm text-muted-foreground">没有核对结果</p>;
  return (
    <ul className="flex flex-col gap-1.5">
      {shown.map((c) => (
        <li key={c.key} className="flex items-start gap-2 text-sm">
          <span className={`mt-1.5 inline-block h-1.5 w-1.5 shrink-0 rounded-full ${dotColor(c)}`} />
          <span className={textColor(c)}>{c.message}</span>
        </li>
      ))}
    </ul>
  );
}
