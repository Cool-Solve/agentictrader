import type { ReactNode } from 'react';

export interface TabDef {
  id: string;
  label: string;
  count?: number | null;
  tone?: 'default' | 'error' | 'warning' | 'accent';
  icon?: ReactNode;
}

function countToneClass(tone: TabDef['tone']): string {
  switch (tone) {
    case 'error':
      return 'bg-danger/20 text-danger';
    case 'warning':
      return 'bg-warning/20 text-warning';
    case 'accent':
      return 'bg-accent/20 text-accent-light';
    default:
      return 'bg-surface-lighter text-muted';
  }
}

export default function Tabs({
  tabs,
  active,
  onChange,
}: {
  tabs: TabDef[];
  active: string;
  onChange: (id: string) => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-1 border-b border-border">
      {tabs.map((t) => {
        const isActive = t.id === active;
        const showCount = t.count != null && t.count > 0;
        return (
          <button
            key={t.id}
            type="button"
            onClick={() => onChange(t.id)}
            className={`relative flex items-center gap-2 px-3 py-2 text-xs font-medium transition-colors border-b-2 -mb-px ${
              isActive
                ? 'text-white border-accent'
                : 'text-muted border-transparent hover:text-white'
            }`}
          >
            {t.icon}
            <span>{t.label}</span>
            {showCount && (
              <span className={`rounded px-1.5 py-0.5 text-[10px] font-mono ${countToneClass(t.tone)}`}>
                {t.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
