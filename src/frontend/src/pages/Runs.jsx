import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { FileText, ListChecks, Plus, Search } from 'lucide-react';
import { api } from '../services/api';
import { useApi } from '../lib/useApi';
import { elapsedMs, errorMessage, formatDateTime, formatDuration, isRunning, timeAgo } from '../lib/format';
import { Card, EmptyState, ErrorState, Notice, PageHeader, Skeleton } from '../components/ui';
import { GradeBadge, RunStatusBadge } from '../components/status';

const FILTERS = [
  ['all', 'All'],
  ['running', 'In progress'],
  ['awaiting_synthesis', 'Awaiting assistant'],
  ['completed', 'Completed'],
  ['failed', 'Failed'],
];

function matches(run, filter) {
  if (filter === 'all') return true;
  if (filter === 'running') return isRunning(run.status);
  return run.status === filter;
}

export default function Runs() {
  const location = useLocation();
  const deleted = location.state?.deleted;
  const [input, setInput] = useState('');
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState('all');

  // Debounce the topic search; the server filters by substring.
  useEffect(() => {
    const t = setTimeout(() => setQuery(input.trim()), 300);
    return () => clearTimeout(t);
  }, [input]);

  const [poll, setPoll] = useState(0);
  const { data, error, loading, reload } = useApi(() => api.listRuns({ q: query, limit: 100 }), `runs|${query}`, { pollMs: poll });
  const anyLive = (data || []).some((r) => isRunning(r.status) || r.status === 'awaiting_synthesis');
  if ((anyLive ? 5000 : 0) !== poll) setPoll(anyLive ? 5000 : 0);

  const runs = useMemo(() => (data || []).filter((r) => matches(r, filter)), [data, filter]);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Runs"
        description="Every research run on this AROS backend, newest first."
        actions={
          <Link to="/research/new" className="inline-flex items-center gap-2 rounded-lg bg-accent px-3.5 py-2 text-sm font-medium text-white hover:bg-accent-hover">
            <Plus className="h-4 w-4" aria-hidden="true" /> New research
          </Link>
        }
      />

      {deleted && <Notice tone="success">Deleted &ldquo;{deleted}&rdquo;.</Notice>}

      <Card as="div" className="flex flex-col gap-3 p-3 sm:flex-row sm:items-center">
        <label className="flex flex-1 items-center gap-2 rounded-lg border border-border bg-bg px-3 py-2 focus-within:border-primary">
          <Search className="h-4 w-4 text-subtle" aria-hidden="true" />
          <span className="sr-only">Search runs by topic</span>
          <input
            type="search"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Search by topic"
            className="w-full bg-transparent text-sm text-fg placeholder:text-subtle focus:outline-none"
          />
        </label>
        <label className="flex items-center gap-2 text-sm text-muted">
          <span className="shrink-0">Status</span>
          <select
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            className="rounded-lg border border-border bg-surface px-2.5 py-2 text-sm text-fg focus:border-primary focus:outline-none"
          >
            {FILTERS.map(([k, label]) => (
              <option key={k} value={k}>{label}</option>
            ))}
          </select>
        </label>
      </Card>

      <Card as="div">
        {loading ? (
          <div className="space-y-3 p-4" aria-busy="true">
            {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-12 w-full" />)}
          </div>
        ) : error && !data ? (
          <ErrorState title="Could not load runs" message={errorMessage(error)} onRetry={reload} />
        ) : runs.length === 0 ? (
          <EmptyState
            icon={ListChecks}
            title={query || filter !== 'all' ? 'No runs match' : 'No runs yet'}
            action={!query && filter === 'all' && <Link to="/research/new" className="text-sm font-medium text-primary hover:underline">Start your first research</Link>}
          >
            {query || filter !== 'all' ? 'Try another search or status.' : 'Start a research run and it will appear here.'}
          </EmptyState>
        ) : (
          <>
            {/* Table on wide screens */}
            <table className="hidden w-full text-left text-sm md:table">
              <caption className="sr-only">Research runs</caption>
              <thead className="border-b border-border text-xs uppercase tracking-wide text-subtle">
                <tr>
                  <th scope="col" className="px-5 py-3 font-medium">Topic</th>
                  <th scope="col" className="px-3 py-3 font-medium">Status</th>
                  <th scope="col" className="px-3 py-3 font-medium">Quality</th>
                  <th scope="col" className="px-3 py-3 font-medium">Started</th>
                  <th scope="col" className="px-3 py-3 font-medium">Took</th>
                  <th scope="col" className="px-5 py-3 text-right font-medium"><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {runs.map((r) => (
                  <tr key={r.run_id} className="hover:bg-surface-2/60">
                    <td className="max-w-xs px-5 py-3">
                      <Link to={`/runs/${r.run_id}`} className="font-medium text-fg hover:text-primary hover:underline">
                        {r.topic || 'Untitled run'}
                      </Link>
                      <div className="truncate font-mono text-[11px] text-subtle">{r.run_id}</div>
                    </td>
                    <td className="px-3 py-3"><RunStatusBadge status={r.status} /></td>
                    <td className="px-3 py-3">{r.quality ? <GradeBadge grade={r.quality} /> : <span className="text-subtle">—</span>}</td>
                    <td className="whitespace-nowrap px-3 py-3 text-muted" title={formatDateTime(r.created_at) || undefined}>{timeAgo(r.created_at) || '—'}</td>
                    <td className="whitespace-nowrap px-3 py-3 tabular-nums text-muted">{formatDuration(elapsedMs(r.created_at, r.finished_at)) || '—'}</td>
                    <td className="px-5 py-3 text-right">
                      {r.status === 'completed' && (
                        <Link to={`/runs/${r.run_id}?tab=report`} className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline">
                          <FileText className="h-3.5 w-3.5" aria-hidden="true" /> Report
                        </Link>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            {/* Cards on phones */}
            <ul className="divide-y divide-border md:hidden">
              {runs.map((r) => (
                <li key={r.run_id}>
                  <Link to={`/runs/${r.run_id}`} className="block space-y-1.5 px-4 py-3 hover:bg-surface-2/60">
                    <p className="font-medium text-fg">{r.topic || 'Untitled run'}</p>
                    <div className="flex flex-wrap items-center gap-2 text-xs text-subtle">
                      <RunStatusBadge status={r.status} />
                      {r.quality && <GradeBadge grade={r.quality} />}
                      <span>{timeAgo(r.created_at)}</span>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
            {data?.length >= 100 && (
              <p className="border-t border-border px-5 py-2 text-xs text-subtle">Showing the newest 100 runs. Search by topic to find older ones.</p>
            )}
          </>
        )}
      </Card>
    </div>
  );
}
