import type { ReactNode } from 'react';
import { AlertTriangle, CheckCircle2, Info, XCircle } from 'lucide-react';

export function PageHeader({
  title,
  subtitle,
  icon,
  actions,
}: {
  title: string;
  subtitle?: string;
  icon?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="min-w-0">
        <h1 className="flex items-center gap-2 text-lg font-semibold tracking-tight text-slate-900">
          {icon}
          <span className="truncate">{title}</span>
        </h1>
        {subtitle && <p className="mt-1 text-xs leading-relaxed text-slate-500">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function PanelCard({
  children,
  className = '',
}: {
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`rounded-2xl border border-slate-200/80 bg-white shadow-xs ${className}`}
    >
      {children}
    </section>
  );
}

type BadgeTone = 'neutral' | 'indigo' | 'emerald' | 'amber' | 'rose';

const BADGE_STYLES: Record<BadgeTone, string> = {
  neutral: 'bg-slate-100 text-slate-600 ring-slate-200/80',
  indigo: 'bg-indigo-50 text-indigo-700 ring-indigo-200/70',
  emerald: 'bg-emerald-50 text-emerald-700 ring-emerald-200/70',
  amber: 'bg-amber-50 text-amber-800 ring-amber-200/80',
  rose: 'bg-rose-50 text-rose-700 ring-rose-200/70',
};

export function StatusBadge({
  children,
  tone = 'neutral',
  className = '',
}: {
  children: ReactNode;
  tone?: BadgeTone;
  className?: string;
}) {
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${BADGE_STYLES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}

type NoticeTone = 'info' | 'success' | 'warning' | 'error';

const NOTICE_STYLES: Record<NoticeTone, { cls: string; Icon: typeof Info; role: 'status' | 'alert' }> = {
  info: { cls: 'border-indigo-200/80 bg-indigo-50/70 text-indigo-800', Icon: Info, role: 'status' },
  success: { cls: 'border-emerald-200/80 bg-emerald-50/80 text-emerald-800', Icon: CheckCircle2, role: 'status' },
  warning: { cls: 'border-amber-200/80 bg-amber-50/80 text-amber-800', Icon: AlertTriangle, role: 'alert' },
  error: { cls: 'border-rose-200/80 bg-rose-50/80 text-rose-700', Icon: XCircle, role: 'alert' },
};

export function InlineNotice({
  tone = 'info',
  children,
  className = '',
}: {
  tone?: NoticeTone;
  children: ReactNode;
  className?: string;
}) {
  const { cls, Icon, role } = NOTICE_STYLES[tone];
  return (
    <div
      role={role}
      className={`flex items-start gap-2 rounded-xl border px-3.5 py-2.5 text-xs leading-relaxed ${cls} ${className}`}
    >
      <Icon className="mt-0.5 h-3.5 w-3.5 shrink-0" />
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}
