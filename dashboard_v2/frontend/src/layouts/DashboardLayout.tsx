import { useEffect, useState } from 'react';
import { NavLink, Outlet } from 'react-router';
import { useQueryClient } from '@tanstack/react-query';
import { useRealtimeStore } from '../stores/realtimeStore';
import { usePause, useResume, useKill } from '../api/mutations';
import LiveIndicator from '../components/LiveIndicator';
import ConfirmDialog from '../components/ConfirmDialog';

const navItems = [
  { to: '/', label: 'Overview', icon: '~' },
  { to: '/watchlist', label: 'Watchlist', icon: '#' },
  { to: '/signals', label: 'Signals', icon: '%' },
  { to: '/portfolio', label: 'Portfolio', icon: '$' },
  { to: '/news', label: 'News', icon: '>' },
  { to: '/debates', label: 'Debates', icon: '*' },
  { to: '/lineage', label: 'Lineage', icon: '/' },
  { to: '/timeline', label: 'Timeline', icon: '|' },
  { to: '/health', label: 'Health', icon: '+' },
  { to: '/tools', label: 'Tools', icon: '&' },
];

export default function DashboardLayout() {
  const queryClient = useQueryClient();
  const init = useRealtimeStore((s) => s.init);
  const destroy = useRealtimeStore((s) => s.destroy);
  const pause = usePause();
  const resume = useResume();
  const kill = useKill();
  const [showKillDialog, setShowKillDialog] = useState(false);

  useEffect(() => {
    init(queryClient);
    return () => destroy();
  }, [init, destroy, queryClient]);

  return (
    <div className="flex h-screen overflow-hidden">
      {/* Sidebar */}
      <aside className="w-56 shrink-0 bg-surface-light border-r border-border flex flex-col">
        <div className="px-4 py-4 border-b border-border">
          <h1 className="text-base font-semibold text-white tracking-tight">
            Agentic Trader
          </h1>
          <div className="flex items-center justify-between mt-1">
            <p className="text-xs text-muted">Dashboard v2</p>
            <LiveIndicator />
          </div>
        </div>
        <nav className="flex-1 overflow-y-auto py-2">
          {navItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              className={({ isActive }) =>
                `flex items-center gap-2.5 px-4 py-2 text-sm transition-colors ${
                  isActive
                    ? 'bg-accent/15 text-accent-light border-r-2 border-accent'
                    : 'text-muted hover:text-white hover:bg-surface-lighter/50'
                }`
              }
            >
              <span className="w-4 text-center font-mono text-xs opacity-60">{item.icon}</span>
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="px-4 py-3 border-t border-border space-y-1.5">
          <div className="flex gap-1.5">
            <button
              onClick={() => pause.mutate()}
              disabled={pause.isPending}
              className="flex-1 px-2 py-1 text-xs bg-warning/10 text-warning hover:bg-warning/20 rounded"
            >
              Pause
            </button>
            <button
              onClick={() => resume.mutate()}
              disabled={resume.isPending}
              className="flex-1 px-2 py-1 text-xs bg-success/10 text-success hover:bg-success/20 rounded"
            >
              Resume
            </button>
          </div>
          <button
            onClick={() => setShowKillDialog(true)}
            className="w-full px-2 py-1 text-xs bg-danger/10 text-danger hover:bg-danger/20 rounded"
          >
            Kill Switch
          </button>
          <p className="text-xs text-muted text-center pt-1">localhost only</p>
        </div>
        <ConfirmDialog
          open={showKillDialog}
          title="Kill Switch"
          message="This will flatten ALL open positions and halt trading. This cannot be undone."
          confirmLabel="Kill All"
          confirmText="KILL"
          danger
          onConfirm={() => { kill.mutate(); setShowKillDialog(false); }}
          onCancel={() => setShowKillDialog(false)}
        />
      </aside>

      {/* Main content */}
      <main className="flex-1 overflow-y-auto">
        <div className="p-6 max-w-7xl mx-auto">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
