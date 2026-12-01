import { useEffect, useState } from 'react';
import { Link, NavLink, useLocation } from 'react-router-dom';
import { FlaskConical, LayoutDashboard, ListChecks, Menu, Monitor, Moon, Plus, Server, Sun, X } from 'lucide-react';
import { api } from '../services/api';
import { useApi } from '../lib/useApi';
import { getThemePref, setThemePref } from '../lib/theme';
import { cx } from '../lib/cx';

const NAV = [
  { name: 'Dashboard', path: '/', icon: LayoutDashboard, end: true },
  { name: 'New research', path: '/research/new', icon: Plus },
  { name: 'Runs', path: '/runs', icon: ListChecks },
  { name: 'System', path: '/system', icon: Server },
];

function BackendStatus() {
  const { data, error, loading } = useApi(() => api.getHealth(false), 'health', { pollMs: 60000 });
  let tone = 'bg-slate-400';
  let label = 'Checking backend…';
  if (error) {
    tone = 'bg-rose-500';
    label = 'Backend unreachable';
  } else if (!loading && data) {
    tone = data.status === 'ok' ? 'bg-emerald-500' : 'bg-amber-500';
    label = data.status === 'ok' ? 'Backend online' : 'Backend degraded';
  }
  return (
    <Link to="/system" className="flex items-center gap-2 rounded-md px-2 py-1.5 text-xs text-muted hover:bg-surface-2 hover:text-fg" aria-live="polite">
      <span className={cx('h-2 w-2 rounded-full', tone)} aria-hidden="true" />
      {label}
    </Link>
  );
}

const THEMES = [
  { value: 'light', label: 'Light', icon: Sun },
  { value: 'system', label: 'System', icon: Monitor },
  { value: 'dark', label: 'Dark', icon: Moon },
];

function ThemeToggle() {
  const [pref, setPref] = useState(getThemePref);
  useEffect(() => {
    if (pref !== 'system' || !window.matchMedia) return undefined;
    const mq = window.matchMedia('(prefers-color-scheme: dark)');
    const onChange = () => setThemePref('system');
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, [pref]);
  return (
    <div role="radiogroup" aria-label="Color theme" className="inline-flex rounded-lg border border-border bg-surface p-0.5">
      {THEMES.map(({ value, label, icon: Icon }) => (
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={pref === value}
          title={`${label} theme`}
          onClick={() => {
            setPref(value);
            setThemePref(value);
          }}
          className={cx(
            'rounded-md p-1.5 text-subtle hover:text-fg focus-visible:outline-2 focus-visible:outline-primary',
            pref === value && 'bg-surface-2 text-fg',
          )}
        >
          <Icon className="h-3.5 w-3.5" aria-hidden="true" />
          <span className="sr-only">{label}</span>
        </button>
      ))}
    </div>
  );
}

function NavLinks({ onNavigate }) {
  return (
    <ul className="space-y-1">
      {NAV.map(({ name, path, icon: Icon, end }) => (
        <li key={path}>
          <NavLink
            to={path}
            end={end}
            onClick={onNavigate}
            className={({ isActive }) =>
              cx(
                'flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors',
                isActive ? 'bg-primary-soft text-primary' : 'text-muted hover:bg-surface-2 hover:text-fg',
              )
            }
          >
            <Icon className="h-4 w-4" aria-hidden="true" />
            {name}
          </NavLink>
        </li>
      ))}
    </ul>
  );
}

function Brand() {
  return (
    <Link to="/" className="flex items-center gap-2.5">
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-white">
        <FlaskConical className="h-4 w-4" aria-hidden="true" />
      </span>
      <span>
        <span className="block text-sm font-semibold leading-tight text-fg">AROS</span>
        <span className="block text-[11px] leading-tight text-subtle">Research dossiers</span>
      </span>
    </Link>
  );
}

export default function DashboardLayout({ children }) {
  const [menuOpen, setMenuOpen] = useState(false);
  const location = useLocation();
  const [lastPath, setLastPath] = useState(location.pathname);
  if (lastPath !== location.pathname) {
    // Close the mobile menu after navigation.
    setLastPath(location.pathname);
    setMenuOpen(false);
  }

  return (
    <div className="flex min-h-screen flex-col bg-bg text-fg md:flex-row">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-surface focus:px-3 focus:py-2">
        Skip to content
      </a>

      {/* Mobile top bar */}
      <header className="sticky top-0 z-30 flex items-center justify-between border-b border-border bg-surface px-4 py-3 md:hidden">
        <Brand />
        <button
          type="button"
          onClick={() => setMenuOpen((o) => !o)}
          aria-expanded={menuOpen}
          aria-controls="mobile-nav"
          className="rounded-lg p-2 text-muted hover:bg-surface-2"
        >
          {menuOpen ? <X className="h-5 w-5" aria-hidden="true" /> : <Menu className="h-5 w-5" aria-hidden="true" />}
          <span className="sr-only">{menuOpen ? 'Close menu' : 'Open menu'}</span>
        </button>
      </header>
      {menuOpen && (
        <nav id="mobile-nav" aria-label="Main" className="border-b border-border bg-surface px-4 py-3 md:hidden">
          <NavLinks onNavigate={() => setMenuOpen(false)} />
          <div className="mt-3 flex items-center justify-between border-t border-border pt-3">
            <BackendStatus />
            <ThemeToggle />
          </div>
        </nav>
      )}

      {/* Desktop sidebar */}
      <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-border bg-surface md:flex">
        <div className="border-b border-border px-5 py-4">
          <Brand />
        </div>
        <nav aria-label="Main" className="flex-1 overflow-y-auto px-3 py-4">
          <NavLinks />
        </nav>
        <div className="space-y-2 border-t border-border p-3">
          <BackendStatus />
          <ThemeToggle />
        </div>
      </aside>

      <main id="main" className="min-w-0 flex-1">
        <div className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-6 lg:px-8 lg:py-8">{children}</div>
      </main>
    </div>
  );
}
