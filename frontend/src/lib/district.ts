/** Shapes of the monthly district report. Every number is already rounded and checked by the server. */
export interface Cell {
  key: string;
  n?: number;
  pct?: number;
  hidden?: boolean;
  at_least?: boolean;
}
export interface Report {
  id: string;
  city_code: string;
  month: string;
  status: 'draft' | 'approved' | 'rejected';
  metrics: {
    min_group: number;
    families: number;
    children: number;
    ages: Cell[];
    needs: Cell[];
    checks: Cell[];
    activity: {
      hidden?: boolean;
      completed_pct?: number;
      per_week?: number;
      taking_part?: Omit<Cell, 'key'>;
      joined_in_pct?: number;
    };
    screen: { hidden?: boolean; start?: number; now?: number };
    services: { key: string; n: number }[];
  };
  summary: string | null;
  steps: string[];
  sample: boolean;
  reviewed_at: string | null;
  note?: string | null;
}

/** The needs chosen for most children, largest first. Hidden groups never appear. */
export const topNeeds = (needs: Cell[], n = 3): Cell[] =>
  needs
    .filter((c) => !c.hidden && c.pct)
    .sort((a, b) => b.pct! - a.pct!)
    .slice(0, n);

export function monthName(iso: string, locale: string, month: 'long' | 'short' = 'long'): string {
  return new Date(`${iso}T12:00:00Z`).toLocaleDateString(locale === 'ur' ? 'ur-PK-u-nu-latn' : 'en-GB', {
    month,
    timeZone: 'UTC',
    ...(month === 'long' ? { year: 'numeric' as const } : {})
  });
}

/** The first day of each of the last `n` finished months, newest first. */
export function finishedMonths(today: string, n: number): string[] {
  const [y, m] = today.split('-').map(Number) as [number, number];
  return Array.from({ length: n }, (_, i) => new Date(Date.UTC(y, m - 2 - i, 1)).toISOString().slice(0, 10));
}
