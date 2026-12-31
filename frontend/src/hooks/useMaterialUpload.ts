// 上传文件的状态：选了哪些文件、上传进度、已上传的材料。再次上传只传新增的文件（lib/upload-session）。上传页、补充材料页共用
import { useCallback, useEffect, useRef, useState } from 'react';
import { fetchUploadProgress, uploadFiles } from '@/lib/api';
import { withDetectedTypes } from '@/lib/materials';
import { newRequestKey } from '@/lib/request-key';
import { mergeSelectedFiles, totalSizeError } from '@/lib/upload-limits';
import type { DocType, ParsedFile, UploadProgress } from '@/lib/types';
import {
  addUpload,
  dropFile,
  keepSelected,
  pendingFiles,
  takenNames,
  withFiles,
  type UploadSession,
} from '@/lib/upload-session';

/** reserved：不能重用的文件名，补充材料时传案件里保留的那些 */
export function useMaterialUpload(reserved: string[] = []) {
  const [files, setFilesState] = useState<File[]>([]);
  // 最新的文件列表：上传要几分钟，结果回来时按它去掉途中移除的文件
  const filesRef = useRef<File[]>([]);
  // 这次正在上传的文件；没在上传时为空
  const [sending, setSending] = useState<File[]>([]);
  const loading = sending.length > 0;
  const [error, setError] = useState<string | null>(null);
  const [session, setSession] = useState<UploadSession | null>(null);
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  // 本次上传的进度 id：轮询只读自己这次上传的进度，多人同时上传互不干扰
  const progressIdRef = useRef<string | null>(null);
  // 每次上传、清空加一：清空之后才传完的那次不算数
  const seq = useRef(0);

  // 上传期间每秒轮询后端进度；上传结束（loading 变 false）自动停止并清空
  useEffect(() => {
    if (!loading) {
      setProgress(null);
      return;
    }
    const timer = setInterval(async () => {
      const pid = progressIdRef.current;
      if (!pid) return;
      const p = await fetchUploadProgress(pid);
      // 轮询可能在上传请求返回后才响应，只在任务仍活跃时更新，避免残留旧进度
      if (p?.active) setProgress(p);
    }, 1000);
    return () => clearInterval(timer);
  }, [loading]);

  const setFiles = useCallback((next: File[]) => {
    filesRef.current = next;
    setFilesState(next);
  }, []);

  const addFiles = useCallback(
    (incoming: File[]) => {
      setFiles(mergeSelectedFiles(filesRef.current, incoming));
      setError(null);
    },
    [setFiles],
  );

  const removeFile = (file: File) => {
    setFiles(filesRef.current.filter((f) => f !== file));
    setSession((s) => (s ? dropFile(s, file) : s));
  };

  const pending = pendingFiles(files, session);

  const submit = async () => {
    if (pending.length === 0) { setError('请至少上传一个文件'); return; }
    const tooLarge = totalSizeError(pending);
    if (tooLarge) { setError(tooLarge); return; }
    const mine = ++seq.current;
    setSending(pending);
    setError(null);
    try {
      const progressId = newRequestKey();
      progressIdRef.current = progressId;
      const taken = takenNames(session?.result.files ?? [], reserved);
      const result = await uploadFiles(pending, progressId, taken);
      if (mine !== seq.current) return;
      // 上传后先停在材料确认：律师核对每份文件的类型（认错可改）、看到解析失败的文件，再开始分析
      const detected = { ...result, files: withDetectedTypes(result.files) };
      const selected = filesRef.current;
      setSession((s) => keepSelected(addUpload(s, pending, detected), selected));
    } catch (e) {
      if (mine === seq.current) setError(e instanceof Error ? e.message : '上传失败，请重试');
    } finally {
      if (mine === seq.current) setSending([]);
    }
  };

  const updateMaterials = (update: (files: ParsedFile[]) => ParsedFile[]) =>
    setSession((s) => (s ? withFiles(s, update(s.result.files)) : s));

  /** index 是材料在已上传的全部材料里的下标 */
  const changeType = (index: number, type: DocType) =>
    updateMaterials((all) => all.map((f, i) => (i === index ? { ...f, identified_type: type } : f)));

  const clear = () => {
    seq.current++;
    setFiles([]);
    setSession(null);
    setError(null);
    setSending([]);
  };

  return {
    files, pending, sending, session, loading, error, progress,
    addFiles, removeFile, submit, updateMaterials, changeType, clear,
  };
}
