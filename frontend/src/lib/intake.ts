/** Shape of the intake questionnaire served from content (`/intake-questionnaires/current`). */
import { t, type Locale } from '$lib/i18n/i18n.svelte';

export type Localised = Record<Locale, string>;
export interface Option extends Localised {
  value: string | number;
}
export interface Question extends Localised {
  code: string;
  type: 'single' | 'multi' | 'number' | 'time' | 'level' | 'text';
  required?: boolean;
  essential?: boolean;
  private?: boolean;
  option_set?: string;
  options?: Option[];
  min?: number;
  max?: number;
  default?: string[];
}
export interface Section extends Localised {
  id: string;
  questions: Question[];
}
export interface Questionnaire {
  version: number;
  review_status: string;
  option_sets: Record<string, Option[]>;
  sections: Section[];
}

export function optionsOf(q: Question, n: Questionnaire): Option[] {
  return q.options ?? (q.option_set ? (n.option_sets[q.option_set] ?? []) : []);
}

/** Localised labels for stored option values, e.g. in the one-page summary. */
export function labels(n: Questionnaire, code: string, values: unknown, locale: Locale): string[] {
  const q = n.sections.flatMap((s) => s.questions).find((x) => x.code === code);
  if (!q) return [];
  const list: unknown[] = Array.isArray(values) ? values : [values];
  return optionsOf(q, n)
    .filter((o) => list.includes(o.value))
    .map((o) => o[locale]);
}

/** Name of a needed answer, also for the two that are lists and not questions. */
export function missingLabel(n: Questionnaire, field: string, locale: Locale): string {
  if (field === 'B.timeline_meals') return t('intake.timeline.title');
  if (field === 'C.screen_triggers') return t('intake.triggers.title');
  return n.sections.flatMap((s) => s.questions).find((q) => q.code === field)?.[locale] ?? field;
}

/** "3 years 4 months" parts from an age in months. */
export const ageParts = (months: number) => ({ y: Math.floor(months / 12), m: months % 12 });
