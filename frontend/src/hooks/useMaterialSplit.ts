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
  /** 弹窗里当前的划分。放在这里而不是弹窗里：登录过期时弹窗会卸载，重新登录后还是律师划好的 */
  sections: Section[];
  /** 打开时填的是系统建议的分界（不是律师上次的划分） */
  suggested: boolean;
  /** 打开之后律师改过 */
  edited: boolean;
}

/** reserved：不能重用的文件名，同 useMaterialUpload */
export function useMaterialSplit(
  session: UploadSession | null,
  updateMaterials: (update: (files: ParsedFile[]) => ParsedFile[]) => void,
  reserved: string[] = [],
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
      edited: false,
    });
  };

  const edit = (update: (sections: Section[]) => Section[]) =>
    setTarget((t) => t && { ...t, sections: update(t.sections), edited: true });

  const confirm = async () => {
    if (!target || !session) return;
    const { material, file, sections } = target;
    const mine = ++seq.current;
    setSubmitting(true);
    setError(null);
    try {
      const names = session.result.files
        .filter((f) => f.upload_index !== material.upload_index)
        .map((f) => f.filename);
      const parts = withDetectedTypes(
        await splitMaterial(material, file, toPieces(sections), [...reserved, ...names]),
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

  const close = () => setTarget(null);
  return { target, submitting, error, open, edit, close, confirm, undo, clear };
}
