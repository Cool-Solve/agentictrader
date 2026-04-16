import type { ReactNode } from 'react';

function renderInline(text: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const regex = /\*\*([^*]+)\*\*|`([^`]+)`/g;
  let last = 0;
  let match: RegExpExecArray | null;
  let key = 0;
  while ((match = regex.exec(text)) !== null) {
    if (match.index > last) nodes.push(text.slice(last, match.index));
    if (match[1] != null) {
      nodes.push(<strong key={key++} className="text-white">{match[1]}</strong>);
    } else if (match[2] != null) {
      nodes.push(
        <code key={key++} className="px-1 py-0.5 rounded bg-surface text-[11px] font-mono text-accent-light">
          {match[2]}
        </code>,
      );
    }
    last = match.index + match[0].length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

type Block =
  | { kind: 'p'; lines: string[] }
  | { kind: 'ul'; items: string[] }
  | { kind: 'ol'; items: string[] };

function groupBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  const lines = text.replace(/\r\n/g, '\n').split('\n');
  let cur: Block | null = null;
  const flush = () => {
    if (cur) blocks.push(cur);
    cur = null;
  };
  for (const rawLine of lines) {
    const line = rawLine.trimEnd();
    if (!line.trim()) {
      flush();
      continue;
    }
    const olMatch = /^\s*\d+\.\s+(.*)$/.exec(line);
    const ulMatch = /^\s*[-*]\s+(.*)$/.exec(line);
    if (olMatch) {
      if (!cur || cur.kind !== 'ol') {
        flush();
        cur = { kind: 'ol', items: [] };
      }
      cur.items.push(olMatch[1]);
    } else if (ulMatch) {
      if (!cur || cur.kind !== 'ul') {
        flush();
        cur = { kind: 'ul', items: [] };
      }
      cur.items.push(ulMatch[1]);
    } else {
      if (!cur || cur.kind !== 'p') {
        flush();
        cur = { kind: 'p', lines: [] };
      }
      cur.lines.push(line);
    }
  }
  flush();
  return blocks;
}

export default function MarkdownLite({
  text,
  className,
}: {
  text: string;
  className?: string;
}) {
  const blocks = groupBlocks(text);
  return (
    <div className={className ?? 'space-y-2 text-xs text-muted leading-relaxed'}>
      {blocks.map((block, i) => {
        if (block.kind === 'p') {
          return (
            <p key={i} className="whitespace-pre-wrap">
              {renderInline(block.lines.join('\n'))}
            </p>
          );
        }
        if (block.kind === 'ul') {
          return (
            <ul key={i} className="list-disc pl-5 space-y-1">
              {block.items.map((item, j) => (
                <li key={j}>{renderInline(item)}</li>
              ))}
            </ul>
          );
        }
        return (
          <ol key={i} className="list-decimal pl-5 space-y-1">
            {block.items.map((item, j) => (
              <li key={j}>{renderInline(item)}</li>
            ))}
          </ol>
        );
      })}
    </div>
  );
}
