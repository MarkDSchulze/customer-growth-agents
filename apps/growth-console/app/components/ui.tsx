import type {ReactNode} from 'react';
import {label, TONE} from '../lib/format';
import {domain} from '../lib/domains';

export function StateBadge({state}: {state: string}) {
  return <span className={`badge ${TONE[state] ?? 'gray'}`}>{label(state)}</span>;
}

export function Badge({tone = 'gray', children}: {tone?: string; children: ReactNode}) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

export function DomainChip({name}: {name: string}) {
  const info = domain(name);
  const Icon = info.icon;
  return <span className={`domain-chip ${info.color}`}><Icon size={13} aria-hidden/>{name}</span>;
}

export function Metric({name, value, detail, tone}: {name: string; value: ReactNode; detail: string; tone?: string}) {
  return <article className={`metric ${tone ?? ''}`}>
    <div className="metric-name">{name}</div>
    <strong>{value}</strong>
    <p>{detail}</p>
  </article>;
}

export function Panel({title, subtitle, actions, children, className, labelledBy}:
  {title: string; subtitle?: string; actions?: ReactNode; children: ReactNode; className?: string; labelledBy?: string}) {
  const id = labelledBy ?? `panel-${title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`;
  return <section className={`panel ${className ?? ''}`} aria-labelledby={id}>
    <header className="panel-heading">
      <div><h2 id={id}>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>
      {actions && <div className="panel-actions">{actions}</div>}
    </header>
    <div className="panel-body">{children}</div>
  </section>;
}

export function Empty({children}: {children: ReactNode}) {
  return <p className="empty">{children}</p>;
}
