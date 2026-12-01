import { API_BASE_URL } from '../services/api';

// ---------- Run and stage status ----------

export const FINAL_STATUSES = ['completed', 'failed', 'awaiting_synthesis'];

/** True while the pipeline is still working on the run (queued or collecting/writing). */
export function isRunning(status) {
  return !!status && !FINAL_STATUSES.includes(status);
}

/** Display info for a run status. Milestone statuses ("papers_completed"...) mean the run is in progress. */
export function runStatusMeta(status) {
  switch (status) {
    case 'completed':
      return { label: 'Completed', tone: 'success' };
    case 'failed':
      return { label: 'Failed', tone: 'danger' };
    case 'awaiting_synthesis':
      return { label: 'Awaiting assistant', tone: 'violet' };
    case 'queued':
      return { label: 'Queued', tone: 'neutral', live: true };
    case undefined:
    case null:
    case '':
      return { label: 'Unknown', tone: 'neutral' };
    default:
      return { label: 'Running', tone: 'info', live: true, detail: humanize(status) };
  }
}

export function stageStatusMeta(status) {
  switch (status) {
    case 'done':
      return { label: 'Done', tone: 'success' };
    case 'degraded':
      return { label: 'Degraded', tone: 'warning' };
    case 'skipped':
      return { label: 'Skipped', tone: 'neutral' };
    case 'failed':
      return { label: 'Failed', tone: 'danger' };
    case 'running':
      return { label: 'Running', tone: 'info', live: true };
    case 'awaiting_client':
      return { label: 'Awaiting assistant', tone: 'violet' };
    case 'pending':
    case undefined:
    case null:
      return { label: 'Pending', tone: 'neutral' };
    default:
      return { label: humanize(status), tone: 'neutral' };
  }
}

export function gradeMeta(grade) {
  switch (grade) {
    case 'pass':
      return { label: 'Pass', tone: 'success' };
    case 'warn':
      return { label: 'Warn', tone: 'warning' };
    case 'fail':
      return { label: 'Fail', tone: 'danger' };
    default:
      return null;
  }
}

// Stage order as the pipeline runs them; unknown stages are appended in server order.
export const STAGE_GROUPS = [
  { key: 'collect', label: 'Collect evidence', stages: ['papers', 'github', 'patents', 'datasets', 'trends', 'citations'] },
  { key: 'check', label: 'Check and index', stages: ['evidence_gate', 'embed', 'graph'] },
  { key: 'read', label: 'Read key sources', stages: ['fetch_sources', 'reading'] },
  { key: 'write', label: 'Write the dossier', stages: ['fusion', 'gap', 'directions', 'novelty', 'patent_opportunity', 'report'] },
];

export const STAGE_LABELS = {
  papers: 'Papers',
  github: 'GitHub repositories',
  patents: 'Patents',
  datasets: 'Datasets',
  trends: 'Trends',
  citations: 'Citations',
  evidence_gate: 'Evidence gate',
  embed: 'Embeddings',
  graph: 'Knowledge graph',
  fetch_sources: 'Fetch full texts',
  reading: 'Deep reading',
  fusion: 'Landscape (fusion)',
  gap: 'Research gaps',
  directions: 'Research directions',
  novelty: 'Novelty',
  patent_opportunity: 'Patent opportunities',
  report: 'Final report',
};

export const stageLabel = (name) => STAGE_LABELS[name] || humanize(name);

export function humanize(s) {
  if (!s) return '';
  const t = String(s).replace(/_/g, ' ');
  return t.charAt(0).toUpperCase() + t.slice(1);
}

// ---------- Numbers, times ----------

export function formatDuration(ms) {
  if (ms == null || Number.isNaN(ms)) return null;
  if (ms < 1000) return `${Math.round(ms)} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min ${Math.round(s % 60)} s`;
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

export function elapsedMs(start, end) {
  if (!start || !end) return null;
  const d = new Date(end) - new Date(start);
  return Number.isFinite(d) && d >= 0 ? d : null;
}

export function formatDateTime(value) {
  if (!value) return null;
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return null;
  return d.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
}

export function timeAgo(value) {
  if (!value) return null;
  const d = new Date(value);
  const diff = (Date.now() - d.getTime()) / 1000;
  if (!Number.isFinite(diff)) return null;
  if (diff < 45) return 'just now';
  if (diff < 3600) return `${Math.round(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.round(diff / 3600)} h ago`;
  if (diff < 86400 * 7) return `${Math.round(diff / 86400)} d ago`;
  return d.toLocaleDateString();
}

export function formatNumber(n, digits = 0) {
  if (n == null || Number.isNaN(Number(n))) return null;
  return Number(n).toLocaleString(undefined, { maximumFractionDigits: digits });
}

export function formatPercent(ratio) {
  if (ratio == null || Number.isNaN(Number(ratio))) return null;
  return `${Math.round(Number(ratio) * 100)}%`;
}

// ---------- Text ----------

/** Text from the API is UTF-8 and shown as is (kept as a hook for display-only cleanup). */
export function fixText(s) {
  return s;
}

// ---------- Errors ----------

/** A readable message for an axios error from the AROS API. */
export function errorMessage(err, fallback = 'Something went wrong.') {
  if (!err) return fallback;
  const res = err.response;
  if (!res) {
    if (err.code === 'ECONNABORTED') return 'The request timed out. The backend may be busy; try again.';
    const origin = typeof window !== 'undefined' ? window.location.origin : 'this site';
    return `Can't reach the AROS backend at ${API_BASE_URL}. Check that it is running and that AROS_CORS_ORIGINS includes ${origin}.`;
  }
  if (res.status === 401) {
    return 'The backend requires an API key. Set VITE_AROS_API_KEY to the backend\'s AROS_API_KEY and restart the frontend.';
  }
  const detail = res.data?.detail;
  if (typeof detail === 'string' && detail) return detail;
  if (Array.isArray(detail)) {
    return detail.map((d) => d?.msg || JSON.stringify(d)).join('; ');
  }
  return `${fallback} (HTTP ${res.status})`;
}

export const httpStatus = (err) => err?.response?.status;
