/** The week as a coloured PDF file. Drawn on a canvas, because the browser is what shapes Nastaliq correctly on every
 * phone; each finished page goes into the file as a picture. Works offline and needs no library. */
export interface SheetRow {
  time: string;
  title: string;
  detail: string;
  domain: string;
  done: boolean;
}
export interface Sheet {
  title: string;
  subtitle: string;
  badge: string;
  note: string;
  tick: string;
  empty: string;
  legend: [domain: string, label: string][];
  days: { label: string; rows: SheetRow[] }[];
  guideTitle: string;
  guide: { title: string; domain: string; lines: string[]; good: string }[];
  rtl: boolean;
}

const W = 794, H = 1123, M = 40, SCALE = 2; // prettier-ignore
const FOOT = H - 46;
const INK = '#1b2540', MUTED = '#5b6785', BLUE = '#1e56c8', LINE = '#dfe6f3'; // prettier-ignore
/** Strong colour for the edge and a pale one behind dark text, the same areas as on the screens. */
const COLOUR: Record<string, [string, string]> = {
  ENG: ['#8e24aa', '#f6ebf9'],
  COM: ['#1e88e5', '#e7f3fd'],
  PLY: ['#f57c00', '#fff1e2'],
  DLS: ['#00897b', '#e2f4f2'],
  REG: ['#5c6bc0', '#eceef9'],
  RDG: ['#f9a825', '#fff6df'],
  OUT: ['#43a047', '#e9f6ea']
};
const colour = (d: string) => COLOUR[d] ?? [BLUE, '#eaf1fe'];

type Ctx = CanvasRenderingContext2D;
interface Pen {
  c: Ctx;
  box(x: number, y: number, w: number, h: number, fill: string, r?: number): void;
  /** Writes wrapped text that starts at the reading side and returns its height. */
  text(s: string, x: number, y: number, w: number, size: number, ink?: string, bold?: boolean): number;
}

export function wrap(s: string, width: number, measure: (s: string) => number): string[] {
  const out: string[] = [];
  let line = '';
  for (const word of s.split(/\s+/)) {
    const next = line ? `${line} ${word}` : word;
    if (line && measure(next) > width) {
      out.push(line);
      line = word;
    } else line = next;
  }
  return [...out, line];
}

function pen(c: Ctx, rtl: boolean): Pen {
  const tall = rtl ? 2.1 : 1.4; // Nastaliq letters need far more height
  return {
    c,
    box(x, y, w, h, fill, r = 0) {
      c.fillStyle = fill;
      c.beginPath();
      c.roundRect(rtl ? W - x - w : x, y, w, h, r);
      c.fill();
    },
    text(s, x, y, w, size, ink = INK, bold = false) {
      c.font = `${bold ? 700 : 400} ${size}px ${rtl ? "'Noto Nastaliq Urdu', " : ''}system-ui, 'Segoe UI', Roboto, sans-serif`;
      c.direction = rtl ? 'rtl' : 'ltr';
      c.textAlign = 'start';
      c.fillStyle = ink;
      const lines = wrap(s, w, (t) => c.measureText(t).width);
      lines.forEach((l, i) => c.fillText(l, rtl ? W - x : x, y + size * (tall * i + (rtl ? 1.35 : 1.05))));
      return lines.length * size * tall;
    }
  };
}

type Block = (p: Pen, y: number) => number;

function dayBlock(s: Sheet, day: Sheet['days'][number]): Block {
  return (p, y) => {
    const x = M + 104, w = W - M - x; // prettier-ignore
    let at = y;
    for (const r of day.rows) {
      const [strong, pale] = colour(r.domain);
      const write = () => {
        const h = p.text(r.title, x + 74, at + 7, w - 120, 15, INK, true);
        return h + p.text(r.detail, x + 74, at + 7 + h, w - 120, 11.5, MUTED) + 14;
      };
      const h = write(); // the first pass only measures; the colour then goes under the words
      p.box(x, at, w, h, pale, 8);
      p.box(x, at, 6, h, strong, 3);
      write();
      p.text(r.time, x + 18, at + 7, 60, 15, INK, true);
      p.c.strokeStyle = strong;
      p.c.lineWidth = 2;
      const side = s.rtl ? M + 14 : W - M - 34;
      p.c.beginPath();
      p.c.roundRect(side, at + h / 2 - 10, 20, 20, 5);
      p.c.stroke();
      if (r.done) {
        p.c.beginPath();
        p.c.moveTo(side + 4, at + h / 2);
        p.c.lineTo(side + 9, at + h / 2 + 5);
        p.c.lineTo(side + 17, at + h / 2 - 6);
        p.c.stroke();
      }
      at += h + 5;
    }
    if (!day.rows.length) at += p.text(s.empty, x + 18, at + 8, w - 30, 12, MUTED) + 16;
    const h = Math.max(at - y - 5, s.rtl ? 48 : 40);
    p.box(M, y, 94, h, BLUE, 8);
    p.text(day.label, M + 14, y + 9, 76, 15, '#ffffff', true);
    return h + 10;
  };
}

function guideBlock(g: Sheet['guide'][number], rtl: boolean): Block {
  return (p, y) => {
    const [strong, pale] = colour(g.domain);
    const write = () => {
      let at = y + 10;
      at += p.text(g.title, M + 20, at, W - 2 * M - 40, 16, INK, true) + 2;
      g.lines.forEach((l, i) => {
        p.text(`${i + 1}.`, M + 20, at, 20, 12.5, strong, true);
        at += p.text(l, M + 42, at, W - 2 * M - 64, 12.5) + 2;
      });
      at += p.text(g.good, M + 20, at + 3, W - 2 * M - 40, 12, MUTED) + 3;
      return at - y + (rtl ? 6 : 10);
    };
    const h = write();
    p.box(M, y, W - 2 * M, h, pale, 10);
    p.box(M, y, 6, h, strong, 3);
    write();
    return h + 10;
  };
}

function head(p: Pen, s: Sheet): number {
  p.box(0, 0, W, 96, BLUE);
  p.box(0, 96, W, 5, '#f5be2b');
  p.text(s.title, M, s.rtl ? 6 : 20, W - 2 * M - 110, s.rtl ? 24 : 27, '#ffffff', true);
  p.text(s.subtitle, M, s.rtl ? 54 : 60, W - 2 * M - 110, 13, '#ffffff');
  p.c.font = "700 26px system-ui, 'Segoe UI', sans-serif";
  p.c.direction = 'ltr';
  p.c.textAlign = s.rtl ? 'left' : 'right';
  p.c.fillText('Noor', s.rtl ? M : W - M, 56);
  let x = M, y = 114; // prettier-ignore
  for (const [d, label] of s.legend) {
    p.c.font = `400 12px ${s.rtl ? "'Noto Nastaliq Urdu', " : ''}system-ui, 'Segoe UI', sans-serif`;
    const w = p.c.measureText(label).width + 36;
    if (x + w > W - M) {
      x = M;
      y += s.rtl ? 28 : 20;
    }
    p.box(x, y + (s.rtl ? 7 : 3), 11, 11, colour(d)[0], 3);
    p.text(label, x + 17, y, w, 12);
    x += w;
  }
  return y + (s.rtl ? 36 : 28);
}

export async function pages(s: Sheet): Promise<HTMLCanvasElement[]> {
  if (s.rtl) await document.fonts.load("400 16px 'Noto Nastaliq Urdu'", 'ا');
  const out: HTMLCanvasElement[] = [];
  let p!: Pen;
  let y = 0;
  const page = () => {
    const el = document.createElement('canvas');
    el.width = W * SCALE;
    el.height = H * SCALE;
    const c = el.getContext('2d')!;
    c.scale(SCALE, SCALE);
    p = pen(c, s.rtl);
    p.box(0, 0, W, H, '#ffffff');
    out.push(el);
    y = M;
  };
  const put = (b: Block) => {
    const trial = document.createElement('canvas').getContext('2d')!;
    if (y + b(pen(trial, s.rtl), 0) - 10 > FOOT) page(); // the gap after a block may run into the foot
    y += b(p, y);
  };
  page();
  y = head(p, s);
  s.days.forEach((d) => put(dayBlock(s, d)));
  if (s.guide.length) {
    y += 8;
    s.guide.forEach((g, i) => {
      const block = guideBlock(g, s.rtl);
      // the heading stays with the first activity
      put(
        i
          ? block
          : (q, at) => {
              const h = q.text(s.guideTitle, M, at, W - 2 * M, 20, BLUE, true) + 8;
              return h + block(q, at + h);
            }
      );
    });
  }
  out.forEach((el, i) => {
    const q = pen(el.getContext('2d')!, s.rtl);
    q.box(M, H - 42, W - 2 * M, 1, LINE);
    q.text(`${s.badge} · ${s.note}`, M, H - (s.rtl ? 40 : 34), W - 2 * M - 50, s.rtl ? 9 : 10, MUTED);
    q.text(`\u2066${i + 1} / ${out.length}\u2069`, W - M - 34, H - (s.rtl ? 40 : 34), 40, 10, MUTED);
  });
  return out;
}

/** The smallest valid PDF around finished JPEG pages (A4, in points). */
export function pdf(images: { data: Uint8Array; width: number; height: number }[], title: string): Blob {
  const text = new TextEncoder();
  const parts: Uint8Array[] = [];
  const offsets: number[] = [];
  let size = 0;
  const add = (x: string | Uint8Array) => {
    const b = typeof x === 'string' ? text.encode(x) : x;
    parts.push(b);
    size += b.length;
  };
  const object = (body: string, data?: Uint8Array) => {
    offsets.push(size);
    add(`${offsets.length} 0 obj\n${body}\n`);
    if (data) {
      add('stream\n');
      add(data);
      add('\nendstream\n');
    }
    add('endobj\n');
  };
  const name = [...`\uFEFF${title}`]
    .flatMap((ch) => ch.split(''))
    .map((u) => u.charCodeAt(0).toString(16).padStart(4, '0'))
    .join('');
  add('%PDF-1.4\n');
  object('<< /Type /Catalog /Pages 2 0 R >>');
  object(
    `<< /Type /Pages /Count ${images.length} /Kids [${images.map((_, i) => `${4 + 3 * i} 0 R`).join(' ')}] >>`
  );
  object(`<< /Title <${name}> /Producer (Noor) >>`);
  images.forEach((im, i) => {
    const n = 4 + 3 * i;
    const draw = text.encode('q 595 0 0 842 0 0 cm /P Do Q');
    object(
      `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /XObject << /P ${n + 2} 0 R >> >> /Contents ${n + 1} 0 R >>`
    );
    object(`<< /Length ${draw.length} >>`, draw);
    object(
      `<< /Type /XObject /Subtype /Image /Width ${im.width} /Height ${im.height} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${im.data.length} >>`,
      im.data
    );
  });
  const start = size;
  add(`xref\n0 ${offsets.length + 1}\n0000000000 65535 f \n`);
  offsets.forEach((o) => add(`${String(o).padStart(10, '0')} 00000 n \n`));
  add(`trailer\n<< /Size ${offsets.length + 1} /Root 1 0 R /Info 3 0 R >>\nstartxref\n${start}\n%%EOF\n`);
  return new Blob(parts as BlobPart[], { type: 'application/pdf' });
}

export async function download(s: Sheet, file: string): Promise<void> {
  const images = await Promise.all(
    (await pages(s)).map(async (el) => {
      const jpeg = await new Promise<Blob | null>((ok) => el.toBlob(ok, 'image/jpeg', 0.92));
      if (!jpeg) throw new Error('no picture');
      return { data: new Uint8Array(await jpeg.arrayBuffer()), width: el.width, height: el.height };
    })
  );
  const url = URL.createObjectURL(pdf(images, s.title));
  const a = document.createElement('a');
  a.href = url;
  a.download = file;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
