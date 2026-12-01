import { useState } from 'react';
import { Activity, Boxes, Cpu, Database, KeyRound, RefreshCw, Settings2 } from 'lucide-react';
import { api, API_BASE_URL } from '../services/api';
import { useApi } from '../lib/useApi';
import { errorMessage, formatDuration, humanize } from '../lib/format';
import { Badge, Button, Card, CardHeader, ErrorState, LoadingBlock, Notice, PageHeader } from '../components/ui';

// Env var names from src/backend/.env.example.
const ROLES = [
  { key: 'llm', label: 'Text model', use: 'Writes every analysis stage (server mode).', env: ['AROS_LLM', 'AROS_LLM_API_KEY', 'AROS_LLM_BASE_URL'] },
  { key: 'fast', label: 'Fast model', use: 'Query expansion, patent relevance, small JSON jobs. Empty = text model.', env: ['AROS_LLM_FAST', 'AROS_LLM_FAST_API_KEY', 'AROS_LLM_FAST_BASE_URL'] },
  { key: 'fallback', label: 'Fallback model', use: 'Tried when the text or fast model errors. Empty = none.', env: ['AROS_LLM_FALLBACK', 'AROS_LLM_FALLBACK_API_KEY', 'AROS_LLM_FALLBACK_BASE_URL'] },
  { key: 'embeddings', label: 'Embeddings', use: 'Vector search over the collected evidence.', env: ['AROS_EMBEDDINGS', 'AROS_EMBEDDINGS_API_KEY', 'AROS_EMBEDDINGS_BASE_URL'] },
];

const SERVICES = [
  { key: 'database', label: 'Database (PostgreSQL)', env: 'DATABASE_URL', required: true },
  { key: 'vector_store', label: 'Vector store (Qdrant)', env: 'QDRANT_URL or QDRANT_HOST / QDRANT_PORT' },
  { key: 'graph_store', label: 'Graph store (Neo4j)', env: 'NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD' },
];

const OTHER_ENV = [
  ['AROS_DEFAULT_MODE', 'Who writes dossiers when a request does not say: server or client.'],
  ['AROS_MAX_QUEUED', 'Runs running or waiting at once; more are refused (HTTP 429).'],
  ['AROS_DEEP_READ_N', 'Sources read in full per run.'],
  ['AROS_SOURCES / AROS_SOURCE_LIMIT', 'Which collectors run, and items per source.'],
  ['AROS_MIN_EVIDENCE, AROS_MIN_RELEVANCE, AROS_MIN_SECTION_CHARS, AROS_MIN_GROUNDING', 'Quality standards (docs/quality_standards.md).'],
  ['AROS_API_KEY', 'Require an X-API-Key header; give the frontend the same value as VITE_AROS_API_KEY.'],
  ['AROS_CORS_ORIGINS', 'Browser origins allowed to call the API (must include this site).'],
  ['PATENTSVIEW_API_KEY, LENS_API_KEY, OPENALEX_API_KEY, GITHUB_TOKEN', 'Optional source keys for better coverage and rate limits.'],
];

function statusTone(status) {
  if (!status) return 'neutral';
  if (status === 'ok') return 'success';
  if (status === 'configured') return 'info';
  if (status.startsWith('error')) return 'danger';
  if (status.startsWith('unavailable')) return 'warning';
  return 'neutral';
}

function statusLabel(status) {
  if (!status) return 'Not set';
  if (status === 'ok') return 'Reachable';
  if (status === 'configured') return 'Configured (not tested)';
  if (status.startsWith('error')) return 'Error';
  if (status.startsWith('unavailable')) return 'Unavailable';
  return humanize(status);
}

const detail = (status) => (status && status.includes(':') ? status.slice(status.indexOf(':') + 1).trim() : null);

export default function SystemStatus() {
  const [probe, setProbe] = useState(0); // >0: the last load was a probe
  const { data, error, loading, reload } = useApi(() => api.getHealth(probe > 0), `health|${probe}`);
  const probing = loading && probe > 0;

  return (
    <div className="space-y-6">
      <PageHeader
        title="System"
        description="Which models and services this AROS backend is wired to. Read-only: configuration lives in environment variables on the backend (src/backend/.env)."
        actions={
          <>
            <Button size="sm" icon={RefreshCw} onClick={() => (probe ? setProbe(0) : reload())} disabled={loading}>
              Refresh
            </Button>
            <Button size="sm" variant="primary" icon={Activity} loading={probing} onClick={() => setProbe((p) => p + 1)}>
              Test models
            </Button>
          </>
        }
      />
      <p className="-mt-3 text-xs text-subtle">
        &ldquo;Test models&rdquo; sends one tiny request to every configured model and the embedding service. It verifies keys and
        endpoints and costs a few tokens on paid APIs. Backend: <span className="font-mono">{API_BASE_URL}</span>
      </p>

      {loading && !data ? (
        <Card><LoadingBlock label={probing ? 'Testing every model (can take a minute)…' : 'Checking the backend…'} /></Card>
      ) : error && !data ? (
        <Card><ErrorState title="Backend unreachable" message={errorMessage(error)} onRetry={reload} /></Card>
      ) : (
        <>
          <Notice tone={data.status === 'ok' ? 'success' : 'warning'} title={data.status === 'ok' ? 'All required services are working' : 'Degraded'}>
            {data.status === 'ok'
              ? 'The database and the text model are usable.'
              : 'The database or the text model has a problem. Server-mode runs will fail at the writing stages; client-mode runs (an assistant writes) still work if the database is up.'}
            {data.orchestrator && <> Orchestrator: <span className="font-mono">{data.orchestrator}</span> (AROS_ORCHESTRATOR).</>}
          </Notice>

          <Card aria-labelledby="models-title">
            <CardHeader id="models-title" title="Models" icon={Cpu} description="Spec format: provider:model, e.g. ollama:qwen3:8b or anthropic:claude-sonnet-5-5." />
            <ul className="divide-y divide-border">
              {ROLES.map((role) => {
                const m = data.models?.[role.key];
                return (
                  <li key={role.key} className="space-y-1.5 px-4 py-3 sm:px-5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-medium text-fg">{role.label}</span>
                      <Badge tone={m ? statusTone(m.status) : 'neutral'}>{m ? statusLabel(m.status) : 'Not set'}</Badge>
                      {m?.latency_ms != null && <span className="text-xs text-subtle">{formatDuration(m.latency_ms)}</span>}
                      {m?.dimensions != null && <span className="text-xs text-subtle">{m.dimensions} dimensions</span>}
                    </div>
                    <p className="text-xs text-subtle">{role.use}</p>
                    {m && (
                      <dl className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
                        <div className="flex gap-1"><dt className="text-subtle">Spec</dt><dd className="break-all font-mono text-muted">{m.spec}</dd></div>
                        {(m.endpoint || m.base_url) && (
                          <div className="flex gap-1"><dt className="text-subtle">Endpoint</dt><dd className="break-all font-mono text-muted">{m.endpoint || m.base_url}</dd></div>
                        )}
                        <div className="flex items-center gap-1">
                          <dt className="text-subtle"><KeyRound className="h-3 w-3" aria-hidden="true" /><span className="sr-only">API key</span></dt>
                          <dd className="text-muted">{m.api_key_set ? 'role API key set' : 'no role key (provider-wide key or none)'}</dd>
                        </div>
                      </dl>
                    )}
                    {detail(m?.status) && statusTone(m.status) === 'danger' && (
                      <p className="break-words text-xs text-rose-700 dark:text-rose-300">{detail(m.status)}</p>
                    )}
                    <p className="text-xs text-subtle">
                      Set with {role.env.map((e, i) => (
                        <span key={e}>{i > 0 && ', '}<code className="font-mono text-muted">{e}</code></span>
                      ))}
                    </p>
                  </li>
                );
              })}
            </ul>
          </Card>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
            <Card aria-labelledby="services-title">
              <CardHeader id="services-title" title="Services" icon={Database} />
              <ul className="divide-y divide-border">
                {SERVICES.map((s) => {
                  const st = data.checks?.[s.key];
                  return (
                    <li key={s.key} className="space-y-1 px-4 py-3 sm:px-5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-medium text-fg">{s.label}</span>
                        <Badge tone={statusTone(st)}>{statusLabel(st)}</Badge>
                        {!s.required && <span className="text-xs text-subtle">optional</span>}
                      </div>
                      {detail(st) && statusTone(st) !== 'success' && <p className="break-words text-xs text-subtle">{detail(st)}</p>}
                      <p className="text-xs text-subtle">Set with <code className="font-mono text-muted">{s.env}</code></p>
                    </li>
                  );
                })}
              </ul>
            </Card>

            <Card aria-labelledby="sources-title">
              <CardHeader id="sources-title" title="Evidence sources" icon={Boxes} description="Enabled with AROS_SOURCES." />
              <div className="space-y-3 px-4 py-3 sm:px-5">
                <ul className="flex flex-wrap gap-1.5">
                  {(data.sources?.available || []).map((s) => {
                    const on = data.sources?.enabled?.includes(s);
                    return (
                      <li key={s}>
                        <Badge tone={on ? 'success' : 'neutral'}>{humanize(s)}{on ? '' : ' (off)'}</Badge>
                      </li>
                    );
                  })}
                </ul>
                {data.providers?.length > 0 && (
                  <p className="text-xs text-subtle">
                    Model providers available: <span className="text-muted">{data.providers.join(', ')}</span>
                  </p>
                )}
              </div>
            </Card>
          </div>

          <Card aria-labelledby="env-title">
            <CardHeader id="env-title" title="Other settings" icon={Settings2} description="Not reported by /health; listed here so you know where to change them. See src/backend/.env.example." />
            <dl className="divide-y divide-border text-sm">
              {OTHER_ENV.map(([k, v]) => (
                <div key={k} className="grid gap-1 px-4 py-2.5 sm:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] sm:px-5">
                  <dt className="break-words font-mono text-xs text-fg">{k}</dt>
                  <dd className="text-xs text-muted">{v}</dd>
                </div>
              ))}
            </dl>
          </Card>
        </>
      )}
    </div>
  );
}
