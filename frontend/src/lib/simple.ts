/** Simple view is the start page for helpers until they choose the full one (§17.1). */
export function simpleView(on?: boolean): boolean {
  if (on !== undefined) localStorage.setItem('nour.simple', on ? 'on' : 'off');
  return localStorage.getItem('nour.simple') !== 'off';
}
