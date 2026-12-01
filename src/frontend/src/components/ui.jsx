import { useEffect, useId, useRef } from 'react';
import { AlertTriangle, Inbox, Loader2, RefreshCw } from 'lucide-react';
import { TONE_BADGE, TONE_DOT, TONE_PANEL } from '../lib/tones';
import { cx } from '../lib/cx';

export function Card({ as: Tag = 'section', className, children, ...rest }) {
  return (
    <Tag className={cx('rounded-xl border border-border bg-surface shadow-sm', className)} {...rest}>
      {children}
    </Tag>
  );
}

export function CardHeader({ title, icon: Icon, actions, description, id }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border px-4 py-3 sm:px-5">
      <div className="min-w-0">
        <h2 id={id} className="flex items-center gap-2 text-sm font-semibold text-fg">
          {Icon && <Icon className="h-4 w-4 shrink-0 text-subtle" aria-hidden="true" />}
          {title}
        </h2>
        {description && <p className="mt-0.5 text-xs text-subtle">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Badge({ tone = 'neutral', live = false, className, children, title }) {
  return (
    <span
      title={title}
      className={cx(
        'inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset',
        TONE_BADGE[tone] || TONE_BADGE.neutral,
        className,
      )}
    >
      <span className={cx('h-1.5 w-1.5 rounded-full', TONE_DOT[tone] || TONE_DOT.neutral, live && 'animate-pulse')} aria-hidden="true" />
      {children}
    </span>
  );
}

export function Notice({ tone = 'info', icon: Icon, title, children, className, action }) {
  return (
    <div className={cx('flex gap-3 rounded-lg border p-3 text-sm sm:p-4', TONE_PANEL[tone], className)} role={tone === 'danger' ? 'alert' : undefined}>
      {Icon && <Icon className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />}
      <div className="min-w-0 flex-1 space-y-1">
        {title && <p className="font-semibold">{title}</p>}
        <div className="leading-relaxed opacity-90">{children}</div>
        {action && <div className="pt-2">{action}</div>}
      </div>
    </div>
  );
}

const BUTTON = {
  primary: 'bg-accent text-white hover:bg-accent-hover disabled:opacity-60',
  secondary: 'border border-border bg-surface text-fg hover:bg-surface-2 disabled:opacity-60',
  danger: 'bg-rose-600 text-white hover:bg-rose-700 disabled:opacity-60',
  ghost: 'text-muted hover:bg-surface-2 hover:text-fg disabled:opacity-60',
};

export function Button({ variant = 'secondary', size = 'md', className, loading, disabled, icon: Icon, children, ...rest }) {
  return (
    <button
      type="button"
      className={cx(
        'inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:cursor-not-allowed',
        size === 'sm' ? 'px-2.5 py-1.5 text-xs' : 'px-3.5 py-2 text-sm',
        BUTTON[variant],
        className,
      )}
      {...rest}
      disabled={loading || disabled}
    >
      {loading ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : Icon && <Icon className="h-4 w-4" aria-hidden="true" />}
      {children}
    </button>
  );
}

export function Spinner({ label = 'Loading', className }) {
  return (
    <span role="status" className={cx('inline-flex items-center gap-2 text-sm text-subtle', className)}>
      <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}

export function LoadingBlock({ label = 'Loading…' }) {
  return (
    <div className="flex justify-center py-16">
      <Spinner label={label} />
    </div>
  );
}

export function Skeleton({ className }) {
  return <div className={cx('animate-pulse rounded-md bg-surface-2', className)} aria-hidden="true" />;
}

export function EmptyState({ icon: Icon = Inbox, title, children, action }) {
  return (
    <div className="flex flex-col items-center px-4 py-12 text-center">
      <Icon className="h-8 w-8 text-subtle" aria-hidden="true" />
      <p className="mt-3 font-medium text-fg">{title}</p>
      {children && <div className="mt-1 max-w-md text-sm text-subtle">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ErrorState({ title = 'Could not load this', message, onRetry }) {
  return (
    <div className="flex flex-col items-center px-4 py-12 text-center" role="alert">
      <AlertTriangle className="h-8 w-8 text-rose-500" aria-hidden="true" />
      <p className="mt-3 font-medium text-fg">{title}</p>
      {message && <p className="mt-1 max-w-lg text-sm text-subtle">{message}</p>}
      {onRetry && (
        <Button className="mt-4" icon={RefreshCw} onClick={onRetry}>
          Try again
        </Button>
      )}
    </div>
  );
}

export function PageHeader({ title, description, actions, eyebrow }) {
  return (
    <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        {eyebrow}
        <h1 className="text-2xl font-semibold tracking-tight text-fg sm:text-3xl">{title}</h1>
        {description && <p className="mt-1 max-w-2xl text-sm text-muted">{description}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Stat({ label, value, hint, icon: Icon }) {
  return (
    <Card as="div" className="p-4">
      <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-subtle">
        {Icon && <Icon className="h-4 w-4" aria-hidden="true" />}
        {label}
      </div>
      <div className="mt-2 text-2xl font-semibold tabular-nums text-fg">{value ?? '—'}</div>
      {hint && <div className="mt-0.5 text-xs text-subtle">{hint}</div>}
    </Card>
  );
}

export function ProgressBar({ value, label }) {
  const v = Math.max(0, Math.min(100, Number(value) || 0));
  return (
    <div
      className="h-2 w-full overflow-hidden rounded-full bg-surface-2"
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={v}
    >
      <div className="h-full rounded-full bg-accent transition-[width] duration-500" style={{ width: `${v}%` }} />
    </div>
  );
}

/** Modal confirmation. Escape or the backdrop cancels; focus starts on Cancel. */
export function ConfirmDialog({ open, title, children, confirmLabel = 'Confirm', tone = 'danger', busy, onConfirm, onCancel }) {
  const cancelRef = useRef(null);
  const titleId = useId();
  useEffect(() => {
    if (!open) return undefined;
    cancelRef.current?.focus();
    const onKey = (e) => {
      if (e.key === 'Escape' && !busy) onCancel();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, busy, onCancel]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center p-4 sm:items-center">
      <div className="absolute inset-0 bg-black/50" onClick={busy ? undefined : onCancel} aria-hidden="true" />
      <div role="alertdialog" aria-modal="true" aria-labelledby={titleId} className="relative w-full max-w-md rounded-xl border border-border bg-surface p-5 shadow-xl">
        <h2 id={titleId} className="text-base font-semibold text-fg">
          {title}
        </h2>
        <div className="mt-2 space-y-2 text-sm text-muted">{children}</div>
        <div className="mt-5 flex justify-end gap-2">
          <Button ref={cancelRef} onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
          <Button variant={tone === 'danger' ? 'danger' : 'primary'} onClick={onConfirm} loading={busy}>
            {confirmLabel}
          </Button>
        </div>
      </div>
    </div>
  );
}
