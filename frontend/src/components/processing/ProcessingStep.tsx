// 第二步：智能分析——轮询后端真实阶段驱动进度展示。分析在后台跑，离开本页不影响；
// 回来时（切换页面、重新登录、刷新、从「我的案件」打开）重新挂载，按案件编号接着等即可
import { useCallback, useEffect, useRef, useState } from 'react';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { StepProgress, type SubStep, type SubStepStatus } from './StepProgress';
import { POLL_MS, waitForCase, type AnalysisSource } from '@/lib/analysis-source';
import { fetchAnalyzeProgress } from '@/lib/api';
import type { CaseState, LlmProgress } from '@/lib/types';

interface ProcessingStepProps {
  source: AnalysisSource;
  /** 分析结束：完成、停在断点或失败 */
  onDone: (result: CaseState) => void;
  /** 离开本页去上传下一个案件 */
  onNewCase: () => void;
  onOpenCases: () => void;
}

/** 后端三个 LLM 阶段（与 /api/analyze/progress 返回的 stage 名一一对应） */
type StageKey = 'checklist' | 'extract' | 'validate';

const STAGE_ORDER: StageKey[] = ['checklist', 'extract', 'validate'];

const STAGE_BY_NAME: Record<string, StageKey> = {
  材料清点: 'checklist',
  字段抽取: 'extract',
  校验高亮: 'validate',
};

const STAGE_LABELS: Record<StageKey, string> = {
  checklist: '材料清点',
  extract: '抽取字段',
  validate: '交叉校验',
};

const STAGE_SUMMARIES: Record<StageKey, string> = {
  checklist: '材料清点完成',
  extract: '字段抽取完成',
  validate: '校验完成，可进入审核',
};

/** 各阶段的预计耗时提示（基于 DeepSeek 实际观测，帮律师建立等待预期） */
const STAGE_HINTS: Record<StageKey, string> = {
  checklist: '正在核对材料是否齐全（扫描版审批表要先识别文字，稍慢一些）',
  extract: '正在逐字段抽取并标注出处，本步最耗时，通常需要 1–2 分钟',
  validate: '正在交叉校验各文件间的数据一致性，通常需要 30–60 秒',
};

type Phase = 'running' | 'done' | 'error';

function buildSteps(
  phase: Phase,
  activeStage: StageKey,
  elapsed: number,
  errorMsg: string,
): SubStep[] {
  const activeIdx = STAGE_ORDER.indexOf(activeStage);

  const llmSteps = STAGE_ORDER.map((stage, idx): SubStep => {
    let status: SubStepStatus;
    if (phase === 'done' || idx < activeIdx) status = 'done';
    else if (idx > activeIdx) status = 'pending';
    else status = phase === 'error' ? 'error' : 'active';

    return {
      label: STAGE_LABELS[stage],
      status,
      summary: STAGE_SUMMARIES[stage],
      error: status === 'error' ? errorMsg : undefined,
      activeHint:
        status === 'active'
          ? `${STAGE_HINTS[stage]}（已用时 ${elapsed} 秒）`
          : undefined,
    };
  });

  // 文件解析在上传步骤已完成，这里作为已完成步骤展示，让律师看到完整链路
  return [
    { label: '解析文件', status: 'done', summary: '上传时已完成' },
    ...llmSteps,
  ];
}

export function ProcessingStep({ source, onDone, onNewCase, onOpenCases }: ProcessingStepProps) {
  const [phase, setPhase] = useState<Phase>('running');
  const [activeStage, setActiveStage] = useState<StageKey>('checklist');
  const [elapsed, setElapsed] = useState(0);
  const [errorMsg, setErrorMsg] = useState('');
  const [attempt, setAttempt] = useState(0); // 第几次尝试：点重试加一
  const onDoneRef = useRef(onDone);
  onDoneRef.current = onDone;

  // elapsed 由后端计算，避免前后端时钟不一致
  const showProgress = useCallback((p: LlmProgress | null) => {
    if (!p?.active || !(p.stage in STAGE_BY_NAME)) return;
    setActiveStage(STAGE_BY_NAME[p.stage]);
    setElapsed(p.stage_elapsed_s);
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    setPhase('running');
    setActiveStage('checklist');
    setElapsed(0);
    waitForCase(source, ctrl.signal, showProgress).then(
      (result) => {
        // 已离开本页（可能正在看另一个案件）：迟到的结果不能替换页面上的内容
        if (ctrl.signal.aborted || !result) return;
        if (result.status === 'failed') return onDoneRef.current(result);
        setPhase('done');
        // 稍停片刻让律师看到全部完成的绿勾，再推进到审核页（命中断点则由审核页处理 pending）
        setTimeout(() => {
          if (!ctrl.signal.aborted) onDoneRef.current(result);
        }, 600);
      },
      (err: unknown) => {
        if (ctrl.signal.aborted) return;
        setErrorMsg(err instanceof Error ? err.message : '分析失败，请重试');
        setPhase('error');
      },
    );
    return () => ctrl.abort();
  }, [source, attempt, showProgress]);

  // 只记着请求编号的（升级前发起）：等结果期间每秒按编号查一次后端真实阶段
  const analyzeKey = source.kind === 'key' ? source.analyzeKey : null;
  useEffect(() => {
    if (phase !== 'running' || !analyzeKey) return;
    const timer = setInterval(
      async () => showProgress(await fetchAnalyzeProgress(analyzeKey)),
      POLL_MS,
    );
    return () => clearInterval(timer);
  }, [phase, analyzeKey, showProgress]);

  const steps = buildSteps(phase, activeStage, elapsed, errorMsg);
  // 还没受理的，材料只在这一页，离开会丢
  const canLeave = source.kind !== 'start';

  return (
    <Card className="shadow-sm">
      <CardHeader className="border-b border-border pb-5">
        <CardTitle className="text-base font-semibold">正在分析案件材料</CardTitle>
        <CardDescription>系统正在清点材料、抽取字段并交叉校验，通常需要几分钟</CardDescription>
      </CardHeader>
      <CardContent className="px-10 py-10">
        <StepProgress
          steps={steps}
          onRetry={phase === 'error' ? () => setAttempt((n) => n + 1) : undefined}
        />
        {phase === 'error' && (
          <Button variant="outline" onClick={onNewCase} className="mt-6">
            重新上传材料
          </Button>
        )}
        {phase !== 'error' && canLeave && (
          <div className="mt-10 flex flex-wrap items-center justify-between gap-4 rounded-lg border border-primary/30 bg-primary/5 px-5 py-4">
            <p className="text-sm">
              <span className="font-medium">不用在这里等。</span>
              离开后分析照常进行，结束时右下角会提醒您。
            </p>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={onOpenCases}>
                查看我的案件
              </Button>
              <Button size="sm" onClick={onNewCase}>
                上传下一个案件
              </Button>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
