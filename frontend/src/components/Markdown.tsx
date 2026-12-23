/** Tiny markdown renderer for model output: headings, bullet/numbered lists, paragraphs,
 *  **bold** and *italic*. Builds React elements (never innerHTML), so model text can't inject markup. */
import type { ReactNode } from "react";

function inline(text: string, key: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|\*[^*\s][^*]*\*|_[^_\s][^_]*_)/g).map((part, i) => {
    if (/^\*\*[^*]+\*\*$/.test(part)) return <strong key={`${key}-${i}`} className="font-semibold text-fog-50">{part.slice(2, -2)}</strong>;
    if (/^(\*[^*]+\*|_[^_]+_)$/.test(part)) return <em key={`${key}-${i}`} className="text-fog-200">{part.slice(1, -1)}</em>;
    return part;
  });
}

export function Markdown({ text, accent = "gold" }: { text: string; accent?: "gold" | "danger" }) {
  const blocks: ReactNode[] = [];
  let list: { ordered: boolean; items: string[] } | null = null;
  let para: string[] = [];
  const flushPara = () => {
    if (para.length) blocks.push(<p key={`p${blocks.length}`}>{inline(para.join(" "), `p${blocks.length}`)}</p>);
    para = [];
  };
  const flushList = () => {
    if (!list) return;
    const k = `l${blocks.length}`;
    const items = list.items.map((it, i) => <li key={i}>{inline(it, `${k}-${i}`)}</li>);
    blocks.push(list.ordered ? <ol key={k} className="list-decimal space-y-1.5 pl-5">{items}</ol> : <ul key={k} className="space-y-1.5">{items}</ul>);
    list = null;
  };

  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    const heading = line.match(/^#{1,4}\s+(.*)$/);
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    const numbered = line.match(/^\d+[.)]\s+(.*)$/);
    if (!line) {
      flushPara();
      flushList();
    } else if (heading) {
      flushPara();
      flushList();
      blocks.push(
        <h3 key={`h${blocks.length}`} className={`display mt-7 text-[26px] leading-tight first:mt-0 ${accent === "gold" ? "text-gold-200" : "text-danger-400"}`}>
          {inline(heading[1].replace(/\*\*/g, ""), `h${blocks.length}`)}
        </h3>,
      );
    } else if (bullet || numbered) {
      flushPara();
      const ordered = !!numbered;
      if (list && list.ordered !== ordered) flushList();
      list ??= { ordered, items: [] };
      list.items.push((bullet ?? numbered)![1]);
    } else if (list) {
      list.items[list.items.length - 1] += " " + line; // wrapped list item
    } else {
      para.push(line);
    }
  }
  flushPara();
  flushList();
  return <div className="md space-y-3 text-[15px] leading-relaxed text-fog-300">{blocks}</div>;
}
