import { useEffect, useMemo, useState } from 'react';
import { BookOpenCheck, ExternalLink, FileText, Quote, ShieldAlert } from 'lucide-react';
import { fixText, formatNumber, humanize } from '../lib/format';
import { useFindings } from '../lib/findings';
import { FINDING_KINDS, TONE_BADGE } from '../lib/tones';
import { cx } from '../lib/cx';
import { Badge, Card, EmptyState } from './ui';
import { DirectionRef } from './refs';

const INTERNAL_SECTIONS = new Set(['preamble', 'cue_passages']);
const KIND_ORDER = ['works', 'limitation', 'open_question'];

function readStatus(source) {
  if (source.status === 'full_text') return { label: 'Full text read', tone: 'success' };
  if (source.status === 'abstract_only') return { label: 'Abstract only', tone: 'warning' };
  if (source.status === 'off_topic') return { label: 'Off-topic (replaced)', tone: 'neutral' };
  return { label: humanize(source.status) || 'Not read', tone: 'danger' };
}

function FindingItem({ finding }) {
  const { usedBy } = useFindings();
  const dirs = usedBy.get(finding.id) || [];
  const kind = FINDING_KINDS[finding.kind];
  return (
    <li
      id={`finding-${finding.id}`}
      tabIndex={-1}
      className={cx(
        'scroll-mt-24 rounded-lg border p-3 outline-none',
        finding.verified ? 'border-border bg-surface' : 'border-dashed border-amber-400 bg-amber-50/50 dark:border-amber-500/50 dark:bg-amber-500/5',
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className={cx('rounded px-1.5 py-0.5 font-mono text-xs font-medium ring-1 ring-inset', TONE_BADGE[kind?.tone || 'neutral'])}>
          {finding.id}
        </span>
        {!finding.verified && (
          <Badge tone="warning" title="The quote could not be found in the paper's text">
            Unverified quote
          </Badge>
        )}
        {dirs.length > 0 && (
          <span className="ml-auto flex items-center gap-1 text-xs text-subtle">
            Used in {dirs.map((d, i) => (
              <span key={d}>
                {i > 0 && ', '}
                <DirectionRef id={d} />
              </span>
            ))}
          </span>
        )}
      </div>
      <p className="mt-2 text-sm leading-relaxed text-fg">{fixText(finding.claim)}</p>
      {finding.quote && (
        <blockquote className="mt-2 border-l-2 border-primary/40 pl-3 text-sm italic leading-relaxed text-muted">
          <Quote className="mr-1 inline h-3 w-3 -translate-y-0.5 text-subtle" aria-hidden="true" />
          {fixText(finding.quote)}
          {finding.section && (
            <footer className="mt-1 text-xs not-italic text-subtle">From {humanize(finding.section).toLowerCase()}</footer>
          )}
        </blockquote>
      )}
    </li>
  );
}

function SourceCard({ source, kindFilter, showUnverified }) {
  const status = readStatus(source);
  const all = source.findings || [];
  const visible = all.filter((f) => (showUnverified || f.verified) && (kindFilter === 'all' || f.kind === kindFilter));
  const hiddenUnverified = showUnverified ? 0 : all.filter((f) => !f.verified).length;
  const sections = (source.sections_found || []).filter((s) => !INTERNAL_SECTIONS.has(s));
  const link = source.url || source.pdf_url;
  return (
    <Card as="article" id={`source-${source.ref}`} tabIndex={-1} className="scroll-mt-24 outline-none" aria-labelledby={`source-title-${source.ref}`}>
      <div className="space-y-2 border-b border-border px-4 py-3 sm:px-5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-md bg-primary-soft px-1.5 py-0.5 font-mono text-xs font-semibold text-primary">{source.ref}</span>
          <Badge tone={status.tone}>{status.label}</Badge>
          {source.year && <span className="text-xs text-subtle">{source.year}</span>}
          {source.source_type && <span className="text-xs text-subtle">· {humanize(source.source_type)}</span>}
          {source.text_chars != null && (
            <span className="text-xs text-subtle">· {formatNumber(source.text_chars)} characters</span>
          )}
        </div>
        <h3 id={`source-title-${source.ref}`} className="text-base font-semibold leading-snug text-fg">
          {link ? (
            <a href={link} target="_blank" rel="noreferrer" className="hover:text-primary hover:underline">
              {fixText(source.title)}
              <ExternalLink className="ml-1 inline h-3.5 w-3.5 -translate-y-0.5 text-subtle" aria-hidden="true" />
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
          ) : (
            fixText(source.title)
          )}
        </h3>
        {source.status !== 'full_text' && source.error && (
          <p className="text-xs text-amber-800 dark:text-amber-300">
            {source.status === 'off_topic'
              ? <>Set aside: {source.error.replace(/^marked off-topic by the reader:\s*/i, '')}</>
              : <>Why not the full text: {source.error}</>}
          </p>
        )}
        {sections.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-xs text-subtle">
            <span>Sections found:</span>
            {sections.map((s) => (
              <span key={s} className="rounded bg-surface-2 px-1.5 py-0.5 text-muted">{humanize(s)}</span>
            ))}
          </div>
        )}
        {source.pdf_url && source.pdf_url !== link && (
          <a href={source.pdf_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-xs text-primary hover:underline">
            <FileText className="h-3 w-3" aria-hidden="true" /> PDF
          </a>
        )}
      </div>
      <div className="space-y-4 px-4 py-4 sm:px-5">
        {visible.length === 0 ? (
          <p className="text-sm text-subtle">
            {all.length === 0 ? 'No findings were extracted from this source.' : 'No findings match the current filter.'}
          </p>
        ) : (
          [...KIND_ORDER.map((kind) => [kind, visible.filter((f) => f.kind === kind)]), ['other', visible.filter((f) => !FINDING_KINDS[f.kind])]]
            .filter(([, list]) => list.length)
            .map(([kind, list]) => (
              <section key={kind} aria-label={FINDING_KINDS[kind]?.label || 'Other findings'}>
                <h4 className="text-xs font-semibold uppercase tracking-wide text-subtle">
                  {FINDING_KINDS[kind]?.label || 'Other'} <span className="font-normal">({list.length})</span>
                </h4>
                <ul className="mt-2 space-y-2">
                  {list.map((f) => (
                    <FindingItem key={f.id} finding={f} />
                  ))}
                </ul>
              </section>
            ))
        )}
        {hiddenUnverified > 0 && (
          <p className="text-xs text-subtle">
            {hiddenUnverified} unverified finding{hiddenUnverified > 1 ? 's' : ''} hidden (quote not found in the text).
          </p>
        )}
      </div>
    </Card>
  );
}

function flash(el) {
  el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  el.focus({ preventScroll: true });
  el.classList.remove('flash');
  void el.offsetWidth; // restart the animation
  el.classList.add('flash');
}

export default function SourcesRead({ readings, focus }) {
  const sources = useMemo(() => readings?.readings || [], [readings]);
  const { findings } = useFindings();
  const [kindFilter, setKindFilter] = useState('all');
  const [showUnverifiedPref, setShowUnverified] = useState(false);
  // A link to an unverified finding reveals unverified findings and clears the kind filter.
  const focusFinding = focus ? findings.get(focus)?.finding : null;
  const showUnverified = showUnverifiedPref || (focusFinding && !focusFinding.verified);
  const effectiveKind = focusFinding && kindFilter !== 'all' && focusFinding.kind !== kindFilter ? 'all' : kindFilter;

  useEffect(() => {
    if (!focus) return;
    const el = document.getElementById(`finding-${focus}`) || document.getElementById(`source-${focus}`);
    if (el) flash(el);
  }, [focus, sources]);

  const stats = useMemo(() => {
    const all = sources.flatMap((s) => s.findings || []);
    return {
      full: sources.filter((s) => s.status === 'full_text').length,
      abstract: sources.filter((s) => s.status === 'abstract_only').length,
      verified: all.filter((f) => f.verified).length,
      unverified: all.filter((f) => !f.verified).length,
      byKind: Object.fromEntries(Object.keys(FINDING_KINDS).map((k) => [k, all.filter((f) => f.kind === k && (showUnverified || f.verified)).length])),
    };
  }, [sources, showUnverified]);

  if (!sources.length) {
    return (
      <Card>
        <EmptyState icon={BookOpenCheck} title="No sources read yet">
          AROS reads its key sources in full after collecting evidence. Runs made before deep reading existed have none.
        </EmptyState>
      </Card>
    );
  }

  const filters = [['all', 'All'], ...Object.entries(FINDING_KINDS).map(([k, v]) => [k, v.label])];

  return (
    <div className="space-y-4">
      <Card as="div" className="space-y-3 px-4 py-3 sm:px-5">
        <p className="text-sm text-muted">
          <span className="font-semibold text-fg">{sources.length} sources</span>: {stats.full} read in full
          {stats.abstract > 0 && <>, {stats.abstract} abstract only</>}. {stats.verified} findings with a quote verified
          against the text{stats.unverified > 0 && <>, {stats.unverified} unverified</>}.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <div role="group" aria-label="Filter findings by kind" className="flex flex-wrap gap-1.5">
            {filters.map(([k, label]) => (
              <button
                key={k}
                type="button"
                aria-pressed={effectiveKind === k}
                onClick={() => setKindFilter(k)}
                className={cx(
                  'rounded-full border px-2.5 py-1 text-xs font-medium transition-colors',
                  effectiveKind === k ? 'border-transparent bg-accent text-white' : 'border-border text-muted hover:bg-surface-2',
                )}
              >
                {label}
                {k !== 'all' && <span className="ml-1 tabular-nums opacity-80">{stats.byKind[k]}</span>}
              </button>
            ))}
          </div>
          {stats.unverified > 0 && (
            <label className="ml-auto inline-flex cursor-pointer items-center gap-2 text-xs text-muted">
              <input
                type="checkbox"
                className="h-4 w-4 accent-[var(--accent)]"
                checked={!!showUnverified}
                onChange={(e) => setShowUnverified(e.target.checked)}
              />
              <ShieldAlert className="h-3.5 w-3.5 text-amber-500" aria-hidden="true" />
              Show unverified ({stats.unverified})
            </label>
          )}
        </div>
      </Card>
      {sources.map((s) => (
        <SourceCard key={s.ref} source={s} kindFilter={effectiveKind} showUnverified={!!showUnverified} />
      ))}
    </div>
  );
}
