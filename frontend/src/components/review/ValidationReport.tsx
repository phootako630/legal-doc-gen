// 核对结果：顶部为确定性代码校验结论（权威，律师改字段后重算，#216），下方为 LLM 生成的自然语言说明（分析时写的，不重写）
import type { ReactNode } from 'react';
import { Notice } from '@/components/layout/Notice';
import { RECHECK_FAILED_NOTE, REPORT_OUTDATED_NOTE } from '@/lib/live-validations';
import type { ValidationCheck } from '@/lib/types';

interface ValidationReportProps {
  report: string;
  validations?: ValidationCheck[];
  /** 律师改过字段：「说明」上方提示它基于分析时的数据 */
  edited?: boolean;
  /** 重算失败：提示结论可能不是最新（仍显示上一次的结论） */
  stale?: boolean;
  /** 【原型】替换说明正文 */
  body?: ReactNode;
}

/** 确定性校验结论小面板：绿=通过，琥珀=通过但需留意，橙=冲突，灰=信息不足未校验 */
function DeterministicChecks({ checks, stale }: { checks: ValidationCheck[]; stale: boolean }) {
  // 本案没有的情况（如没有转引战略合同）不列；该核对却没读到的照样列出，后端 ValidationCheck.relevant 同一口径
  const shown = checks.filter((c) => c.applicable || !c.passed);
  if (shown.length === 0) return null;

  return (
    <section className="mb-4">
      <p className="mb-2 text-xs font-semibold text-muted-foreground">系统核对</p>
      {stale && (
        <Notice dense role="status" icon={null} className="mb-2 text-xs">{RECHECK_FAILED_NOTE}</Notice>
      )}
      <ul className="flex flex-col gap-1.5">
        {shown.map((c) => {
          const color = !c.applicable
            ? 'bg-muted-foreground/50'
            : !c.passed
              ? 'bg-status-conflict'
              : c.needs_review
                ? 'bg-status-review'
                : 'bg-status-ok';
          const textColor = c.is_conflict
            ? 'text-status-conflict font-medium'
            : c.needs_review
              ? 'text-status-review'
              : 'text-foreground/80';
          return (
            <li key={c.key} className="flex items-start gap-2 text-sm">
              <span className={`mt-1.5 inline-block h-1.5 w-1.5 shrink-0 rounded-full ${color}`} />
              <span className={textColor}>{c.message}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function ValidationReport({
  report,
  validations = [],
  edited = false,
  stale = false,
  body,
}: ValidationReportProps) {
  const hasReport = report.trim().length > 0;

  if (!hasReport && validations.length === 0) {
    return <p className="text-sm text-muted-foreground">没有核对结果</p>;
  }

  return (
    <div>
      <DeterministicChecks checks={validations} stale={stale} />
      {hasReport && (
        <section className="border-t border-border pt-4">
          {edited && <p className="mb-2 text-xs text-status-review">{REPORT_OUTDATED_NOTE}</p>}
          <p className="mb-2 text-xs font-semibold text-muted-foreground">说明</p>
          {body ?? <p className="whitespace-pre-wrap text-sm text-foreground/85">{report}</p>}
        </section>
      )}
    </div>
  );
}
