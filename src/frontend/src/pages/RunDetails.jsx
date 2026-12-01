import { useMemo, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  ArrowLeft, BookOpenCheck, Bot, Check, Compass, Copy, Database, FileText, LayoutList, ListTree, RefreshCw, RotateCcw, Settings2, Trash2, XCircle,
} from 'lucide-react';
import { api } from '../services/api';
import { useApi } from '../lib/useApi';
import { buildFindingIndex, EMPTY_INDEX, FindingsContext } from '../lib/findings';
import { elapsedMs, errorMessage, formatDateTime, formatDuration, httpStatus, isRunning, stageLabel } from '../lib/format';
import { cx } from '../lib/cx';
import { Badge, Button, Card, CardHeader, ConfirmDialog, EmptyState, ErrorState, LoadingBlock, Notice, ProgressBar, Skeleton } from '../components/ui';
import { GradeBadge, RunStatusBadge } from '../components/status';
import StageTimeline from '../components/StageTimeline';
import QualityPanel from '../components/QualityPanel';
import SourcesRead from '../components/SourcesRead';
import Directions from '../components/Directions';
import ReportView from '../components/ReportView';
import EvidenceList from '../components/EvidenceList';

const TABS = [
  { key: 'overview', label: 'Overview', icon: LayoutList },
  { key: 'sources', label: 'Sources read', icon: BookOpenCheck },
  { key: 'directions', label: 'Directions', icon: Compass },
  { key: 'report', label: 'Report', icon: FileText },
  { key: 'evidence', label: 'Evidence', icon: Database },
];

function CopyId({ id }) {
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(id);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        } catch {
          // clipboard unavailable (insecure context): the id stays selectable
        }
      }}
      className="inline-flex max-w-full items-center gap-1 rounded font-mono text-xs text-subtle hover:text-fg"
      title="Copy run id"
    >
      <span className="truncate">{id}</span>
      {copied ? <Check className="h-3 w-3 text-emerald-500" aria-hidden="true" /> : <Copy className="h-3 w-3" aria-hidden="true" />}
      <span className="sr-only">{copied ? 'Copied' : 'Copy run id'}</span>
    </button>
  );
}

function AwaitingSynthesis({ runId, synthesis }) {
  const next = synthesis?.next_stage;
  return (
    <Notice tone="violet" icon={Bot} title="Waiting for an assistant to write the analysis">
      <p>
        This run was started in <strong>client mode</strong>: AROS has collected and graded the evidence, and an assistant connected
        through AROS&apos;s MCP server (Claude, ChatGPT or another MCP client) writes each analysis stage. The assistant calls{' '}
        <code className="font-mono text-xs">get_synthesis_task</code> with this run id, writes the stage, and sends it back with{' '}
        <code className="font-mono text-xs">submit_synthesis</code>. AROS checks every submission against the same quality standard
        as its own model and returns the problems to fix.
      </p>
      <p className="mt-2">
        {next ? (
          <>Next stage to write: <strong>{stageLabel(next)}</strong>. </>
        ) : null}
        Over plain HTTP the same flow is <code className="font-mono text-xs">GET /research-runs/{runId}/synthesis/next</code> then{' '}
        <code className="font-mono text-xs">POST /research-runs/{runId}/synthesis/&#123;stage&#125;</code>. Setup and tool list:{' '}
        <code className="font-mono text-xs">docs/mcp.md</code> in the AROS repository. This page updates as stages arrive.
      </p>
    </Notice>
  );
}

function RunSettings({ config }) {
  if (!config) return null;
  const rows = [
    ['Mode', config.mode === 'client' ? 'Client: an assistant writes via MCP' : config.mode === 'server' ? 'Server: AROS writes with its model' : config.mode],
    ['Text model', config.llm],
    ['Fast model', config.llm_fast],
    ['Fallback model', config.llm_fallback],
    ['Embeddings', config.embeddings],
    ['Reasoning effort', config.effort],
    ['Sources', Array.isArray(config.sources) ? config.sources.join(', ') : null],
    ['Items per source', config.source_limit],
  ].filter(([, v]) => v != null && v !== '');
  return (
    <Card aria-labelledby="settings-title">
      <CardHeader id="settings-title" title="Run settings" icon={Settings2} description="Configuration recorded when the run started." />
      <dl className="divide-y divide-border text-sm">
        {rows.map(([k, v]) => (
          <div key={k} className="flex flex-wrap justify-between gap-x-4 gap-y-0.5 px-4 py-2 sm:px-5">
            <dt className="text-subtle">{k}</dt>
            <dd className="break-all text-right font-mono text-xs leading-5 text-muted">{String(v)}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

export default function RunDetails() {
  const { runId } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const tab = TABS.some((t) => t.key === params.get('tab')) ? params.get('tab') : 'overview';
  const focus = params.get('focus');

  const [pollHint, setPollHint] = useState(0);
  const runQ = useApi(() => api.getRun(runId), runId, { pollMs: pollHint });
  const run = runQ.data;
  const status = run?.status;
  const live = !!run && (run.active || isRunning(status));
  const desiredPoll = !run ? 0 : live ? 3000 : status === 'awaiting_synthesis' ? 8000 : 0;
  if (desiredPoll !== pollHint) setPollHint(desiredPoll);

  const stageSig = (run?.stages || []).map((s) => `${s.name}:${s.status}`).join(',');
  const readSig = (run?.stages || []).filter((s) => ['fetch_sources', 'reading', 'directions'].includes(s.name)).map((s) => s.status).join(',');
  const qualityQ = useApi(() => api.getRunQuality(runId), run ? `${runId}|${status}|${stageSig}` : null);
  const readingsQ = useApi(() => api.getRunReadings(runId), run ? `${runId}|${status}|${readSig}` : null);
  const resultQ = useApi(() => api.getRunResult(runId), run && tab === 'report' ? `${runId}|${status}` : null);
  const evidenceQ = useApi(() => api.getRunEvidence(runId), run && tab === 'evidence' ? `${runId}|${stageSig}` : null);
  const synthesisQ = useApi(() => api.getSynthesisState(runId), status === 'awaiting_synthesis' ? `${runId}|${stageSig}` : null);

  const index = useMemo(() => (readingsQ.data ? buildFindingIndex(readingsQ.data) : EMPTY_INDEX), [readingsQ.data]);

  const [action, setAction] = useState(null); // 'resume' | 'delete'
  const [actionError, setActionError] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);

  const issuesByStage = useMemo(() => {
    const out = {};
    for (const s of qualityQ.data?.stages || []) if (s.issues?.length) out[s.name] = s.issues;
    return out;
  }, [qualityQ.data]);

  const resume = async () => {
    setAction('resume');
    setActionError('');
    try {
      await api.resumeRun(runId);
      runQ.reload();
    } catch (err) {
      setActionError(errorMessage(err, 'Could not resume the run.'));
    } finally {
      setAction(null);
    }
  };

  const remove = async () => {
    setAction('delete');
    setActionError('');
    try {
      await api.deleteRun(runId);
      navigate('/runs', { state: { deleted: run?.topic || runId } });
    } catch (err) {
      setActionError(errorMessage(err, 'Could not delete the run.'));
      setConfirmDelete(false);
      setAction(null);
    }
  };

  if (runQ.loading) {
    return (
      <div className="space-y-4" aria-busy="true">
        <Skeleton className="h-4 w-24" />
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }
  if (!run) {
    const notFound = httpStatus(runQ.error) === 404 || httpStatus(runQ.error) === 422;
    return (
      <Card>
        {notFound ? (
          <EmptyState icon={XCircle} title="Run not found" action={<Link to="/runs" className="text-sm font-medium text-primary hover:underline">Back to runs</Link>}>
            No run with id <span className="font-mono">{runId}</span>. It may have been deleted.
          </EmptyState>
        ) : (
          <ErrorState title="Could not load this run" message={errorMessage(runQ.error)} onRetry={runQ.reload} />
        )}
      </Card>
    );
  }

  const quality = qualityQ.data?.quality;
  const canResume = !live && status !== 'completed' && status !== 'awaiting_synthesis';
  const elapsed = elapsedMs(run.started_at, run.finished_at);
  const readings = readingsQ.data;
  const counts = {
    sources: readings?.readings?.length,
    directions: readings?.directions?.length,
    evidence: evidenceQ.data?.items?.length,
  };

  const setTab = (key) => {
    const next = new URLSearchParams();
    if (key !== 'overview') next.set('tab', key);
    setParams(next);
  };

  return (
    <FindingsContext.Provider value={index}>
      <div className="space-y-6">
        <div className="space-y-3">
          <Link to="/runs" className="inline-flex items-center gap-1 text-xs font-medium text-subtle hover:text-fg print:hidden">
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" /> All runs
          </Link>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="min-w-0 space-y-2">
              <h1 className="break-words text-2xl font-semibold tracking-tight text-fg sm:text-3xl">{run.topic || 'Untitled run'}</h1>
              <div className="flex flex-wrap items-center gap-2">
                <RunStatusBadge status={status} />
                {quality?.grade ? <GradeBadge grade={quality.grade} score={quality.score} /> : run.quality && <GradeBadge grade={run.quality} />}
                {qualityQ.data?.config?.mode && (
                  <Badge tone="neutral">{qualityQ.data.config.mode === 'client' ? 'Assistant-written' : 'Server-written'}</Badge>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-subtle">
                {run.started_at && <span>Started {formatDateTime(run.started_at)}</span>}
                {elapsed != null && <span>Took {formatDuration(elapsed)}</span>}
                <CopyId id={run.run_id} />
              </div>
            </div>
            <div className="flex flex-wrap gap-2 print:hidden">
              <Button size="sm" variant="ghost" icon={RefreshCw} onClick={runQ.reload} aria-label="Refresh">
                <span className="hidden sm:inline">Refresh</span>
              </Button>
              {canResume && (
                <Button size="sm" icon={RotateCcw} onClick={resume} loading={action === 'resume'}>
                  Resume
                </Button>
              )}
              <Button
                size="sm"
                icon={Trash2}
                onClick={() => setConfirmDelete(true)}
                disabled={live}
                title={live ? 'A run in progress cannot be deleted' : undefined}
                className="text-rose-700 dark:text-rose-300"
              >
                Delete
              </Button>
            </div>
          </div>
          {live && (
            <div className="space-y-1" aria-live="polite">
              <div className="flex justify-between text-xs text-subtle">
                <span>{status === 'queued' ? 'Queued: waiting for a free slot' : 'Working…'}</span>
                <span className="tabular-nums">{run.progress ?? 0}%</span>
              </div>
              <ProgressBar value={run.progress} label="Run progress" />
            </div>
          )}
          {actionError && (
            <Notice tone="danger" title="Action failed">
              {actionError}
            </Notice>
          )}
          {runQ.error && (
            <Notice tone="warning">Lost contact with the backend; showing the last known state. {errorMessage(runQ.error)}</Notice>
          )}
        </div>

        <div className="-mx-4 overflow-x-auto overflow-y-hidden border-b border-border px-4 sm:mx-0 sm:px-0 print:hidden">
          <div role="tablist" aria-label="Run sections" className="flex min-w-max gap-1">
            {TABS.map(({ key, label, icon: Icon }) => (
              <button
                key={key}
                type="button"
                role="tab"
                id={`tab-${key}`}
                aria-selected={tab === key}
                aria-controls="run-panel"
                onClick={() => setTab(key)}
                className={cx(
                  '-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm font-medium transition-colors',
                  tab === key ? 'border-primary text-primary' : 'border-transparent text-subtle hover:text-fg',
                )}
              >
                <Icon className="h-4 w-4" aria-hidden="true" />
                {label}
                {counts[key] != null && <span className="rounded-full bg-surface-2 px-1.5 text-xs tabular-nums text-muted">{counts[key]}</span>}
              </button>
            ))}
          </div>
        </div>

        <div id="run-panel" role="tabpanel" aria-labelledby={`tab-${tab}`}>
          {tab === 'overview' && (
            <div className="space-y-6">
              {status === 'awaiting_synthesis' && <AwaitingSynthesis runId={run.run_id} synthesis={synthesisQ.data} />}
              {status === 'failed' && (
                <Notice
                  tone="danger"
                  icon={XCircle}
                  title="The run failed"
                  action={canResume && <Button size="sm" icon={RotateCcw} onClick={resume} loading={action === 'resume'}>Resume from the failed stage</Button>}
                >
                  {run.error || 'No error message was recorded.'} Resuming reuses every stage that already finished.
                </Notice>
              )}
              <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
                <Card aria-labelledby="timeline-title">
                  <CardHeader
                    id="timeline-title"
                    title="Pipeline"
                    icon={ListTree}
                    description={live ? 'Updates every few seconds while the run is working.' : undefined}
                  />
                  <StageTimeline stages={run.stages} issuesByStage={issuesByStage} runStatus={status} />
                </Card>
                <div className="space-y-6">
                  {qualityQ.loading ? (
                    <Card><LoadingBlock label="Loading quality report…" /></Card>
                  ) : qualityQ.error && !qualityQ.data ? (
                    <Card><ErrorState title="Quality report unavailable" message={errorMessage(qualityQ.error)} onRetry={qualityQ.reload} /></Card>
                  ) : (
                    <QualityPanel data={qualityQ.data} runStatus={status} />
                  )}
                  <RunSettings config={qualityQ.data?.config} />
                </div>
              </div>
            </div>
          )}

          {(tab === 'sources' || tab === 'directions') &&
            (readingsQ.loading ? (
              <LoadingBlock label="Loading readings…" />
            ) : readingsQ.error && !readings ? (
              <Card><ErrorState title="Readings unavailable" message={errorMessage(readingsQ.error)} onRetry={readingsQ.reload} /></Card>
            ) : tab === 'sources' ? (
              <SourcesRead readings={readings} focus={focus} />
            ) : (
              <Directions readings={readings} focus={focus} />
            ))}

          {tab === 'report' &&
            (resultQ.loading ? (
              <LoadingBlock label="Loading the dossier…" />
            ) : resultQ.data ? (
              <ReportView result={resultQ.data} />
            ) : httpStatus(resultQ.error) === 404 ? (
              <Card>
                <EmptyState icon={FileText} title="No dossier yet">
                  {live
                    ? 'The report is written in the last stage. This tab fills in when it is done.'
                    : status === 'awaiting_synthesis'
                      ? 'The assistant has not submitted the final report stage yet.'
                      : 'This run has no final report.'}
                </EmptyState>
              </Card>
            ) : (
              <Card><ErrorState title="Could not load the dossier" message={errorMessage(resultQ.error)} onRetry={resultQ.reload} /></Card>
            ))}

          {tab === 'evidence' &&
            (evidenceQ.loading ? (
              <LoadingBlock label="Loading evidence…" />
            ) : evidenceQ.error && !evidenceQ.data ? (
              <Card><ErrorState title="Evidence unavailable" message={errorMessage(evidenceQ.error)} onRetry={evidenceQ.reload} /></Card>
            ) : (
              <EvidenceList evidence={evidenceQ.data} />
            ))}
        </div>
      </div>

      <ConfirmDialog
        open={confirmDelete}
        title="Delete this run?"
        confirmLabel="Delete run"
        busy={action === 'delete'}
        onConfirm={remove}
        onCancel={() => setConfirmDelete(false)}
      >
        <p>
          &ldquo;{run.topic}&rdquo; will be removed permanently. When no other run uses the same project, AROS also deletes its
          collected evidence, readings, reports, vectors and graph nodes.
        </p>
        <p>This cannot be undone.</p>
      </ConfirmDialog>
    </FindingsContext.Provider>
  );
}
