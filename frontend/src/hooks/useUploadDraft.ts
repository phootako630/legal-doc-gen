// 还没开始分析的一组材料：选的文件、上传结果、拆分、材料类型、联网开关，以及提交和没受理的原因。
// 放在工作台一级，不随上传页卸载：切换页面、登录过期换成登录页，回来都还在。受理了，或律师确认不要了，才清空；
// 换人登录时工作台整个重新挂载，不会带过去。
import { useEffect, useRef, useState } from 'react';
import { useMaterialSplit } from '@/hooks/useMaterialSplit';
import { useMaterialUpload } from '@/hooks/useMaterialUpload';
import { LoginRequiredError, RequestKeySpentError } from '@/lib/api';
import type { ParsedFile } from '@/lib/types';
import type { UploadSession } from '@/lib/upload-session';

export type UploadDraft = ReturnType<typeof useUploadDraft>;

/** 没受理的原因 */
interface Refusal {
  reason: string;
  /** 同一组材料稍后再点就行；请求编号不能再用时为 false，原因里已写明要怎么做 */
  canRetry: boolean;
  /** 说的是哪组材料：文件列表与上传结果 */
  files: File[];
  session: UploadSession;
}

/** onStart 受理后返回，没受理抛中文原因 */
export function useUploadDraft(
  signedIn: boolean,
  onStart: (files: ParsedFile[], internetAllowed: boolean) => Promise<void>,
) {
  const upload = useMaterialUpload();
  const split = useMaterialSplit(upload.session, upload.updateMaterials);
  const [internetAllowed, setInternetAllowed] = useState(true);
  const [starting, setStarting] = useState(false);
  const [refusal, setRefusal] = useState<Refusal | null>(null);
  // 每次提交、清空加一：清空之后才有结果的那次提交，不能动后来选的材料
  const seq = useRef(0);
  // 提交时登录已过期的那组材料：本人重新登录后接着发起，中途改过就不替律师发起
  const awaitingLogin = useRef<ParsedFile[] | null>(null);

  const clear = () => {
    seq.current++;
    awaitingLogin.current = null;
    upload.clear();
    split.clear();
    setInternetAllowed(true);
    setStarting(false);
    setRefusal(null);
  };

  const start = async () => {
    const { files: selected, session } = upload;
    if (!session) return;
    const { files } = session.result;
    const mine = ++seq.current;
    awaitingLogin.current = null;
    setStarting(true);
    setRefusal(null);
    try {
      await onStart(files, internetAllowed);
      if (mine === seq.current) clear();
    } catch (err) {
      if (mine !== seq.current) return;
      setStarting(false);
      if (err instanceof LoginRequiredError) awaitingLogin.current = files;
      const reason = err instanceof Error ? err.message : '没能开始分析，请重试';
      const canRetry = !(err instanceof RequestKeySpentError);
      setRefusal({ reason, canRetry, files: selected, session });
    }
  };

  useEffect(() => {
    if (!signedIn || !awaitingLogin.current) return;
    if (awaitingLogin.current === upload.session?.result.files) void start();
    awaitingLogin.current = null;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 只在重新登录时执行一次
  }, [signedIn]);

  // 增删文件、重新上传、改类型、拆分都会换成新的列表：原因说的不再是眼前这组，不显示
  const current = refusal?.files === upload.files && refusal.session === upload.session;

  return {
    upload,
    split,
    internetAllowed,
    setInternetAllowed,
    starting,
    refusal: current ? refusal : null,
    start,
    clear,
    /** 选中的、已上传的、拆分好的都随文件列表：列表空了才没有可丢的 */
    busy: upload.files.length > 0,
  };
}
