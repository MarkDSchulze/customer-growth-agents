export const label = (value: string | null | undefined) =>
  (value ?? '').toLowerCase().replaceAll('_', ' ');

export const percent = (value: number | null | undefined, digits = 1) =>
  value == null ? '—' : `${(value * 100).toFixed(digits)}%`;

export const money = (values: Record<string, number> | null | undefined) => {
  const entries = Object.entries(values ?? {});
  if (!entries.length) return '—';
  return entries.map(([currency, amount]) =>
    new Intl.NumberFormat('en-US', {style: 'currency', currency}).format(amount)).join(' · ');
};

export const time = (iso: string) =>
  new Date(iso).toLocaleTimeString([], {hour: '2-digit', minute: '2-digit', second: '2-digit'});

export const sum = (values: Record<string, number> | undefined) =>
  Object.values(values ?? {}).reduce((a, b) => a + b, 0);

// Workflow and action state presentation shared by every view.
export const TONE: Record<string, string> = {
  COMPLETED: 'green', ACCEPTED: 'green', SUPPRESSED: 'amber', HOLDOUT: 'blue', DRY_RUN: 'blue',
  APPROVAL_PENDING: 'violet', AWAITING_APPROVAL: 'violet', PLANNED: 'gray', EXECUTING: 'gray',
  RECEIVED: 'gray', RETRY_PENDING: 'gray', RECONCILING: 'red', FAILED_REVIEW: 'red',
  REJECTED: 'red', CANCELLED: 'gray', EXPIRED: 'gray',
};

export const STATES = ['RECEIVED', 'PLANNED', 'EXECUTING', 'APPROVAL_PENDING', 'COMPLETED', 'SUPPRESSED',
  'HOLDOUT', 'CANCELLED', 'EXPIRED', 'FAILED_REVIEW', 'DRY_RUN'] as const;
