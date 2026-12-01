import { useId } from 'react';
import { Link } from 'react-router-dom';
import { directionHref, findingHref, sourceHref, useFindings } from '../lib/findings';
import { fixText } from '../lib/format';
import { FINDING_KINDS, TONE_BADGE } from '../lib/tones';
import { cx } from '../lib/cx';

/** A finding id (e.g. S3-L1) that links to the finding and previews it on hover/focus. */
export function FindingRef({ id, chip = false }) {
  const { findings } = useFindings();
  const tipId = useId();
  const entry = findings.get(id);
  if (!entry) {
    return (
      <span className="font-mono text-[0.85em] text-subtle" title="This finding id is not in the run's readings">
        {id}
      </span>
    );
  }
  const { finding, source } = entry;
  const kind = FINDING_KINDS[finding.kind];
  return (
    <span className="group relative inline-block align-baseline">
      <Link
        to={findingHref(id)}
        aria-describedby={tipId}
        className={cx(
          'rounded font-mono text-[0.85em] font-medium focus-visible:outline-2 focus-visible:outline-primary',
          chip
            ? cx('inline-flex items-center px-1.5 py-0.5 ring-1 ring-inset hover:underline', TONE_BADGE[kind?.tone || 'neutral'])
            : cx('text-primary underline underline-offset-2', finding.verified ? 'decoration-dotted' : 'decoration-wavy'),
        )}
      >
        {id}
      </Link>
      <span
        id={tipId}
        role="tooltip"
        className="pointer-events-none absolute left-0 top-full z-40 mt-1 hidden w-72 max-w-[80vw] rounded-lg border border-border bg-surface p-3 text-left text-xs font-normal leading-relaxed text-fg shadow-lg group-hover:block group-focus-within:block"
      >
        <span className="block font-semibold">
          {kind?.short || finding.kind} · {source.ref}
          {!finding.verified && <span className="ml-1 text-amber-600 dark:text-amber-400">(unverified)</span>}
        </span>
        <span className="mt-1 block">{fixText(finding.claim)}</span>
        <span className="mt-1 block truncate text-subtle">{fixText(source.title)}</span>
      </span>
    </span>
  );
}

/** A source reference (e.g. S3) that links to its card. */
export function SourceRef({ refId, children }) {
  const { sources } = useFindings();
  const source = sources.get(refId);
  if (!source) return <span>{children || refId}</span>;
  return (
    <Link
      to={sourceHref(refId)}
      title={fixText(source.title)}
      className="font-medium text-primary underline decoration-dotted underline-offset-2"
    >
      {children || refId}
    </Link>
  );
}

export function DirectionRef({ id }) {
  return (
    <Link to={directionHref(id)} className="font-mono text-xs font-medium text-primary underline decoration-dotted underline-offset-2">
      {id}
    </Link>
  );
}
