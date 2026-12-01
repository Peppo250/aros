import { useMemo, useState } from 'react';
import { Database, ExternalLink, Search } from 'lucide-react';
import { fixText, formatNumber, humanize, stageLabel } from '../lib/format';
import { cx } from '../lib/cx';
import { Badge, Button, Card, CardHeader, EmptyState } from './ui';
import RichText from './RichText';

const TYPE_LABELS = {
  paper: 'Papers',
  citation: 'Citations',
  repository: 'Repositories',
  patent: 'Patents',
  dataset: 'Datasets',
  trend: 'Trends',
};
const PAGE = 40;

export default function EvidenceList({ evidence }) {
  const items = useMemo(() => evidence?.items || [], [evidence]);
  const [type, setType] = useState('all');
  const [query, setQuery] = useState('');
  const [limit, setLimit] = useState(PAGE);

  const counts = useMemo(() => {
    const c = {};
    for (const it of items) c[it.type] = (c[it.type] || 0) + 1;
    return c;
  }, [items]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return items.filter(
      (it) =>
        (type === 'all' || it.type === type) &&
        (!q || `${it.title || ''} ${it.text || ''}`.toLowerCase().includes(q)),
    );
  }, [items, type, query]);

  const reports = Object.entries(evidence?.stage_reports || {});

  if (!items.length && !reports.length) {
    return (
      <Card>
        <EmptyState icon={Database} title="No evidence collected">
          Items appear here as the collection stages finish.
        </EmptyState>
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <Card as="div" className="space-y-3 px-4 py-3 sm:px-5">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter by type">
          {[['all', 'All', items.length], ...Object.keys(counts).map((t) => [t, TYPE_LABELS[t] || humanize(t), counts[t]])].map(([k, label, n]) => (
            <button
              key={k}
              type="button"
              aria-pressed={type === k}
              onClick={() => {
                setType(k);
                setLimit(PAGE);
              }}
              className={cx(
                'rounded-full border px-2.5 py-1 text-xs font-medium',
                type === k ? 'border-transparent bg-accent text-white' : 'border-border text-muted hover:bg-surface-2',
              )}
            >
              {label} <span className="tabular-nums opacity-80">{n}</span>
            </button>
          ))}
        </div>
        <label className="flex items-center gap-2 rounded-lg border border-border bg-bg px-3 py-2 focus-within:border-primary">
          <Search className="h-4 w-4 text-subtle" aria-hidden="true" />
          <span className="sr-only">Search evidence</span>
          <input
            type="search"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setLimit(PAGE);
            }}
            placeholder="Search titles and abstracts"
            className="w-full bg-transparent text-sm text-fg placeholder:text-subtle focus:outline-none"
          />
        </label>
      </Card>

      <Card as="div">
        {filtered.length === 0 ? (
          <p className="px-4 py-6 text-sm text-subtle sm:px-5">No items match.</p>
        ) : (
          <ul className="divide-y divide-border">
            {filtered.slice(0, limit).map((it, i) => (
              <li key={`${it.type}-${it.url || it.title}-${i}`} className="px-4 py-3 sm:px-5">
                <div className="flex flex-wrap items-center gap-2 text-xs text-subtle">
                  <Badge>{humanize(it.type)}</Badge>
                  {it.year && <span>{it.year}</span>}
                  {it.citation_count != null && <span>{formatNumber(it.citation_count)} citations</span>}
                  {it.stars != null && <span>{formatNumber(it.stars)} stars</span>}
                  {it.id && <span className="font-mono">{it.id}</span>}
                </div>
                <p className="mt-1 text-sm font-medium text-fg">
                  {it.url ? (
                    <a href={it.url} target="_blank" rel="noreferrer" className="hover:text-primary hover:underline">
                      {fixText(it.title) || it.url}
                      <ExternalLink className="ml-1 inline h-3 w-3 -translate-y-0.5 text-subtle" aria-hidden="true" />
                    </a>
                  ) : (
                    fixText(it.title)
                  )}
                </p>
                {it.text && <p className="mt-1 line-clamp-3 text-sm text-muted">{fixText(it.text)}</p>}
              </li>
            ))}
          </ul>
        )}
        {filtered.length > limit && (
          <div className="border-t border-border px-4 py-3 text-center sm:px-5">
            <Button size="sm" onClick={() => setLimit((l) => l + PAGE)}>
              Show more ({filtered.length - limit} left)
            </Button>
          </div>
        )}
      </Card>

      {reports.length > 0 && (
        <Card>
          <CardHeader title="Intermediate stage reports" description="What each analysis stage wrote before the final dossier." />
          <div className="divide-y divide-border">
            {reports.map(([stage, fields]) => (
              <details key={stage} className="group px-4 py-3 sm:px-5">
                <summary className="cursor-pointer text-sm font-medium text-fg">{stageLabel(stage)}</summary>
                <div className="mt-3 space-y-4">
                  {Object.entries(fields).map(([k, v]) => (
                    <div key={k}>
                      <h4 className="text-xs font-semibold uppercase tracking-wide text-subtle">{humanize(k)}</h4>
                      <RichText text={v} className="mt-1" />
                    </div>
                  ))}
                </div>
              </details>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
