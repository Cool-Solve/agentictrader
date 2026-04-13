interface Props {
  label: string;
  value: string;
  subtitle?: string | null;
}

export default function KpiCard({ label, value, subtitle }: Props) {
  return (
    <div className="bg-surface-light rounded-lg border border-border p-4">
      <p className="text-xs text-muted uppercase tracking-wider">{label}</p>
      <p className="text-xl font-semibold text-white mt-1">{value}</p>
      {subtitle && <p className="text-xs text-muted mt-1">{subtitle}</p>}
    </div>
  );
}
