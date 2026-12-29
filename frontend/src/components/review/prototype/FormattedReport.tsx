// 【原型，勿合并】方案 B：内容仍是模型写的那段说明，只改排版：小标题、列表、每条开头的几个字和金额加粗
import type { ReactNode } from 'react';

function bold(text: string): ReactNode[] {
  return text.split(/(\d[\d,]*(?:\.\d+)? ?(?:元|台|项|份))/).map((s, i) =>
    i % 2 ? <strong key={i} className="font-semibold">{s}</strong> : s,
  );
}

function Line({ text }: { text: string }) {
  const lead = /^([^：，。；]{2,18})([：，])(.+)$/.exec(text);
  if (!lead) return <>{bold(text)}</>;
  return <><strong className="font-semibold">{lead[1]}</strong>{lead[2]}{bold(lead[3])}</>;
}

export function FormattedReport({ report }: { report: string }) {
  const lines = report.replace(/\*\*/g, '').split('\n').map((l) => l.trim()).filter(Boolean);
  return (
    <div className="flex flex-col gap-2 text-sm">
      {lines.map((l, i) => {
        if (/^#+\s|^[一二三四五六七八九十]+、/.test(l) || (l.length < 16 && !/[。；：]/.test(l))) {
          return <h3 key={i} className="pt-2 text-base font-semibold">{l.replace(/^#+\s*/, '')}</h3>;
        }
        const item = l.replace(/^[-*•]\s*/, '');
        return item === l
          ? <p key={i}><Line text={l} /></p>
          : <p key={i} className="relative pl-4 before:absolute before:left-1 before:content-['·']"><Line text={item} /></p>;
      })}
    </div>
  );
}
