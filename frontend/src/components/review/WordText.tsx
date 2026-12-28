// 材料面板里的 Word 材料（#247）：显示系统读出的文字（只读、保留段落换行），标出字段值的位置并滚动过去。
// 标哪一处由视图模型给出（后端按锚定结果算好，见 lib/word-material），这里不自己在文字里搜。
// 顶部说明文字以原文件为准。字段提示（原文未找到）与说明（文中另有 N 处相同文字、写法不同、律师修改后等）由外层
// MaterialNotice 显示在本组件上方，与 PDF 同一提示层。
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { fetchMaterialText } from '@/lib/api';
import { materialLoadErrorMessage } from '@/lib/review-workspace';
import { revealScroll } from '@/lib/material-reveal';
import { splitAtMark, type WordTextView } from '@/lib/word-material';
import { MaterialLoadError, MaterialLoading } from './MaterialLoadStatus';

type TextLoad =
  | { kind: 'loading' }
  | { kind: 'ok'; text: string }
  | { kind: 'error'; message: string };

interface WordTextProps {
  url: string;
  word: WordTextView;
  /** 正在看哪个字段（冲突时含来源）：换了就重新滚到标记处，没有标记的回到开头 */
  target: string;
}

export default function WordText({ url, word, target }: WordTextProps) {
  const [load, setLoad] = useState<TextLoad>({ kind: 'loading' });
  const boxRef = useRef<HTMLDivElement>(null);
  const markRef = useRef<HTMLElement>(null);

  // 同一份 Word 换字段时不重新取文字，只重新标位置
  useEffect(() => {
    setLoad({ kind: 'loading' });
    const abort = new AbortController();
    fetchMaterialText(url, abort.signal).then(
      (text) => setLoad({ kind: 'ok', text }),
      (e: unknown) => {
        if (!abort.signal.aborted) setLoad({ kind: 'error', message: materialLoadErrorMessage(e) });
      },
    );
    return () => abort.abort();
  }, [url]);

  const text = load.kind === 'ok' ? load.text : null;
  const parts = text === null ? null : splitAtMark(text, word.mark);

  // 依赖用下标数字而不是 mark 对象：视图模型每次渲染都重算，不能因对象换了就把律师滚开的文字拉回去
  const markStart = word.mark?.start;
  const markEnd = word.mark?.end;
  useLayoutEffect(() => {
    const box = boxRef.current;
    if (!box || text === null) return;
    const mark = markRef.current;
    if (!mark) {
      box.scrollTop = 0;
      return;
    }
    revealMark(box, mark);
  }, [text, markStart, markEnd, target]);

  if (load.kind === 'loading') return <MaterialLoading />;
  if (load.kind === 'error') return <MaterialLoadError message={load.message} />;
  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <p className="text-xs text-muted-foreground">{word.note}</p>
      <div ref={boxRef} className="min-h-50 flex-1 basis-0 overflow-auto rounded-lg border border-border bg-card p-3">
        <p
          aria-label="Word 材料的文字"
          className="whitespace-pre-wrap break-words text-sm leading-relaxed text-foreground"
        >
          {parts ? (
            <>
              {parts.before}
              <mark
                ref={markRef}
                data-testid="material-highlight"
                className="rounded-sm bg-amber-300/40 text-inherit ring-2 ring-amber-500"
              >
                {parts.marked}
              </mark>
              {parts.after}
            </>
          ) : (
            load.text
          )}
        </p>
      </div>
    </div>
  );
}

/** 标出的文字看不见时滚到可见处，不滚动整页；怎样算看得见、滚多少见 lib/material-reveal */
function revealMark(box: HTMLElement, mark: HTMLElement) {
  const panel = box.closest('[data-material-scroller]') ?? box;
  const move = revealScroll({
    box: box.getBoundingClientRect(),
    panel: panel.getBoundingClientRect(),
    mark: mark.getBoundingClientRect(),
    boxRoom: box.scrollHeight - box.clientHeight - box.scrollTop,
  });
  box.scrollTop += move.box;
  panel.scrollTop += move.panel;
}
