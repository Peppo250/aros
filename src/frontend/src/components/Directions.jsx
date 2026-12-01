import { useEffect } from 'react';
import { Beaker, Compass, MessageCircleQuestion, ShieldAlert, Target } from 'lucide-react';
import { fixText, formatPercent } from '../lib/format';
import { Card, CardHeader, EmptyState } from './ui';
import { FindingRef, SourceRef } from './refs';
import RichText from './RichText';

export function QuestionsForYou({ questions, compact = false }) {
  if (!questions?.length) return null;
  return (
    <Card aria-labelledby="questions-title" className="border-primary/30 bg-primary-soft">
      <CardHeader
        id="questions-title"
        icon={MessageCircleQuestion}
        title="Questions for you"
        description={compact ? undefined : 'Your answers decide which direction fits. AROS asks instead of guessing your goals, resources and constraints.'}
      />
      <ol className="list-decimal space-y-2 py-4 pl-9 pr-4 text-sm leading-relaxed text-fg sm:pr-5">
        {questions.map((q, i) => (
          <li key={i}>{fixText(q)}</li>
        ))}
      </ol>
    </Card>
  );
}

function RefList({ label, ids, Comp }) {
  if (!ids?.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-xs font-medium text-subtle">{label}</span>
      {ids.map((id) => (Comp === 'source' ? <SourceRef key={id} refId={id} /> : <FindingRef key={id} id={id} chip />))}
    </div>
  );
}

function DirectionCard({ d }) {
  return (
    <Card as="article" id={`direction-${d.id}`} tabIndex={-1} className="scroll-mt-24 outline-none" aria-labelledby={`direction-title-${d.id}`}>
      <div className="space-y-3 border-b border-border px-4 py-3 sm:px-5">
        <div className="flex items-start gap-2">
          <span className="mt-0.5 rounded-md bg-primary-soft px-1.5 py-0.5 font-mono text-xs font-semibold text-primary">{d.id}</span>
          <h3 id={`direction-title-${d.id}`} className="text-base font-semibold leading-snug text-fg">
            {fixText(d.title)}
          </h3>
        </div>
        <RefList label="Addresses" ids={d.addresses} />
        <RefList label="Builds on" ids={d.builds_on} />
        <RefList label="Sources" ids={d.papers} Comp="source" />
      </div>
      <div className="space-y-4 px-4 py-4 sm:px-5">
        {d.rationale && (
          <div>
            <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-subtle">
              <Target className="h-3.5 w-3.5" aria-hidden="true" /> Why
            </h4>
            <RichText text={d.rationale} className="mt-1" />
          </div>
        )}
        {d.first_experiment && (
          <div>
            <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-subtle">
              <Beaker className="h-3.5 w-3.5" aria-hidden="true" /> First experiment
            </h4>
            <RichText text={d.first_experiment} className="mt-1" />
          </div>
        )}
        {d.risks && (
          <div>
            <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-subtle">
              <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" /> Risks
            </h4>
            <RichText text={d.risks} className="mt-1" />
          </div>
        )}
      </div>
    </Card>
  );
}

export default function Directions({ readings, focus }) {
  const directions = readings?.directions || [];
  const quality = readings?.directions_quality;

  useEffect(() => {
    if (!focus) return;
    const el = document.getElementById(`direction-${focus}`);
    if (!el) return;
    el.scrollIntoView({ behavior: 'smooth', block: 'start' });
    el.focus({ preventScroll: true });
    el.classList.remove('flash');
    void el.offsetWidth;
    el.classList.add('flash');
  }, [focus, readings]);

  return (
    <div className="space-y-4">
      <QuestionsForYou questions={readings?.questions_for_user} />
      {directions.length === 0 ? (
        <Card>
          <EmptyState icon={Compass} title="No research directions yet">
            Directions are proposed after the key sources are read, each traced to verified limitations and open questions.
            Runs made before this stage existed have none.
          </EmptyState>
        </Card>
      ) : (
        <>
          <p className="text-sm text-muted">
            {directions.length} directions, each traced to findings verified in the sources.
            {quality?.traceability != null && <> Traceability {formatPercent(quality.traceability)}</>}
            {quality?.multi_source_share != null && <>, {formatPercent(quality.multi_source_share)} draw on more than one source</>}
            {quality?.traceability != null && '.'} Hover or focus a finding id to preview it; select it to open it in its source.
          </p>
          {quality?.problems?.length > 0 && (
            <ul className="list-disc pl-5 text-sm text-amber-800 dark:text-amber-300">
              {quality.problems.map((p, i) => (
                <li key={i}>{typeof p === 'string' ? p : p.message || JSON.stringify(p)}</li>
              ))}
            </ul>
          )}
          {directions.map((d) => (
            <DirectionCard key={d.id} d={d} />
          ))}
        </>
      )}
    </div>
  );
}
