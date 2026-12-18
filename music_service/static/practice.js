import { parseTabs, formatTime, activeSection } from "./tabs.js";

const input = document.getElementById("bass-tab");
const preview = document.getElementById("tab-preview");
const player = document.getElementById("song-player");
const speed = document.getElementById("playback-speed");
let sections = [];
let cards = [];
let previous = -1;

function updateActive() {
  const index = player ? activeSection(sections, player.currentTime) : -1;
  if (index === previous) return;
  if (previous >= 0) cards[previous]?.classList.remove("active-tab");
  previous = index;
  if (index < 0) return;
  const card = cards[index];
  card.classList.add("active-tab");
  preview.scrollTo({ top: card.offsetTop - 8, behavior: "smooth" });
}

function render() {
  sections = parseTabs(input.value);
  preview.replaceChildren();
  cards = sections.map(section => {
    const card = document.createElement("div");
    card.className = "tab-section";
    if (section.time !== null) {
      const seek = document.createElement("button");
      seek.type = "button";
      seek.className = "timestamp";
      seek.textContent = formatTime(section.time);
      seek.disabled = !player;
      seek.addEventListener("click", () => { player.currentTime = section.time; });
      card.append(seek);
    }
    const tab = document.createElement("pre");
    tab.textContent = section.text;
    card.append(tab);
    preview.append(card);
    return card;
  });
  if (!cards.length) {
    const message = document.createElement("p");
    message.textContent = "Add a bass tab to preview it here.";
    preview.append(message);
  }
  previous = -1;
  updateActive();
}

input.addEventListener("input", render);
if (player) {
  player.addEventListener("timeupdate", updateActive);
  player.addEventListener("seeked", updateActive);
  speed.addEventListener("change", () => { player.playbackRate = Number(speed.value); });
  document.getElementById("insert-time").addEventListener("click", () => {
    const marker = "\n[" + formatTime(player.currentTime) + "]\n";
    input.setRangeText(marker, input.selectionStart, input.selectionEnd, "end");
    input.focus();
    render();
  });
}
for (const form of document.querySelectorAll("form[data-confirm]")) {
  form.addEventListener("submit", event => {
    if (!window.confirm(form.dataset.confirm)) event.preventDefault();
  });
}
render();
