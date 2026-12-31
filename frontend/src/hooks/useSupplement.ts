// 补充材料页的状态（#598）：案件里已有的材料、去掉和改类型的选择、新增的文件，以及提交和没受理的原因。
// 放在工作台一级，切换页面、登录过期换成登录页，回来都还在；受理了、或律师确认不要了才清空
import { useEffect, useRef, useState } from 'react';
import type { useComplaintFlow } from '@/hooks/useComplaintFlow';
import { useMaterialSplit } from '@/hooks/useMaterialSplit';
import { useMaterialUpload } from '@/hooks/useMaterialUpload';
import { CaseChangedError } from '@/lib/api';
import { reloadNotice } from '@/lib/conflict-notice';
import type { LeaveRisk } from '@/lib/opened-case';
import {
  allMaterials,
  alreadyListed,
  CHANGED_ELSEWHERE,
  choicesChanged,
  keptNames,
  noneKept,
  savedMaterials,
  supplementRequest,
  type SavedChoice,
  type SavedChoices,
  type SentFile,
  withSent,
} from '@/lib/supplement';
import { canRetryLater, fetchCaseMaterials, submitSupplement } from '@/lib/supplement-api';
import { submitSaved } from '@/lib/supplement-submit';
import type { CaseMaterials } from '@/lib/types';
import type { UploadSession } from '@/lib/upload-session';

export type Supplement = ReturnType<typeof useSupplement>;

/** 读到的已有材料；key 是哪一次读的 */
interface Listed {
  key: string;
  list: CaseMaterials;
}

/** 没受理的原因 */
interface Refusal {
  reason: string;
  /** 材料不用动，稍后再点就行 */
  canRetry: boolean;
  /** 说的是哪组材料：改过之后就不再显示 */
  choices: SavedChoices;
  session: UploadSession | null;
}

interface SupplementOptions {
  flow: ReturnType<typeof useComplaintFlow>;
  /** 受理了：律师离开了也要在结束时提醒 */
  onAnalyzing: (runId: string) => void;
  /** 没成功或没收到答复，要向服务器核对到底开始了没有 */
  onUnsure: () => void;
  confirmDiscard: (risk: LeaveRisk) => Promise<boolean>;
}

const messageOf = (err: unknown) => (err instanceof Error ? err.message : '没能重新分析，请重试');

export function useSupplement({ flow, onAnalyzing, onUnsure, confirmDiscard }: SupplementOptions) {
  /** 正在给哪个案件补充；没在补充为 null */
  const [runId, setRunId] = useState<string | null>(null);
  const [listed, setListed] = useState<Listed | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [choices, setChoices] = useState<SavedChoices>({});
  const [starting, setStarting] = useState(false);
  const [refusal, setRefusal] = useState<Refusal | null>(null);
  // 案件重新载入过（caseSeq）、点了「重试」，都要重新读：读到之前不再显示原来的列表，也不能提交
  const listKey = `${flow.caseSeq}:${attempt}`;
  const ready = listed?.key === listKey && !loadError;
  const materials = listed?.list.materials ?? [];
  const saved = savedMaterials(materials, choices);
  const upload = useMaterialUpload(keptNames(saved));
  const split = useMaterialSplit(upload.session, upload.updateMaterials, keptNames(saved));
  const added = upload.session?.result.files ?? [];
  // 每次提交、清空加一：清空之后才有结果的那次提交，不能动页面
  const seq = useRef(0);
  // 没收到答复的那几次提交加的材料
  const unanswered = useRef<SentFile[]>([]);

  // 案件在别处又开始分析时转到进度页，选好的先留着，分析完回来接着选
  const visible = runId !== null && flow.step === 'review' && flow.caseState?.run_id === runId;
  const busy = runId !== null && (upload.files.length > 0 || choicesChanged(materials, choices));

  const clear = () => {
    seq.current++;
    unanswered.current = [];
    upload.clear();
    split.clear();
    setRunId(null);
    setListed(null);
    setLoadError(null);
    setChoices({});
    setStarting(false);
    setRefusal(null);
  };

  /** 换上读到的列表。上次提交没收到答复、其实受理了的，新增的文件已在列表里，从新增里清掉 */
  const onListed = useRef<(list: CaseMaterials) => void>(() => {});
  onListed.current = (list) => {
    setListed({ key: listKey, list });
    setLoadError(null);
    if (upload.pending.length > 0 || !alreadyListed(added, list.materials, unanswered.current)) return;
    unanswered.current = [];
    upload.clear();
    split.clear();
    setRefusal((r) => r && { ...r, session: null }); // 说明照样显示
  };
  const onListFailed = useRef<(err: unknown) => void>(() => {});
  onListFailed.current = (err) => {
    if (!(err instanceof CaseChangedError)) return setLoadError(messageOf(err));
    flow.loadCase(err.latest, reloadNotice(flow.save, err.latest)); // 正在分析：转到进度页
    if (!busy) clear();
  };
  // 律师的选择按编号记着，重新读取后还对得上
  useEffect(() => {
    if (!visible || !runId) return;
    const ctrl = new AbortController();
    setLoadError(null);
    fetchCaseMaterials(runId, ctrl.signal).then(
      (next) => !ctrl.signal.aborted && onListed.current(next),
      (err: unknown) => !ctrl.signal.aborted && onListFailed.current(err),
    );
    return () => ctrl.abort();
  }, [visible, runId, listKey]);

  const start = async () => {
    if (!runId || !ready) return;
    const mine = ++seq.current;
    const isCurrent = () => mine === seq.current;
    setStarting(true);
    setRefusal(null);
    try {
      const outcome = await submitSaved({
        settle: flow.settle,
        confirmDiscard,
        version: flow.currentVersion,
        isCurrent,
        listed: materials,
        fetchList: () => fetchCaseMaterials(runId),
        send: (version) =>
          submitSupplement(runId, supplementRequest(version, saved, added)).catch((err: unknown) => {
            if (canRetryLater(err)) unanswered.current = withSent(unanswered.current, added, materials);
            throw err;
          }),
      });
      if (outcome.type === 'started') {
        onAnalyzing(runId);
        flow.showRestarted(runId);
      }
      if (!isCurrent()) return;
      setStarting(false);
      if (outcome.type === 'started') return clear();
      if (outcome.type === 'left') return;
      const changed = { reason: CHANGED_ELSEWHERE, canRetry: false, choices, session: upload.session };
      if (outcome.type === 'relisted') {
        setRefusal(changed);
        return onListed.current(outcome.list);
      }
      // 正在分析的，可能就是刚才那次：留着选好的文件会再加一遍，不留；其余留着，按最新的材料接着选
      const analyzing = outcome.latest.status === 'analyzing';
      flow.loadCase(outcome.latest, analyzing ? { kind: 'supplement' } : { kind: 'edits', lost: {} });
      if (analyzing) return clear();
      setRefusal(changed);
    } catch (err) {
      onUnsure();
      if (!isCurrent()) return;
      setStarting(false);
      const reason = messageOf(err);
      setRefusal({ reason, canRetry: canRetryLater(err), choices, session: upload.session });
    }
  };

  const choose = (id: string, choice: SavedChoice) =>
    setChoices((all) => ({ ...all, [id]: { ...all[id], ...choice } }));

  const current = refusal?.choices === choices && refusal.session === upload.session;
  return {
    runId,
    visible,
    busy,
    /** 已有的材料；还没读到为 null */
    saved: ready ? saved : null,
    /** 还没读到时占几行：重新读取时按原来的份数 */
    placeholderRows: materials.length || 3,
    loadError,
    retryLoad: () => setAttempt((n) => n + 1),
    choose,
    upload,
    split,
    /** 重新分析用的全部材料 */
    materials: allMaterials(saved, added),
    added,
    noneKept: ready && noneKept(saved),
    starting,
    refusal: current ? refusal : null,
    start,
    enter: () => setRunId(flow.caseState?.run_id ?? null),
    clear,
  };
}
