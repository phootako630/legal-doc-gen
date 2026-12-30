// 补充材料页里案件已有的一份材料：可以改类型、去掉，去掉了还能恢复
import { FileText, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { pageList } from '@/lib/material-split';
import { typeUnrecognized } from '@/lib/materials';
import type { SavedChoice, SavedMaterial } from '@/lib/supplement';
import type { ParsedFile } from '@/lib/types';
import { cn } from '@/lib/utils';
import { Line, MaterialNotes, TypeSelect } from './MaterialRowParts';

interface SavedMaterialRowProps {
  saved: SavedMaterial;
  /** 「合同」不止一份，类型是合同的几行标黄 */
  checkContracts: boolean;
  onChoose: (choice: SavedChoice) => void;
}

/** 从合并文件拆出的写明是哪几页，其余写页数；Word 没有页数 */
function pagesText({ origin, page_count: count }: ParsedFile): string | null {
  if (origin) return `从《${origin.filename}》第 ${pageList(origin.pages)} 页拆出`;
  return count > 0 ? `${count} 页` : null;
}

export function SavedMaterialRow({ saved, checkContracts, onChoose }: SavedMaterialRowProps) {
  const { material: m, included, fromLastTry } = saved;
  const pages = pagesText(m);
  const attention =
    included && (typeUnrecognized(m) || (checkContracts && m.identified_type === '合同'));
  return (
    <li className={cn('flex gap-2 px-3 py-2', attention && 'bg-status-review-bg')}>
      <span className="flex h-lh shrink-0 items-center text-sm text-muted-foreground">
        <FileText className="h-4 w-4" />
      </span>
      <div className="min-w-0 flex-1">
        <Line
          name={m.filename}
          muted={!included}
          notes={
            <>
              {fromLastTry && <span>上次补充时加的</span>}
              {pages && <span>{pages}</span>}
              {included ? <MaterialNotes material={m} /> : <span>已去掉，不参与这次分析</span>}
            </>
          }
        >
          {included ? (
            <>
              <TypeSelect material={m} onChange={(type) => onChoose({ type })} />
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label={`去掉 ${m.filename}`}
                onClick={() => onChoose({ included: false })}
                className="text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
              >
                <X />
              </Button>
            </>
          ) : (
            <Button
              variant="outline"
              size="sm"
              aria-label={`恢复 ${m.filename}`}
              onClick={() => onChoose({ included: true })}
            >
              恢复
            </Button>
          )}
        </Line>
      </div>
    </li>
  );
}
