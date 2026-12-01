import { ShieldCheck } from 'lucide-react';
import { formatNumber, formatPercent, humanize, isRunning, stageLabel } from '../lib/format';
import { Badge, Card, CardHeader } from './ui';
import { GradeBadge } from './status';

const LEVEL_TONE = { error: 'danger', warn: 'warning', warning: 'warning', info: 'info' };

function EvidenceGate({ evidence }) {
  if (!evidence) return null;
  const counts = Object.entries(evidence.counts || {});
  return (
    <div>
      <h3 className="text-xs font-semibold uppercase tracking-wide text-subtle">Evidence gate</h3>
      <dl className="mt-2 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
        <div>
          <dt className="text-xs text-subtle">Items collected</dt>
          <dd className="font-semibold tabular-nums text-fg">{formatNumber(evidence.total) ?? '—'}</dd>
        </div>
        <div>
          <dt className="text-xs text-subtle">Relevant</dt>
          <dd className="font-semibold tabular-nums text-fg">
            {formatPercent(evidence.relevance_ratio) ?? '—'}
            {evidence.relevance_sampled != null && (
              <span className="ml-1 text-xs font-normal text-subtle">of {evidence.relevance_sampled} sampled</span>
            )}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-subtle">Sources with data</dt>
          <dd className="font-semibold tabular-nums text-fg">
            {evidence.sources_with_data ?? '—'}
            {counts.length > 0 && <span className="text-xs font-normal text-subtle"> / {counts.length}</span>}
          </dd>
        </div>
        <div>
          <dt className="text-xs text-subtle">Relevant items</dt>
          <dd className="font-semibold tabular-nums text-fg">{formatNumber(evidence.relevant_items) ?? '—'}</dd>
        </div>
      </dl>
      {counts.length > 0 && (
        <ul className="mt-3 flex flex-wrap gap-1.5" aria-label="Items per source">
          {counts.map(([k, v]) => (
            <li key={k}>
              <Badge tone={v > 0 ? 'neutral' : 'warning'}>
                {humanize(k)} <span className="tabular-nums">{v}</span>
              </Badge>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Grade, score, evidence gate and every issue the quality checks raised. */
export default function QualityPanel({ data, runStatus }) {
  const q = data?.quality;
  const issues = Object.entries(q?.issues || {}).filter(([, list]) => list?.length);
  const flagged = [
    ['Failed', q?.failed_stages, 'danger'],
    ['Degraded', q?.degraded_stages, 'warning'],
    ['Skipped', q?.skipped_stages, 'neutral'],
  ].filter(([, list]) => list?.length);

  return (
    <Card aria-labelledby="quality-title">
      <CardHeader
        id="quality-title"
        title="Quality"
        icon={ShieldCheck}
        description="AROS grades every run: enough relevant evidence, sections that meet the standard, claims grounded in named sources."
        actions={q?.grade && <GradeBadge grade={q.grade} score={q.score} />}
      />
      <div className="space-y-5 px-4 py-4 sm:px-5">
        {!q ? (
          <p className="text-sm text-subtle">
            {isRunning(runStatus) || runStatus === 'awaiting_synthesis'
              ? 'The grade is computed when the run finishes.'
              : 'No quality report was recorded for this run.'}
          </p>
        ) : (
          <>
            <EvidenceGate evidence={q.evidence} />
            {flagged.length > 0 && (
              <div className="flex flex-wrap gap-x-4 gap-y-2 text-sm">
                {flagged.map(([label, list, tone]) => (
                  <div key={label} className="flex flex-wrap items-center gap-1.5">
                    <span className="text-xs text-subtle">{label}:</span>
                    {list.map((s) => (
                      <Badge key={s} tone={tone}>{stageLabel(s)}</Badge>
                    ))}
                  </div>
                ))}
              </div>
            )}
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-subtle">Issues</h3>
              {issues.length === 0 ? (
                <p className="mt-2 text-sm text-subtle">No issues found.</p>
              ) : (
                <ul className="mt-2 space-y-3">
                  {issues.map(([stage, list]) => (
                    <li key={stage}>
                      <p className="text-sm font-medium text-fg">{stageLabel(stage)}</p>
                      <ul className="mt-1 space-y-1">
                        {list.map((issue, i) => (
                          <li key={i} className="flex flex-wrap items-start gap-2 text-sm">
                            <Badge tone={LEVEL_TONE[issue.level] || 'neutral'}>{issue.level || 'note'}</Badge>
                            <span className="min-w-0 flex-1 text-muted">
                              {issue.field && <span className="font-mono text-xs text-subtle">{issue.field}: </span>}
                              {issue.message || issue.code}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </>
        )}
      </div>
    </Card>
  );
}
