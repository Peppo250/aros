import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { AlertCircle, Bot, Clock, Server, Sparkles } from 'lucide-react';
import { api } from '../services/api';
import { useApi } from '../lib/useApi';
import { errorMessage, httpStatus } from '../lib/format';
import { cx } from '../lib/cx';
import { Button, Card, Notice, PageHeader } from '../components/ui';

const MIN = 3;
const MAX = 300;
const EXAMPLES = ['federated learning on non-IID data', 'retrieval-augmented generation evaluation', 'solid-state battery electrolytes'];

const normalize = (s) => s.split(/\s+/).filter(Boolean).join(' ');

function validate(topic) {
  const t = normalize(topic);
  if (!t) return 'Enter a topic to research.';
  if (t.length < MIN) return `The topic needs at least ${MIN} characters.`;
  if (t.length > MAX) return `Keep the topic under ${MAX} characters (now ${t.length}).`;
  if (!/[\p{L}\p{N}]{2,}/u.test(t)) return 'The topic needs at least one word.';
  return '';
}

export default function NewResearch() {
  const navigate = useNavigate();
  const [topic, setTopic] = useState('');
  const [pickedMode, setMode] = useState(null);
  const [touched, setTouched] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const health = useApi(() => api.getHealth(false), 'health');

  // Until the user picks, follow the server's configured default (AROS_DEFAULT_MODE).
  const mode = pickedMode ?? health.data?.settings?.default_mode ?? 'server';
  const llm = health.data?.models?.llm;
  const llmBroken = llm?.status?.startsWith('error');
  const validation = validate(topic);
  const showValidation = touched && validation;
  const length = normalize(topic).length;

  const submit = async (e) => {
    e.preventDefault();
    setTouched(true);
    if (validation) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const res = await api.startResearch(normalize(topic), mode);
      navigate(`/runs/${res.run_id}`);
    } catch (err) {
      setSubmitError(err);
      setSubmitting(false);
    }
  };

  const modes = [
    {
      value: 'server',
      icon: Server,
      title: 'AROS writes it',
      text: 'The backend writes every stage with its configured model.',
      detail: llm?.spec ? (
        <>
          Model: <span className="font-mono">{llm.spec}</span>
          {llmBroken && <span className="text-rose-700 dark:text-rose-300"> (not usable: {llm.status.replace(/^error:\s*/, '')})</span>}
        </>
      ) : null,
    },
    {
      value: 'client',
      icon: Bot,
      title: 'My assistant writes it',
      text: 'AROS collects and reads the evidence, then pauses; an assistant connected through MCP writes each stage.',
      detail: 'Uses the get_synthesis_task and submit_synthesis tools (docs/mcp.md).',
    },
  ];

  const queueFull = httpStatus(submitError) === 429;

  return (
    <div className="mx-auto max-w-2xl space-y-6">
      <PageHeader
        title="New research"
        description="Name a topic. AROS collects papers, citations, repositories, patents, datasets and trends, reads the key sources in full, and writes a dossier with research directions."
      />

      <Card as="form" onSubmit={submit} noValidate className="space-y-6 p-4 sm:p-6" aria-label="Start a research run">
        {submitError && (
          <Notice tone={queueFull ? 'warning' : 'danger'} icon={queueFull ? Clock : AlertCircle} title={queueFull ? 'The research queue is full' : 'Could not start the run'}>
            {queueFull ? (
              <>
                AROS runs a limited number of research runs at once (set by <code className="font-mono text-xs">AROS_MAX_QUEUED</code>).
                Wait for a run to finish, then try again.
                <span className="mt-1 block text-xs opacity-80">{errorMessage(submitError)}</span>
              </>
            ) : (
              errorMessage(submitError)
            )}
          </Notice>
        )}

        <div className="space-y-2">
          <label htmlFor="topic" className="block text-sm font-medium text-fg">
            Topic
          </label>
          <input
            id="topic"
            type="text"
            value={topic}
            onChange={(e) => setTopic(e.target.value)}
            onBlur={() => setTouched(true)}
            disabled={submitting}
            maxLength={MAX + 50}
            autoComplete="off"
            aria-invalid={!!showValidation}
            aria-describedby="topic-help"
            placeholder="e.g. graph neural networks for molecule property prediction"
            className={cx(
              'w-full rounded-lg border bg-bg px-3.5 py-2.5 text-fg placeholder:text-subtle focus:outline-none focus:ring-2 focus:ring-primary/30',
              showValidation ? 'border-rose-500' : 'border-border focus:border-primary',
            )}
          />
          <div id="topic-help" className="flex justify-between gap-3 text-xs">
            <span className={showValidation ? 'text-rose-700 dark:text-rose-300' : 'text-subtle'} aria-live="polite">
              {showValidation || 'A specific phrase works best: the method, the problem, or both.'}
            </span>
            <span className={cx('tabular-nums', length > MAX ? 'text-rose-700 dark:text-rose-300' : 'text-subtle')}>
              {length}/{MAX}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 pt-1">
            <span className="text-xs text-subtle">Try:</span>
            {EXAMPLES.map((ex) => (
              <button
                key={ex}
                type="button"
                onClick={() => setTopic(ex)}
                className="rounded-full border border-border px-2.5 py-0.5 text-xs text-muted hover:bg-surface-2"
              >
                {ex}
              </button>
            ))}
          </div>
        </div>

        <fieldset className="space-y-2">
          <legend className="text-sm font-medium text-fg">Who writes the analysis?</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            {modes.map(({ value, icon: Icon, title, text, detail }) => (
              <label
                key={value}
                className={cx(
                  'flex cursor-pointer gap-3 rounded-lg border p-3 transition-colors',
                  mode === value ? 'border-primary bg-primary-soft' : 'border-border hover:bg-surface-2',
                )}
              >
                <input
                  type="radio"
                  name="mode"
                  value={value}
                  checked={mode === value}
                  onChange={() => setMode(value)}
                  disabled={submitting}
                  className="mt-1 h-4 w-4 accent-[var(--accent)]"
                />
                <span className="min-w-0 space-y-1">
                  <span className="flex items-center gap-1.5 text-sm font-medium text-fg">
                    <Icon className="h-4 w-4 text-primary" aria-hidden="true" /> {title}
                  </span>
                  <span className="block text-xs leading-relaxed text-muted">{text}</span>
                  {detail && <span className="block break-words text-xs text-subtle">{detail}</span>}
                </span>
              </label>
            ))}
          </div>
          {mode === 'server' && llmBroken && (
            <Notice tone="warning" icon={AlertCircle}>
              The backend&apos;s text model is not usable right now, so this run would fail at the writing stages. Fix the model
              configuration (see System) or let your assistant write it.
            </Notice>
          )}
        </fieldset>

        <div className="flex flex-col-reverse gap-3 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-xs text-subtle">A run usually takes a few minutes. You can leave this page; it keeps running.</p>
          <Button type="submit" variant="primary" icon={Sparkles} loading={submitting}>
            {submitting ? 'Starting…' : 'Start research'}
          </Button>
        </div>
      </Card>
    </div>
  );
}
