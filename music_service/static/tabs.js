const timestamp = /^\s*\[(\d{1,3}):([0-5]\d)(?:\.(\d{1,3}))?\]\s*$/;

export function parseTabs(text) {
  const sections = [];
  let section = { time: null, lines: [] };
  for (const line of text.split(/\r?\n/)) {
    const marker = line.match(timestamp);
    if (marker) {
      if (section.lines.some(line => line.trim()) || section.time !== null) {
        sections.push({ time: section.time, text: section.lines.join("\n") });
      }
      const [, minutes, seconds, fraction = "0"] = marker;
      section = {
        time: Number(minutes) * 60 + Number(seconds) + Number(fraction.padEnd(3, "0")) / 1000,
        lines: [],
      };
    } else {
      section.lines.push(line);
    }
  }
  if (section.lines.some(line => line.trim()) || section.time !== null) {
    sections.push({ time: section.time, text: section.lines.join("\n") });
  }
  return sections;
}

export function formatTime(seconds) {
  const millis = Math.max(0, Math.round(seconds * 1000));
  const minutes = Math.floor(millis / 60000);
  const rest = millis % 60000;
  return String(minutes).padStart(2, "0") + ":" + String(Math.floor(rest / 1000)).padStart(2, "0") +
    "." + String(rest % 1000).padStart(3, "0");
}

export function activeSection(sections, time) {
  let index = -1;
  let latest = -1;
  sections.forEach((section, i) => {
    if (section.time !== null && section.time <= time && section.time >= latest) {
      latest = section.time;
      index = i;
    }
  });
  return index;
}
