import { Fragment } from 'react';
import { fixText } from '../lib/format';
import { useFindings } from '../lib/findings';
import { FindingRef, SourceRef } from './refs';

// Inline tokens: **bold**, `code`, [label](url), bare URLs, finding ids (S3-L1) and source refs (S3).
const INLINE =
  /(\*\*[^*\n]+\*\*)|(`[^`\n]+`)|(\[[^\]\n]+\]\(https?:\/\/[^\s)]+\))|(https?:\/\/[^\s)<>"']+[^\s)<>"'.,;:])|\b(S\d{1,3}-[A-Z]\d{1,3})\b|\b(S\d{1,3})\b(?!-)/g;

function Inline({ text }) {
  const { sources } = useFindings();
  const out = [];
  let last = 0;
  let m;
  const re = new RegExp(INLINE.source, 'g'); // fresh state: <Inline> recurses for bold text
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const k = `${m.index}`;
    if (m[1]) out.push(<strong key={k} className="font-semibold text-fg"><Inline text={m[1].slice(2, -2)} /></strong>);
    else if (m[2]) out.push(<code key={k} className="rounded bg-surface-2 px-1 py-0.5 font-mono text-[0.85em]">{m[2].slice(1, -1)}</code>);
    else if (m[3]) {
      const [, label, href] = m[3].match(/^\[([^\]]+)\]\((.+)\)$/);
      out.push(<a key={k} href={href} target="_blank" rel="noreferrer" className="text-primary underline underline-offset-2">{label}</a>);
    } else if (m[4]) out.push(<a key={k} href={m[4]} target="_blank" rel="noreferrer" className="break-all text-primary underline underline-offset-2">{m[4]}</a>);
    else if (m[5]) out.push(<FindingRef key={k} id={m[5]} />);
    else if (m[6]) out.push(sources.has(m[6]) ? <SourceRef key={k} refId={m[6]} /> : m[6]);
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out.map((part, i) => (typeof part === 'string' ? <Fragment key={`t${i}`}>{part}</Fragment> : part));
}

const BULLET = /^\s*[-*•]\s+(.*)$/;
const NUMBERED = /^\s*\d{1,2}[.)]\s+(.*)$/;
const HEADING = /^\s*(#{1,4})\s+(.*)$/;

/** Split "Intro. 1) First. 2) Second." into ["Intro.", "First.", "Second."] when the numbers run 1, 2, 3… */
function splitInlineList(paragraph) {
  const re = /(?:^|\s)(\d{1,2})\)\s/g;
  const hits = [];
  let m;
  while ((m = re.exec(paragraph))) hits.push({ n: Number(m[1]), at: m.index + (m[0].startsWith(' ') ? 1 : 0), end: m.index + m[0].length });
  if (hits.length < 2 || hits.some((h, i) => h.n !== i + 1)) return null;
  const intro = paragraph.slice(0, hits[0].at).trim();
  const items = hits.map((h, i) => paragraph.slice(h.end, i + 1 < hits.length ? hits[i + 1].at : undefined).trim());
  return { intro, items };
}

function parseBlocks(text) {
  const blocks = [];
  let para = [];
  let list = null;
  const flushPara = () => {
    if (para.length) blocks.push({ type: 'p', text: para.join(' ') });
    para = [];
  };
  const flushList = () => {
    if (list) blocks.push(list);
    list = null;
  };
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trimEnd();
    if (!line.trim()) {
      flushPara();
      flushList();
      continue;
    }
    const h = line.match(HEADING);
    const b = line.match(BULLET);
    const n = line.match(NUMBERED);
    if (h) {
      flushPara();
      flushList();
      blocks.push({ type: 'h', text: h[2] });
    } else if (b || n) {
      flushPara();
      const type = b ? 'ul' : 'ol';
      if (!list || list.type !== type) {
        flushList();
        list = { type, items: [] };
      }
      list.items.push((b || n)[1]);
    } else if (list && /^\s{2,}/.test(raw)) {
      list.items[list.items.length - 1] += ` ${line.trim()}`; // continuation of a list item
    } else {
      flushList();
      para.push(line.trim());
    }
  }
  flushPara();
  flushList();
  return blocks;
}

/** Renders dossier text: paragraphs, Markdown lists and headings, with finding ids linked. */
export default function RichText({ text, className = '' }) {
  if (text == null || text === '') return null;
  const value = fixText(typeof text === 'string' ? text : JSON.stringify(text, null, 2));
  const blocks = parseBlocks(value);
  return (
    <div className={`space-y-3 text-sm leading-relaxed text-muted ${className}`}>
      {blocks.map((block, i) => {
        if (block.type === 'h') return <h4 key={i} className="pt-1 font-semibold text-fg"><Inline text={block.text} /></h4>;
        if (block.type === 'ul' || block.type === 'ol') {
          const Tag = block.type;
          return (
            <Tag key={i} className={`space-y-1.5 pl-5 ${block.type === 'ul' ? 'list-disc' : 'list-decimal'}`}>
              {block.items.map((item, j) => <li key={j}><Inline text={item} /></li>)}
            </Tag>
          );
        }
        const split = splitInlineList(block.text);
        if (split) {
          return (
            <div key={i} className="space-y-2">
              {split.intro && <p><Inline text={split.intro} /></p>}
              <ol className="list-decimal space-y-1.5 pl-5">
                {split.items.map((item, j) => <li key={j}><Inline text={item} /></li>)}
              </ol>
            </div>
          );
        }
        return <p key={i}><Inline text={block.text} /></p>;
      })}
    </div>
  );
}
