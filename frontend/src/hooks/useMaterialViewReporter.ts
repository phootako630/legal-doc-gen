// 审核工作区的「查看字段材料」上报（#244 / #258）：按 lib/material-view-report 的时机上报，组件卸载时取消计时
import { useEffect, useRef, useState } from 'react';
import { reportMaterialView } from '@/lib/api';
import { createMaterialViewReporter } from '@/lib/material-view-report';

export function useMaterialViewReporter(runId: string) {
  // 计时期间会话编号可能随 resume 替换的案件状态更新，报时取最新的
  const runRef = useRef(runId);
  useEffect(() => {
    runRef.current = runId;
  }, [runId]);
  const [reporter] = useState(() =>
    createMaterialViewReporter((field) => void reportMaterialView(runRef.current, field)),
  );
  useEffect(() => () => reporter.dispose(), [reporter]);
  return reporter;
}
