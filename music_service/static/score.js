// Pure score operations. Strings run from highest to lowest, like printed tabs.
export const TUNINGS = {4: ["G2", "D2", "A1", "E1"], 5: ["G2", "D2", "A1", "E1", "B0"], 6: ["C3", "G2", "D2", "A1", "E1", "B0"]};
export const defaultScore = () => ({version: 1, tuning: [...TUNINGS[4]], bpm: 120, beats_per_bar: 4, steps_per_beat: 4, bars: 4, offset_seconds: 0, notes: []});
export const barSteps = s => s.beats_per_bar * s.steps_per_beat;
export const totalSteps = s => s.bars * barSteps(s);
export const stepSeconds = s => 60 / s.bpm / s.steps_per_beat;
export const timeAt = (s, step) => s.offset_seconds + step * stepSeconds(s);
export function stepAt(s, time) {
  const step = Math.floor((time - s.offset_seconds) / stepSeconds(s) + 1e-8);
  return step >= 0 && step < totalSteps(s) ? step : -1;
}
export function frequency(pitch, fret) {
  const [, name, accidental, octave] = /^([A-G])([#b]?)([0-4])$/.exec(pitch);
  const semitone = {C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11}[name] + (accidental === "#" ? 1 : accidental === "b" ? -1 : 0);
  return 440 * 2 ** (((Number(octave) + 1) * 12 + semitone + fret - 69) / 12);
}
export function noteAt(s, string, step) {
  return s.notes.find(n => n.string === string && n.step <= step && n.step + n.duration > step);
}
export function placeNote(s, string, step, fret, duration = 1) {
  if (!Number.isInteger(step) || step < 0 || step >= totalSteps(s) || string < 0 || string >= s.tuning.length ||
      !(fret === "x" || Number.isInteger(fret) && fret >= 0 && fret <= 24)) return;
  const next = s.notes.filter(n => n.string === string && n.step > step).reduce((end, n) => Math.min(end, n.step), totalSteps(s));
  s.notes = s.notes.filter(n => n.string !== string || n.step !== step);
  for (const n of s.notes) {
    if (n.string === string && n.step < step && n.step + n.duration > step) n.duration = step - n.step;
  }
  s.notes.push({string, step, fret, duration: Math.max(1, Math.min(duration, next - step))});
}
export function clearNote(s, string, step) {
  const note = noteAt(s, string, step);
  s.notes = s.notes.filter(n => n !== note);
}
export function importAscii(text, template) {
  // Common aligned ASCII tabs. Characters are grid slots, not inferred rhythm.
  const groups = [];
  let rows = [];
  const finish = () => { if (rows.length) groups.push(rows); rows = []; };
  for (const line of text.split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Ga-g][#b]?[0-4]?)\s*\|([\d xX~|\-]+)\|\s*$/);
    if (!m) {
      if (/^\s*[A-Ga-g][#b]?[0-4]?\s*\|/.test(line)) throw Error("Unsupported tab notation. Use frets, dashes, bar lines or x.");
      finish(); continue;
    }
    rows.push({pitch: m[1][0].toUpperCase()+m[1].slice(1), content: m[2]});
    if (rows.length === template.tuning.length) finish();
  }
  finish();
  if (!groups.length || groups.some(g => g.length !== template.tuning.length)) throw Error("Expected complete blocks of aligned strings matching your selected tuning.");
  const s = {...template, notes: []};
  let cursor = 0;
  for (const group of groups) {
    if (group.some((row, i) => row.pitch.replace(/[0-4]$/, "") !== template.tuning[i].replace(/[0-4]$/, ""))) throw Error("Tab string labels do not match your tuning.");
    const lines = group.map(row => row.content.replaceAll("|", ""));
    if (lines.some(l => l.length !== lines[0].length)) throw Error("All strings in a block must be aligned.");
    for (let string = 0; string < lines.length; string++) {
      for (const m of lines[string].matchAll(/\d+|[xX]/g)) {
        const fret = m[0].toLowerCase() === "x" ? "x" : Number(m[0]);
        if (typeof fret === "number" && fret > 24) throw Error("Fret must be between 0 and 24.");
        s.notes.push({step: cursor + m.index, string, fret, duration: 1});
      }
    }
    cursor += lines[0].length;
  }
  s.bars = Math.max(1, Math.ceil(cursor / barSteps(s)));
  if (s.bars > 256 || totalSteps(s) > 4096) throw Error("Imported tab is too long.");
  return s;
}
