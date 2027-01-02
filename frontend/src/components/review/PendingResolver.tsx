// agent 断点决策 UI：把 interrupt 抛出的 pending（冲突/确认）呈现给律师，
// 律师逐字段确定取值后提交，经 /api/resume 恢复 agent（可多轮往返直至 pending=null）。
// 审核工作区（#255）：点某个候选值同时在右侧材料面板显示它的来源（onOptionFocus）；选哪个值仍由律师定。
import { ChoiceChip } from '@/components/layout/ChoiceChip';
import { FormField } from '@/components/layout/FormField';
import { Notice } from '@/components/layout/Notice';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Check, FilePlus2, Loader2, TriangleAlert } from 'lucide-react';
import { fieldNameMap } from '@/lib/field-map';
import { plainOptions } from '@/lib/review-workspace';
import { sourceText } from '@/lib/source-text';
import { previousAnswer } from '@/lib/supplement-changes';
import type { FieldOption, PendingDecision } from '@/lib/types';

interface PendingResolverProps {
  pending: PendingDecision; // kind 为 'conflict' | 'confirm'
  /** 各待决字段的输入值（字段 key → 值） */
  values: Record<string, string>;
  onValuesChange: (values: Record<string, string>) => void;
  loading: boolean;
  error: string | null;
  onResume: (decisions: Record<string, string>) => void;
  onBack: () => void;
  /** 不能补充的案件不传，不显示按钮 */
  onSupplement?: () => void;
  /** 律师点了某个字段的候选值（审核工作区：材料面板显示它的来源） */
  onOptionFocus: (key: string, option: FieldOption) => void;
}

export function PendingResolver({
  pending,
  values,
  onValuesChange,
  loading,
  error,
  onResume,
  onBack,
  onSupplement,
  onOptionFocus,
}: PendingResolverProps) {
  // 每个待决字段的输入值由父组件持有（初值见 pendingInputs）：工作区换布局时本组件会重新挂载
  const setValues = (update: (s: Record<string, string>) => Record<string, string>) =>
    onValuesChange(update(values));

  const isConfirm = pending.kind === 'confirm';
  const title = isConfirm ? '请您确认' : '有内容对不上，请您确定';
  const desc = isConfirm
    ? '确认后系统继续分析'
    : '请对照上传材料，确定正确的内容';

  const handleSubmit = () => {
    // 提交律师确认的取值；trim 后为空的字段按 null 提交（表示仍缺失）
    const decisions: Record<string, string> = {};
    for (const key of pending.field_keys) {
      decisions[key] = values[key]?.trim() ?? '';
    }
    onResume(decisions);
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <TriangleAlert className="h-4 w-4 text-status-review" />
          {title}
        </CardTitle>
        <CardDescription>{desc}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {/* agent 抛出的中文说明（含各来源具体数值） */}
        <Notice icon={null} role="note">
          <p className="whitespace-pre-wrap">{sourceText(pending.question)}</p>
        </Notice>

        {/* 逐字段取值 */}
        <div className="space-y-4">
          {pending.field_keys.map((key) => (
            <div key={key} className="space-y-1.5">
              {/* 只显示中文字段名：律师不看英文字段 key（UX 审计 P2-8） */}
              <FormField label={fieldNameMap[key] ?? '待确认的内容'}>
                <Input
                  value={values[key] ?? ''}
                  disabled={loading}
                  placeholder="请填写；暂不确定可留空，起诉状会写【待补充】"
                  onChange={(e) => setValues((s) => ({ ...s, [key]: e.target.value }))}
                />
              </FormField>
              {/* 补充材料（或改选本案合同）后重新问的：写明之前定的值，不替律师填进输入框 */}
              {previousAnswer(pending.previous_values, key) && (
                <p className="text-sm">{previousAnswer(pending.previous_values, key)}</p>
              )}
              {/* 冲突字段的候选值：各来源的值及推算值，点选即回填，来源写在值下方 */}
              {(pending.field_options?.[key] ?? []).length > 0 && (
                <>
                  <div className="flex flex-wrap gap-2 pt-0.5">
                    {(pending.field_options?.[key] ?? []).map((opt) => (
                      <ChoiceChip
                        key={opt.value}
                        selected={values[key] === opt.value}
                        disabled={loading}
                        onClick={() => {
                          setValues((s) => ({ ...s, [key]: opt.value }));
                          onOptionFocus(key, opt);
                        }}
                        className="flex flex-col items-start text-left"
                      >
                        <span className="text-sm font-medium text-foreground">{opt.value}</span>
                        <span className="text-xs text-muted-foreground">{sourceText(opt.source)}</span>
                      </ChoiceChip>
                    ))}
                  </div>
                  {/* 输入框预填了现值时看不到占位提示：明确告诉律师候选之外可以自己填 */}
                  <p className="text-xs text-muted-foreground">
                    如均不正确，可直接在上方输入框中填写。
                  </p>
                </>
              )}
              {/* 若 agent 提供候选值，作为快捷填充 */}
              {plainOptions(pending, key).length > 0 && (
                <div className="flex flex-wrap gap-2 pt-0.5">
                  {plainOptions(pending, key).map((opt) => (
                    <ChoiceChip
                      key={opt}
                      selected={values[key] === opt}
                      disabled={loading}
                      onClick={() => setValues((s) => ({ ...s, [key]: opt }))}
                    >
                      {pending.option_notes?.[opt] ? `${opt}（${pending.option_notes[opt]}）` : opt}
                    </ChoiceChip>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>

        {error && (
          <p className="flex items-center gap-1.5 text-xs text-destructive">
            <TriangleAlert className="h-3.5 w-3.5" />
            {error}
          </p>
        )}

        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Button variant="outline" onClick={onBack} disabled={loading}>
              <FilePlus2 />
              新建案件
            </Button>
            {onSupplement && (
              <Button variant="outline" onClick={onSupplement} disabled={loading}>补充材料</Button>
            )}
          </div>
          <Button onClick={handleSubmit} disabled={loading} className="min-w-40">
            {loading ? (
              <>
                <Loader2 className="animate-spin" />
                提交中…
              </>
            ) : (
              <>
                <Check />
                提交并继续
              </>
            )}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
