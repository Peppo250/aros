import { createContext, useContext } from 'react';

/** Index a /readings response: finding id -> { finding, source }, source ref -> source, finding id -> direction ids. */
export function buildFindingIndex(readings) {
  const findings = new Map();
  const sources = new Map();
  const usedBy = new Map();
  for (const source of readings?.readings || []) {
    sources.set(source.ref, source);
    for (const finding of source.findings || []) {
      if (finding?.id) findings.set(finding.id, { finding, source });
    }
  }
  for (const d of readings?.directions || []) {
    for (const id of [...(d.addresses || []), ...(d.builds_on || [])]) {
      if (!usedBy.has(id)) usedBy.set(id, []);
      if (!usedBy.get(id).includes(d.id)) usedBy.get(id).push(d.id);
    }
  }
  return { findings, sources, usedBy };
}

export const EMPTY_INDEX = { findings: new Map(), sources: new Map(), usedBy: new Map() };

export const FindingsContext = createContext(EMPTY_INDEX);

export const useFindings = () => useContext(FindingsContext);

/** Matches finding ids such as S3-L1, S12-W2, S1-Q1. */
export const FINDING_ID = /^S\d{1,3}-[A-Z]\d{1,3}$/;

/** Link targets inside the run page (query string only, so the current path is kept). */
export const findingHref = (id) => `?tab=sources&focus=${encodeURIComponent(id)}`;
export const sourceHref = (ref) => `?tab=sources&focus=${encodeURIComponent(ref)}`;
export const directionHref = (id) => `?tab=directions&focus=${encodeURIComponent(id)}`;
