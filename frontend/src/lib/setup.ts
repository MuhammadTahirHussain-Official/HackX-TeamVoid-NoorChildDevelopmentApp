/** First-time setup of a family: one path from the child's name to the first plan, resumable and with a way back. */
import { api } from '$lib/api/client';
import { household } from '$lib/stores/household.svelte';

/** Pages of the child part and the questions on each. Everything else can wait; it stays on "My child". */
export const SETUP: Record<string, string[]> = {
  A: ['A.home_languages', 'A.main_language'],
  B: ['B.wake_time', 'B.bed_time'],
  C: ['C.no_triggers'],
  D: ['D.communication_level'],
  L: ['L.interests', 'L.top_concerns'],
  M: ['M.materials']
};
/** The child's name first and the parent's own day last. */
export const SETUP_TOTAL = Object.keys(SETUP).length + 2;
export const sectionPath = (id: string) => `/child/intake?setup&section=${id}`;

const DONE = 'nour.setup_done';

/** Where a parent has to go on, or null when nothing is open (or it cannot be known, e.g. offline). */
export async function nextSetupStep(): Promise<string | null> {
  const hid = household.current?.id;
  if (!hid || !household.isGuardian) return null;
  try {
    if (localStorage.getItem(DONE) === hid) return null;
    const path = { hid };
    const consents = (await api.GET('/api/v1/households/{hid}/consents', { params: { path } })).data;
    if (!consents) return null;
    if (consents.some((c) => c.required && c.granted !== true)) return '/onboarding';
    const kids = (await api.GET('/api/v1/households/{hid}/children', { params: { path } })).data;
    if (!kids) return null;
    const child = kids[0];
    if (!child) {
      const asked = consents.some((c) => c.consent_type === 'district_insights' && c.granted !== null);
      return asked ? '/child?setup' : '/onboarding';
    }
    if (child.status !== 'active') return null;
    const params = { path: { cid: child.id } };
    const [intake, profile] = await Promise.all([
      api.GET('/api/v1/children/{cid}/intake', { params }),
      api.GET('/api/v1/children/{cid}/profile', { params })
    ]);
    if (!intake.data || !profile.data) return null;
    const open = Object.keys(SETUP).find((s) => intake.data.missing.some((m) => m.section === s));
    if (open) return sectionPath(open);
    if (!intake.data.submitted) return sectionPath('M');
    if (!profile.data.routine_ready) return '/routines?next=plan';
    localStorage.setItem(DONE, hid);
  } catch {
    /* offline or storage switched off: open the app as usual */
  }
  return null;
}
