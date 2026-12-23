// 材料确认页拆分合并文件的状态：打开哪份、提交中、报错；拆分、重新拆分、撤销都改已上传的材料列表
import { useRef, useState } from 'react';
import { splitMaterial } from '@/lib/api';
import {
  initialSections,
  partsOf,
  replaceMaterial,
  startsFromSuggestion,
  toPieces,
  type Section,
} from '@/lib/material-split';
import { withDetectedTypes } from '@/lib/materials';
import type { ParsedFile } from '@/lib/types';
import type { UploadSession } from '@/lib/upload-session';

/** 正在拆分的合并文件 */
export interface SplitTarget {
  file: File;
  material: ParsedFile;
  sections: Section[];
  /** sections 是系统建议的分界（不是律师上次的划分） */
  suggested: boolean;
}

export function useMaterialSplit(
  session: UploadSession | null,
  updateMaterials: (update: (files: ParsedFile[]) => ParsedFile[]) => void,
) {
  // 拆分前的整份材料（按上传序号），撤销与重新拆分用
  const [originals, setOriginals] = useState<Record<number, ParsedFile>>({});
  const [target, setTarget] = useState<SplitTarget | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // 每次拆分、清空加一：清空之后才拆完的，不能换进后来上传的材料里（上传序号会重复）
  const seq = useRef(0);

  /** 拆出来的一份 → 它的合并文件；没拆过的就是它自己 */
  const originalOf = (m: ParsedFile): ParsedFile | undefined =>
    m.origin && m.upload_index != null ? originals[m.upload_index] : m;

  const open = (m: ParsedFile) => {
    const material = originalOf(m);
    if (!session || !material || material.upload_index == null) return;
    const parts = partsOf(session.result.files, material.upload_index);
    setError(null);
    setTarget({
      file: session.sources[material.upload_index],
      material,
      sections: initialSections(material, parts),
      suggested: startsFromSuggestion(material, parts),
    });
  };

  const confirm = async (sections: Section[]) => {
    if (!target || !session) return;
    const { material, file } = target;
    const mine = ++seq.current;
    setSubmitting(true);
    setError(null);
    try {
      const names = session.result.files
        .filter((f) => f.upload_index !== material.upload_index)
        .map((f) => f.filename);
      const parts = withDetectedTypes(
        await splitMaterial(material, file, toPieces(sections), names),
      );
      if (mine !== seq.current) return;
      setOriginals((o) => ({ ...o, [material.upload_index as number]: material }));
      updateMaterials((files) => replaceMaterial(files, material, parts));
      setTarget(null);
    } catch (e) {
      if (mine === seq.current) setError(e instanceof Error ? e.message : '拆分失败，请重试');
    } finally {
      if (mine === seq.current) setSubmitting(false);
    }
  };

  const undo = (m: ParsedFile) => {
    const original = originalOf(m);
    if (original) updateMaterials((files) => replaceMaterial(files, original, [original]));
  };

  const clear = () => {
    seq.current++;
    setOriginals({});
    setTarget(null);
    setSubmitting(false);
    setError(null);
  };

  return { target, submitting, error, open, close: () => setTarget(null), confirm, undo, clear };
}
