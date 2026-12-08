import {LABELS, MODIFIERS} from './model.js';

const BLUE = '0.10 0.17 0.28';
const PALE = '0.85 0.91 0.98';
const INK = '0.08 0.22 0.40';

function escapePDF(value) {
  return String(value).normalize('NFKD').replace(/\p{M}/gu, '').replace(/[^ -~]/g, '-').replace(/[\\()]/g, c => '\\' + c);
}

export function referencePDF(pc, sections) {
  const streams = [];
  let commands, y;
  const text = (value, x, at, size = 10, bold = false, color = BLUE) =>
    commands.push(color + ' rg BT /' + (bold ? 'F2' : 'F1') + ` ${size} Tf 1 0 0 1 ${x} ${at} Tm (${escapePDF(value)}) Tj ET`);
  const rect = (x, at, width, height, color) => commands.push(`${color} rg ${x} ${at} ${width} ${height} re f`);

  function page() {
    commands = [];
    streams.push(commands);
    rect(0, 769, 595, 73, BLUE);
    text('BAZZITE COMPANION', 42, 805, 17, true, '1 1 1');
    text(pc.name + '  |  Saved configuration', 42, 785, 9, false, '0.73 0.85 0.99');
    text('Page ' + streams.length, 515, 785, 9, false, '0.73 0.85 0.99');
    y = 743;
  }
  function title(section, continued = false) {
    rect(42, y - 13, 511, 28, PALE);
    text(LABELS[section] + (continued ? ' (continued)' : ''), 52, y - 4, 12, true);
    y -= 41;
  }
  function glyph(kind, token, x, at) {
    rect(x, at - 7, 28, 21, '0.88 0.93 0.99');
    commands.push(INK + ' RG 1.45 w');
    const xx = n => x + 2 + n * 0.75;
    const yy = n => at + 13 - n * 0.625;
    const ops = pc.snapshot.glyphs[kind]?.[token] || [['t', token]];
    for (const [type, ...p] of ops) {
      const px = xx(p[0]), py = yy(p[1]);
      if (type === 't') text(p[0], x + 14 - String(p[0]).length * 2.1, at + 1, 7, true, INK);
      if (type === 'r') commands.push(`${px} ${yy(p[1] + p[3])} ${p[2] * 0.75} ${p[3] * 0.625} re S`);
      if (type === 'l') commands.push(`${px} ${py} m ${xx(p[2])} ${yy(p[3])} l S`);
      if (type === 'p') {
        const points = [];
        for (let i = 2; i < p.length; i += 2) points.push(`${xx(p[i])} ${yy(p[i + 1])} l`);
        commands.push(`${px} ${py} m ${points.join(' ')} h S`);
      }
      if (type === 'c') {
        const r = p[2] * 0.625, c = r * 0.55228475;
        commands.push(`${px + r} ${py} m ${px + r} ${py + c} ${px + c} ${py + r} ${px} ${py + r} c ` +
          `${px - c} ${py + r} ${px - r} ${py + c} ${px - r} ${py} c ` +
          `${px - r} ${py - c} ${px - c} ${py - r} ${px} ${py - r} c ` +
          `${px + c} ${py - r} ${px + r} ${py - c} ${px + r} ${py} c S`);
      }
    }
  }

  page();
  const active = new Set(pc.snapshot.catalog.selectable);
  for (const section of sections) {
    if (!Object.hasOwn(LABELS, section)) continue;
    if (y < 110) page();
    title(section);
    if (section === 'ssh') {
      for (const group of pc.snapshot.catalog.groups) {
        for (const action of group.entries) {
          const lines = [group.title + ' / ' + action.name, action.command, action.input, action.shortCommand]
            .filter(Boolean).flatMap(line => line.match(/.{1,86}/gu) || []).slice(0, 36);
          if (y - lines.length * 12 < 55) { page(); title(section, true); }
          for (const [i, line] of lines.entries()) { text(line, 54, y, i ? 8 : 9, i === 0); y -= 12; }
          y -= 8;
        }
      }
    } else {
      const keyboard = section === 'keyboard';
      const rows = Object.values(keyboard ? pc.draft.keyboard : pc.draft.controllers[section])
        .filter(row => row.enabled !== false && active.has(row.action));
      if (!rows.length) { text('No shortcuts assigned', 52, y); y -= 25; }
      for (const [i, row] of rows.entries()) {
        if (y < 65) { page(); title(section, true); }
        if (i % 2 === 0) rect(42, y - 10, 511, 21, '0.967 0.976 0.992');
        if (keyboard) text([...MODIFIERS.filter(m => row.modifiers.includes(m)), row.key].join(' + '), 52, y - 3, 10, true);
        else row.buttons.forEach((token, index) => {
          if (index) text('+', 91 + (index - 1) * 46, y - 3, 9, true);
          glyph(section, token, 53 + index * 46, y - 3);
        });
        text((row.name || row.action).slice(0, 42), 245, y - 3);
        if (!keyboard) text((row.hold_ms / 1000).toFixed(2) + 's', 517, y - 3, 9);
        y -= 23;
      }
    }
    y -= 12;
  }

  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', '', '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>'];
  const pages = [];
  for (const lines of streams) {
    const data = lines.join('\n') + '\n';
    const contents = objects.push(`<< /Length ${data.length} >>\nstream\n${data}endstream`);
    pages.push(objects.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents ${contents} 0 R >>`));
  }
  objects[1] = '<< /Type /Pages /Count ' + pages.length + ' /Kids [' + pages.map(p => p + ' 0 R').join(' ') + '] >>';
  let pdf = '%PDF-1.4\n';
  const offsets = objects.map((item, index) => {
    const offset = pdf.length;
    pdf += `${index + 1} 0 obj\n${item}\nendobj\n`;
    return offset;
  });
  const xref = pdf.length;
  pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  pdf += offsets.map(offset => String(offset).padStart(10, '0') + ' 00000 n \n').join('');
  return pdf + `trailer << /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
}
