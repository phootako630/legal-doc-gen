// 第二步：智能分析——启动或接回一次分析，轮询后端真实阶段驱动进度展示。
// 离开本页后回来（切换页面、重新登录、刷新）都会重新挂载：同一请求编号后端只分析一次，接着等即可
import { useCallback, useEffect, useRef, useState } from 'react';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { StepProgress, type SubStep, type SubStepStatus } from './StepProgress';
import {
  analyzeCase,
  fetchAnalyzeProgress,
  fetchAnalyzeResult,
  fetchCase,
  fetchCaseProgress,
} from '@/lib/api';
import type { AnalysisSource } from '@/hooks/useComplaintFlow';
import type { CaseState, LlmProgress } from '@/lib/types';

interface ProcessingStepProps {
  source: AnalysisSource;
  onDone: (result: CaseState) => void;
  /** 分析失败、重试也不行时，回上传页重新开始 */
  onReupload: () => void;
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

const POLL_MS = 1000;

const pause = () => new Promise<void>((resolve) => setTimeout(resolve, POLL_MS));

/** 等到分析结束，取回案件；从「我的案件」打开的靠轮询得知跑完没有，顺带报告进度 */
async function waitForCase(
  source: AnalysisSource,
  signal: AbortSignal,
  onProgress: (p: LlmProgress | null) => void,
): Promise<CaseState> {
  if (source.kind === 'upload') {
    return analyzeCase(source.uploadResult.files, source.internetAllowed, source.analyzeKey);
  }
  if (source.kind === 'key') return fetchAnalyzeResult(source.analyzeKey, signal);
  while (!signal.aborted) {
    const p = await fetchCaseProgress(source.runId);
    if (p?.active === false) break;
    if (!signal.aborted) onProgress(p);
    await pause();
  }
  return fetchCase(source.runId, signal);
}

export function ProcessingStep({ source, onDone, onReupload }: ProcessingStepProps) {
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
        if (ctrl.signal.aborted) return;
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

  // 等分析请求返回期间，每秒按请求编号查一次后端真实阶段
  const analyzeKey = source.kind === 'case' ? null : source.analyzeKey;
  useEffect(() => {
    if (phase !== 'running' || !analyzeKey) return;
    const timer = setInterval(
      async () => showProgress(await fetchAnalyzeProgress(analyzeKey)),
      POLL_MS,
    );
    return () => clearInterval(timer);
  }, [phase, analyzeKey, showProgress]);

  const steps = buildSteps(phase, activeStage, elapsed, errorMsg);

  return (
    <Card className="shadow-sm">
      <CardHeader className="border-b border-border pb-5">
        <CardTitle className="text-base font-semibold">正在分析案件材料</CardTitle>
        <CardDescription>请稍候，系统正在清点材料、抽取字段并交叉校验…</CardDescription>
      </CardHeader>
      <CardContent className="px-10 py-10">
        <StepProgress
          steps={steps}
          onRetry={phase === 'error' ? () => setAttempt((n) => n + 1) : undefined}
        />
        {phase === 'error' && (
          <Button variant="outline" onClick={onReupload} className="mt-6">
            重新上传材料
          </Button>
        )}
      </CardContent>
    </Card>
  );
}
