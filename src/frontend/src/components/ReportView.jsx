import { Fragment } from 'react';
import { Link } from 'react-router-dom';
import { ExternalLink, Printer } from 'lucide-react';
import { fixText, formatDateTime, humanize } from '../lib/format';
import { directionHref, sourceHref } from '../lib/findings';
import { Button, Card } from './ui';
import { GradeBadge } from './status';
import { QuestionsForYou } from './Directions';
import RichText from './RichText';
import { FindingRef } from './refs';

const SECTIONS = [
  ['executive_summary', 'Executive summary'],
  ['research_landscape', 'Research landscape'],
  ['research_gaps', 'Research gaps'],
  ['novelty_assessment', 'Novelty assessment'],
  ['patent_opportunities', 'Patent opportunities'],
  ['ieee_publication_plan', 'Publication plan'],
  ['patent_filing_plan', 'Patent filing plan'],
  ['commercialization_strategy', 'Commercialization strategy'],
  ['research_roadmap', 'Research roadmap'],
  ['next_actions', 'Next actions'],
];

/** The final dossier as readable text, with finding ids linked to the verified findings. */
export default function ReportView({ result }) {
  const sections = result.sections || {};
  const known = new Set(SECTIONS.map(([k]) => k));
  const ordered = [
    ...SECTIONS.filter(([k]) => sections[k]),
    ...Object.keys(sections).filter((k) => !known.has(k) && sections[k]).map((k) => [k, humanize(k)]),
  ];
  const directions = result.research_directions || [];
  const sourcesRead = result.sources_read || [];
  const toc = [
    ...ordered,
    ...(directions.length ? [['directions', 'Research directions']] : []),
    ...(sourcesRead.length ? [['sources', 'Sources read']] : []),
  ];

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[12rem_minmax(0,1fr)]">
      <nav aria-label="Report sections" className="min-w-0 print:hidden lg:sticky lg:top-6 lg:self-start">
        <ul className="flex gap-1.5 overflow-x-auto pb-1 lg:flex-col lg:gap-0.5 lg:overflow-visible">
          {toc.map(([k, label]) => (
            <li key={k} className="shrink-0">
              <a href={`#sec-${k}`} className="block whitespace-nowrap rounded-md px-2.5 py-1.5 text-xs text-muted hover:bg-surface-2 hover:text-fg lg:whitespace-normal lg:text-sm">
                {label}
              </a>
            </li>
          ))}
        </ul>
      </nav>

      <article className="min-w-0 space-y-6">
        <Card as="header" className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 text-xs text-subtle sm:px-5">
          {result.created_at && <span>Written {formatDateTime(result.created_at)}</span>}
          {result.metadata?.model_used && (
            <span>
              by <span className="font-mono text-muted">{result.metadata.model_used}</span>
            </span>
          )}
          {result.confidence_score != null && (
            <span title="Confidence the report stage assigned to its own conclusions (0 to 1)">
              Confidence <span className="font-semibold tabular-nums text-muted">{Number(result.confidence_score).toFixed(2)}</span>
            </span>
          )}
          {result.quality?.grade && <GradeBadge grade={result.quality.grade} score={result.quality.score} />}
          <Button size="sm" icon={Printer} className="ml-auto print:hidden" onClick={() => window.print()}>
            Print
          </Button>
        </Card>

        {ordered.length === 0 && <p className="text-sm text-subtle">The dossier has no written sections.</p>}

        {ordered.map(([k, label]) => (
          <section key={k} id={`sec-${k}`} className="scroll-mt-6" aria-labelledby={`h-${k}`}>
            <h2 id={`h-${k}`} className="mb-2 text-lg font-semibold text-fg">
              {label}
            </h2>
            <RichText text={sections[k]} className="text-[0.95rem]" />
          </section>
        ))}

        {directions.length > 0 && (
          <section id="sec-directions" className="scroll-mt-6 space-y-3" aria-labelledby="h-directions">
            <h2 id="h-directions" className="text-lg font-semibold text-fg">
              Research directions
            </h2>
            <ul className="space-y-1.5 text-sm">
              {directions.map((d) => (
                <li key={d.id} className="flex gap-2">
                  <Link to={directionHref(d.id)} className="shrink-0 font-mono text-xs font-semibold leading-5 text-primary">
                    {d.id}
                  </Link>
                  <span className="text-muted">
                    {fixText(d.title)}
                    {d.addresses?.length > 0 && (
                      <span className="text-subtle">
                        {' '}· addresses{' '}
                        {d.addresses.map((id, i) => (
                          <Fragment key={id}>
                            {i > 0 && ', '}
                            <FindingRef id={id} />
                          </Fragment>
                        ))}
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
            <QuestionsForYou questions={result.questions_for_user} compact />
          </section>
        )}

        {sourcesRead.length > 0 && (
          <section id="sec-sources" className="scroll-mt-6" aria-labelledby="h-sources">
            <h2 id="h-sources" className="mb-2 text-lg font-semibold text-fg">
              Sources read
            </h2>
            <ol className="space-y-1.5 text-sm">
              {sourcesRead.map((s) => (
                <li key={s.ref} className="flex gap-2">
                  <Link to={sourceHref(s.ref)} className="w-8 shrink-0 font-mono text-xs font-semibold leading-5 text-primary">
                    {s.ref}
                  </Link>
                  <span className="min-w-0 text-muted">
                    {fixText(s.title)}
                    {s.year && <span className="text-subtle"> ({s.year})</span>}
                    <span className="text-subtle">
                      {' '}· {s.status === 'full_text' ? 'full text' : humanize(s.status).toLowerCase()} · {s.findings?.length ?? 0} verified findings
                    </span>
                    {s.url && (
                      <a href={s.url} target="_blank" rel="noreferrer" className="ml-1 inline-flex items-center text-primary" aria-label={`Open ${s.ref} in a new tab`}>
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </a>
                    )}
                  </span>
                </li>
              ))}
            </ol>
          </section>
        )}
      </article>
    </div>
  );
}
