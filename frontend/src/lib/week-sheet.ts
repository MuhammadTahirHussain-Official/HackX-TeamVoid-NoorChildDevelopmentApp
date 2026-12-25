/** Collects one week for the PDF: what this adult may see (D-07), and how each activity is done. */
import { dayLabel, memberName, named, rest, type Activity, type Plan } from '$lib/care.svelte';
import { weekFrom } from '$lib/dates';
import { i18n, t } from '$lib/i18n/i18n.svelte';
import { download, type Sheet } from '$lib/sheet';

const longDate = (iso: string) =>
  new Date(`${iso}T12:00:00Z`).toLocaleDateString(i18n.locale === 'ur' ? 'ur-PK-u-nu-latn' : 'en-GB', {
    day: 'numeric',
    month: 'long',
    year: 'numeric'
  });

export function weekSheet(plan: Plan, activities: Activity[]): Sheet {
  const slots = plan.slots.filter((s) => s.full && !['replaced', 'skipped'].includes(s.status));
  // An activity can serve two areas; the steps keep the colour it has in the week.
  const used = new Map(slots.map((s) => [s.activity_id, s.domain]));
  const days = weekFrom(plan.week_start);
  return {
    title: t('sheet.title', { name: named('{CHILD}') }),
    subtitle: `${longDate(days[0]!)} – ${longDate(days[6]!)} · ${t('sheet.tick')}`,
    badge: activities.length && !activities.some((a) => a.sample) ? 'Noor' : t('sample.badge'),
    note: t('sheet.note'),
    tick: t('sheet.tick'),
    empty: t('sheet.empty'),
    legend: [...new Set(slots.map((s) => s.domain ?? ''))].filter(Boolean).map((d) => [d, t(`domain.${d}`)]),
    days: days.map((date) => ({
      label: dayLabel(date),
      rows: slots
        .filter((s) => s.date === date)
        .sort((a, b) => a.start.localeCompare(b.start))
        .map((s) => ({
          time: s.start,
          title: named(s.title),
          detail: s.activity_id
            ? `${t('common.minutes', { n: s.minutes })} · ${s.members.map(memberName).join(', ')}`
            : named(s.text),
          domain: s.domain ?? '',
          done: ['done', 'partly_done'].includes(s.status)
        }))
    })),
    guideTitle: t('sheet.how'),
    guide: activities
      .filter((a) => used.has(a.id))
      .map((a) => ({
        title: named(a.title),
        domain: used.get(a.id) ?? a.domain,
        lines: a.steps.map((x) => named(x)),
        good: [
          a.materials.length &&
            `${t('activity.materials')}: ${a.materials.map((m) => t(`material.${m}`)).join(', ')}`,
          `${t('activity.success')}: ${named(a.success)}`
        ]
          .filter(Boolean)
          .join(' · ')
      })),
    rtl: i18n.locale === 'ur'
  };
}

/** Returns a message when it did not work. */
export async function saveWeekSheet(plan: Plan): Promise<string | null> {
  const r = await rest<{ items: Activity[] }>('GET', `/content/activities?locale=${i18n.locale}`);
  try {
    await download(weekSheet(plan, r.data?.items ?? []), `Noor-${plan.week_start}.pdf`);
    return null;
  } catch {
    return t('error.generic');
  }
}
