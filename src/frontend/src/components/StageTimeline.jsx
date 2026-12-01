import { AlertCircle, CheckCircle2, Circle, CircleDashed, Clock, Loader2, MinusCircle, PauseCircle, TriangleAlert, XCircle } from 'lucide-react';
import { formatDuration, formatNumber, formatPercent, humanize, isRunning, STAGE_GROUPS, stageLabel } from '../lib/format';
import { StageStatusBadge } from './status';
import { cx } from '../lib/cx';

const ICONS = {
  done: { icon: CheckCircle2, cls: 'text-emerald-500' },
  degraded: { icon: TriangleAlert, cls: 'text-amber-500' },
  failed: { icon: XCircle, cls: 'text-rose-500' },
  skipped: { icon: MinusCircle, cls: 'text-slate-400' },
  running: { icon: Loader2, cls: 'animate-spin text-sky-500' },
  awaiting_client: { icon: PauseCircle, cls: 'text-violet-500' },
  pending: { icon: Circle, cls: 'text-slate-300 dark:text-slate-600' },
  not_run: { icon: CircleDashed, cls: 'text-slate-300 dark:text-slate-600' },
};

const HIDDEN_KEYS = new Set(['hint', 'model', 'directions_id', 'collection', 'report_id', 'passed']);
const RATIO_KEY = /(ratio|rate|share|coverage|traceability)$/;

function summaryChips(summary) {
  return Object.entries(summary || {})
    .filter(([k, v]) => !HIDDEN_KEYS.has(k) && v !== null && v !== '' && typeof v !== 'object')
    .map(([k, v]) => {
      let value = v;
      if (typeof v === 'number') value = RATIO_KEY.test(k) && v <= 1 ? formatPercent(v) : formatNumber(v, 2);
      else if (k === 'embedding_model') value = String(v);
      return { k, label: humanize(k), value };
    });
}

function StageRow({ stage, issues }) {
  const status = stage.status;
  const { icon: Icon, cls } = ICONS[status] || ICONS.pending;
  const chips = summaryChips(stage.summary);
  const model = stage.summary?.model;
  const hint = stage.summary?.hint;
  const errorCount = issues.filter((i) => i.level === 'error').length;
  return (
    <li className="relative flex gap-3 py-2.5">
      <Icon className={cx('mt-0.5 h-5 w-5 shrink-0', cls)} aria-hidden="true" />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="text-sm font-medium text-fg">{stageLabel(stage.name)}</span>
          <StageStatusBadge status={status === 'not_run' ? 'skipped' : status} label={status === 'not_run' ? 'Not run' : undefined} />
          {stage.quality_score != null && (
            <span className="text-xs tabular-nums text-subtle" title="Quality score for this stage">
              score {Math.round(stage.quality_score)}
            </span>
          )}
          {stage.attempts > 1 && (
            <span className="text-xs text-amber-700 dark:text-amber-300" title="Times the stage ran (retries after quality checks or errors)">
              {stage.attempts} attempts
            </span>
          )}
          {issues.length > 0 && (
            <span className={cx('text-xs', errorCount ? 'text-rose-600 dark:text-rose-400' : 'text-amber-700 dark:text-amber-300')}>
              {issues.length} issue{issues.length > 1 ? 's' : ''}
            </span>
          )}
          {stage.duration_ms != null && (
            <span className="ml-auto inline-flex items-center gap-1 text-xs tabular-nums text-subtle">
              <Clock className="h-3 w-3" aria-hidden="true" />
              {formatDuration(stage.duration_ms)}
            </span>
          )}
        </div>
        {(chips.length > 0 || model) && (
          <dl className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-subtle">
            {chips.map((c) => (
              <div key={c.k} className="flex gap-1">
                <dt>{c.label}</dt>
                <dd className="font-medium tabular-nums text-muted">{c.value}</dd>
              </div>
            ))}
            {model && (
              <div className="flex gap-1">
                <dt>Written by</dt>
                <dd className="font-mono text-muted">{model}</dd>
              </div>
            )}
          </dl>
        )}
        {hint && <p className="mt-1 text-xs text-amber-800 dark:text-amber-300">{hint}</p>}
        {stage.error && (
          <p className="mt-1 flex items-start gap-1 text-xs text-rose-700 dark:text-rose-300">
            <AlertCircle className="mt-0.5 h-3 w-3 shrink-0" aria-hidden="true" />
            <span className="break-words">{stage.error}</span>
          </p>
        )}
      </div>
    </li>
  );
}

/** Pipeline stages grouped by phase. Stages without a row yet show as pending (or "not run" once the run is final). */
export default function StageTimeline({ stages = [], issuesByStage = {}, runStatus }) {
  const byName = new Map(stages.map((s) => [s.name, s]));
  const known = new Set(STAGE_GROUPS.flatMap((g) => g.stages));
  const extra = stages.filter((s) => !known.has(s.name));
  const missingStatus = isRunning(runStatus) || runStatus === 'awaiting_synthesis' ? 'pending' : 'not_run';
  const groups = [...STAGE_GROUPS, ...(extra.length ? [{ key: 'other', label: 'Other', stages: extra.map((s) => s.name) }] : [])];

  if (!stages.length) {
    return (
      <p className="px-4 py-6 text-sm text-subtle sm:px-5">
        {isRunning(runStatus)
          ? 'Waiting for the first stage to start…'
          : 'This run has no per-stage records (it was orchestrated externally, e.g. by n8n).'}
      </p>
    );
  }

  return (
    <div className="divide-y divide-border">
      {groups.map((group) => {
        const rows = group.stages.map((name) => byName.get(name) || { name, status: missingStatus });
        const done = rows.filter((r) => ['done', 'degraded', 'skipped'].includes(r.status)).length;
        return (
          <div key={group.key} className="px-4 py-3 sm:px-5">
            <h3 className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-subtle">
              {group.label}
              <span className="font-normal normal-case tabular-nums">
                {done}/{rows.length}
              </span>
            </h3>
            <ol className="mt-1">
              {rows.map((stage) => (
                <StageRow key={stage.name} stage={stage} issues={issuesByStage[stage.name] || []} />
              ))}
            </ol>
          </div>
        );
      })}
    </div>
  );
}
