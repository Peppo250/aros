import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, BookOpenCheck, Bot, CheckCircle2, Compass, FlaskConical, Loader2, Plus, Server, XCircle } from 'lucide-react';
import { api } from '../services/api';
import { useApi } from '../lib/useApi';
import { errorMessage, isRunning, timeAgo } from '../lib/format';
import { Card, CardHeader, EmptyState, ErrorState, PageHeader, Skeleton, Stat } from '../components/ui';
import { GradeBadge, RunStatusBadge } from '../components/status';

function RunRow({ run }) {
  return (
    <li>
      <Link to={`/runs/${run.run_id}`} className="flex items-center gap-3 px-4 py-3 hover:bg-surface-2/60 sm:px-5">
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-fg">{run.topic || 'Untitled run'}</p>
          <p className="text-xs text-subtle">{timeAgo(run.created_at)}</p>
        </div>
        <div className="flex shrink-0 flex-wrap justify-end gap-1.5">
          <RunStatusBadge status={run.status} />
          {run.quality && <GradeBadge grade={run.quality} />}
        </div>
      </Link>
    </li>
  );
}

function ModelsCard() {
  const { data, error, loading } = useApi(() => api.getHealth(false), 'health');
  const roles = [
    ['llm', 'Text model'],
    ['fast', 'Fast model'],
    ['embeddings', 'Embeddings'],
  ];
  return (
    <Card aria-labelledby="models-title">
      <CardHeader
        id="models-title"
        title="Backend"
        icon={Server}
        actions={<Link to="/system" className="text-xs font-medium text-primary hover:underline">Details</Link>}
      />
      <div className="px-4 py-3 text-sm sm:px-5">
        {loading ? (
          <Skeleton className="h-16 w-full" />
        ) : error ? (
          <p className="text-rose-700 dark:text-rose-300">{errorMessage(error)}</p>
        ) : (
          <dl className="space-y-2">
            {roles.map(([k, label]) => {
              const m = data?.models?.[k];
              const bad = m?.status?.startsWith('error');
              return (
                <div key={k} className="flex flex-wrap justify-between gap-x-3">
                  <dt className="text-subtle">{label}</dt>
                  <dd className={bad ? 'break-all font-mono text-xs leading-5 text-rose-700 dark:text-rose-300' : 'break-all font-mono text-xs leading-5 text-muted'} title={m?.status}>
                    {m?.spec || 'not set'}
                    {bad && ' (not usable)'}
                  </dd>
                </div>
              );
            })}
          </dl>
        )}
      </div>
    </Card>
  );
}

const STEPS = [
  { icon: FlaskConical, title: 'Collects', text: 'papers, citations, repositories, patents, datasets and trends, then checks there is enough relevant evidence.' },
  { icon: BookOpenCheck, title: 'Reads', text: 'its key sources in full and extracts what works, limitations and open questions, each with a quote verified against the paper.' },
  { icon: Compass, title: 'Proposes', text: 'research directions traced to those verified limitations, and asks you questions to choose between them.' },
];

export default function Dashboard() {
  const [poll, setPoll] = useState(0);
  const { data, error, loading, reload } = useApi(() => api.listRuns({ limit: 100 }), 'dashboard-runs', { pollMs: poll });
  const runs = data || [];
  const active = runs.filter((r) => isRunning(r.status));
  const awaiting = runs.filter((r) => r.status === 'awaiting_synthesis');
  if (((active.length || awaiting.length) ? 5000 : 0) !== poll) setPoll(active.length || awaiting.length ? 5000 : 0);
  const completed = runs.filter((r) => r.status === 'completed');
  const failed = runs.filter((r) => r.status === 'failed');
  const graded = runs.filter((r) => r.quality);
  const passing = graded.filter((r) => r.quality === 'pass').length;
  const scope = runs.length >= 100 ? 'of the newest 100 runs' : undefined;

  return (
    <div className="space-y-8">
      <PageHeader
        title="Dashboard"
        description="AROS turns a topic into a sourced research dossier, with directions you can trace back to what the papers actually say."
        actions={
          <Link to="/research/new" className="inline-flex items-center gap-2 rounded-lg bg-accent px-3.5 py-2 text-sm font-medium text-white hover:bg-accent-hover">
            <Plus className="h-4 w-4" aria-hidden="true" /> New research
          </Link>
        }
      />

      {loading ? (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-24" />)}
        </div>
      ) : error && !data ? (
        <Card><ErrorState title="Could not load runs" message={errorMessage(error)} onRetry={reload} /></Card>
      ) : (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="In progress" value={active.length} icon={Loader2} hint={awaiting.length ? `${awaiting.length} awaiting an assistant` : scope} />
          <Stat label="Completed" value={completed.length} icon={CheckCircle2} hint={scope} />
          <Stat label="Failed" value={failed.length} icon={XCircle} hint={scope} />
          <Stat
            label="Quality pass"
            value={graded.length ? `${passing}/${graded.length}` : '—'}
            icon={Bot}
            hint={graded.length ? 'graded runs that passed' : 'no graded runs yet'}
          />
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="space-y-6">
          {(active.length > 0 || awaiting.length > 0) && (
            <Card aria-labelledby="active-title">
              <CardHeader id="active-title" title="Working now" description="Updates every few seconds." />
              <ul className="divide-y divide-border">
                {[...active, ...awaiting].map((r) => <RunRow key={r.run_id} run={r} />)}
              </ul>
            </Card>
          )}
          <Card aria-labelledby="recent-title">
            <CardHeader
              id="recent-title"
              title="Recent runs"
              actions={
                <Link to="/runs" className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline">
                  All runs <ArrowRight className="h-3 w-3" aria-hidden="true" />
                </Link>
              }
            />
            {loading ? (
              <div className="space-y-2 p-4">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10" />)}</div>
            ) : runs.length === 0 ? (
              <EmptyState
                title="No runs yet"
                action={<Link to="/research/new" className="text-sm font-medium text-primary hover:underline">Start your first research</Link>}
              >
                A run takes a few minutes: AROS collects evidence, reads the key papers and writes the dossier.
              </EmptyState>
            ) : (
              <ul className="divide-y divide-border">
                {runs.slice(0, 8).map((r) => <RunRow key={r.run_id} run={r} />)}
              </ul>
            )}
          </Card>
        </div>

        <div className="space-y-6">
          <Card aria-labelledby="how-title">
            <CardHeader id="how-title" title="What a run does" />
            <ol className="space-y-3 px-4 py-4 sm:px-5">
              {STEPS.map(({ icon: Icon, title, text }) => (
                <li key={title} className="flex gap-3 text-sm">
                  <Icon className="mt-0.5 h-4 w-4 shrink-0 text-primary" aria-hidden="true" />
                  <p className="text-muted"><span className="font-semibold text-fg">{title}</span> {text}</p>
                </li>
              ))}
            </ol>
          </Card>
          <ModelsCard />
        </div>
      </div>
    </div>
  );
}
