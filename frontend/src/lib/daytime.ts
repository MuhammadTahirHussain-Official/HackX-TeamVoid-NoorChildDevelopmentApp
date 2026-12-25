/** Helpers for day blocks on the 15-minute grid (D-11). The server does the authoritative rounding and checks. */
export type Scope = 'weekday' | 'weekend' | 'dow';
export interface EditBlock {
  id: number;
  day_scope: Scope;
  day_of_week: number | null;
  start: string;
  end: string;
  kind: string;
  can_include_child: boolean;
  energy: 'low' | 'medium' | 'high' | null;
  meal_anchor: string | null;
  who: string[];
}

const DAY = 1440;
let next = 1;

export function toMinutes(v: string): number {
  const [h = 0, m = 0] = v.split(':').map(Number);
  return h * 60 + m;
}

export function toTime(minutes: number): string {
  const m = Math.max(0, Math.min(DAY, Math.round(minutes / 15) * 15));
  return `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
}

export function newBlock(b: Partial<EditBlock> & { start: string; end: string; kind: string }): EditBlock {
  return {
    day_scope: 'weekday',
    day_of_week: null,
    can_include_child: false,
    energy: null,
    meal_anchor: null,
    who: [],
    ...b,
    id: next++
  };
}

/** `<input type=time>` has no 24:00, so midnight as an end time is shown as 00:00. */
export const shown = (v: string): string => (v === '24:00' ? '00:00' : v);

/** The end sent to the server: 00:00–00:00 means the whole day. */
export function endForApi(start: string, end: string): string {
  return end === '00:00' && start === '00:00' ? '24:00' : end;
}

/** Positions on a 24-hour strip, in percent. A block past midnight gives two pieces. */
export function pieces(start: string, end: string): { from: number; size: number }[] {
  const s = toMinutes(start);
  const e = toMinutes(end) || DAY;
  const pct = (a: number, b: number) => ({ from: (a / DAY) * 100, size: ((b - a) / DAY) * 100 });
  if (e > s) return [pct(s, e)];
  return e === s ? [] : [pct(s, DAY), pct(0, e)];
}

export function isoWeek(d: Date): string {
  const day = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()));
  day.setUTCDate(day.getUTCDate() + 4 - (day.getUTCDay() || 7));
  const jan1 = Date.UTC(day.getUTCFullYear(), 0, 1);
  const week = Math.ceil(((day.getTime() - jan1) / 86_400_000 + 1) / 7);
  return `${day.getUTCFullYear()}-W${String(week).padStart(2, '0')}`;
}

/** Copy every weekday block to the weekend, replacing what was there. */
export function copyToWeekend(blocks: EditBlock[]): EditBlock[] {
  const keep = blocks.filter((b) => b.day_scope !== 'weekend');
  const copies = keep
    .filter((b) => b.day_scope === 'weekday')
    .map((b) => newBlock({ ...b, day_scope: 'weekend' }));
  return [...keep, ...copies];
}

export type PresetName = 'office' | 'night' | 'home' | 'student' | 'retired';
interface Preset {
  employment: 'fulltime' | 'shift' | 'home' | 'student' | 'retired';
  wake: string;
  sleep: string;
  blocks: [start: string, end: string, kind: string, join?: boolean][];
}
export const PRESETS: Record<PresetName, Preset> = {
  office: {
    employment: 'fulltime',
    wake: '06:30',
    sleep: '23:00',
    blocks: [
      ['08:00', '09:00', 'commute'],
      ['09:00', '17:00', 'work'],
      ['17:00', '18:00', 'commute'],
      ['21:30', '22:30', 'rest']
    ]
  },
  night: { employment: 'shift', wake: '14:00', sleep: '07:00', blocks: [['22:00', '06:00', 'work']] },
  home: {
    employment: 'home',
    wake: '06:00',
    sleep: '22:30',
    blocks: [
      ['07:00', '08:00', 'cooking', true],
      ['09:30', '11:00', 'chores', true],
      ['12:00', '13:00', 'cooking', true],
      ['18:30', '19:30', 'cooking', true]
    ]
  },
  student: { employment: 'student', wake: '07:00', sleep: '23:30', blocks: [['08:30', '14:00', 'work']] },
  retired: { employment: 'retired', wake: '05:30', sleep: '21:30', blocks: [['14:00', '15:30', 'rest']] }
};
