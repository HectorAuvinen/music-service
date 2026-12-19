import {TUNINGS, defaultScore, barSteps, totalSteps, timeAt, stepAt, stepSeconds, frequency, noteAt, placeNote, clearNote, importAscii} from "./score.js";

const $ = id => document.getElementById(id);
const clone = value => JSON.parse(JSON.stringify(value));
const saved = JSON.parse($("score-data").textContent);
let score = saved || defaultScore();
const grid = $("score-grid"), player = $("song-player"), scroll = $("score-scroll");
const fields = {bpm: $("score-bpm"), beats_per_bar: $("score-beats"), steps_per_beat: $("score-subdivision"), bars: $("score-bars"), offset_seconds: $("score-offset")};
const history = [];
let dirty = false, selected = {string: 0, step: 0}, page = 0, active = -1;
let digits = "", lastDigit = 0, lastDigitCell = "", resumeStep = null;
let audioContext, voices = new Set(), running = false, frame = 0, startTime = 0, startClock = 0, lastSound = -1, loopStart = 0;
const pageSize = 2;
const pageFor = step => Math.floor(step / barSteps(score) / pageSize);
const source = () => $("play-source").value;
const rate = () => Number($("playback-speed").value);
const current = () => source() === "audio" && player ? player.currentTime : running ? startTime + (performance.now() - startClock) / 1000 * rate() : startTime;

function snapshot() {
  history.push(clone(score));
  if (history.length > 50) history.shift();
}
function changed() {
  dirty = true;
  $("save-status").textContent = "Unsaved changes";
  $("undo-note").disabled = !history.length;
}
function resetDigits() { digits = ""; lastDigitCell = ""; }
function stopVoices() {
  for (const voice of voices) { try { voice.stop(); } catch {} }
  voices.clear();
}
function sound(note, length) {
  if (!audioContext || audioContext.state !== "running" || note.fret === "x") return;
  const now = audioContext.currentTime;
  const osc = audioContext.createOscillator(), gain = audioContext.createGain(), filter = audioContext.createBiquadFilter();
  osc.type = "triangle"; osc.frequency.value = frequency(score.tuning[note.string], note.fret);
  filter.type = "lowpass"; filter.frequency.value = 1400;
  gain.gain.setValueAtTime(.0001, now);
  gain.gain.exponentialRampToValueAtTime(.14, now + .012);
  gain.gain.exponentialRampToValueAtTime(.0001, now + Math.max(.05, length));
  osc.connect(filter).connect(gain).connect(audioContext.destination);
  voices.add(osc);
  osc.onended = () => { voices.delete(osc); osc.disconnect(); gain.disconnect(); filter.disconnect(); };
  osc.start(now); osc.stop(now + Math.max(.05, length) + .015);
}
async function enableSound() {
  const Audio = window.AudioContext || window.webkitAudioContext;
  if (!Audio) return;
  audioContext ||= new Audio();
  if (audioContext.state === "suspended") await audioContext.resume();
}
function syncFields() {
  for (const [key, element] of Object.entries(fields)) element.value = score[key];
  $("string-count").value = score.tuning.length;
  $("jump-bar").max = score.bars;
  const tuning = $("tuning-row");
  tuning.replaceChildren();
  score.tuning.forEach((pitch, string) => {
    const label = document.createElement("label"), input = document.createElement("input");
    label.append("String " + (string+1), input);
    input.value = pitch; input.maxLength = 3; input.setAttribute("aria-label", "Tuning for string " + (string+1));
    input.addEventListener("change", () => {
      const value = input.value.trim().replace(/^[a-g]/, m => m.toUpperCase());
      if (!/^[A-G][#b]?[0-4]$/.test(value)) { input.value = score.tuning[string]; alert("Enter a note and octave, e.g. E1 or Bb0."); return; }
      pause(); snapshot(); score.tuning[string] = value; input.value = value; changed(); render();
    });
    tuning.append(label);
  });
  const length = $("note-length"), previous = Number(length.value) || 1;
  length.replaceChildren();
  for (const [name, value] of [["1 subdivision",1],["2 subdivisions",2],["1 beat",score.steps_per_beat],["2 beats",2*score.steps_per_beat],["1 bar",barSteps(score)]]) {
    if ([...length.options].some(o => Number(o.value) === value)) continue;
    length.add(new Option(name,value));
  }
  length.value = [...length.options].some(o => Number(o.value) === previous) ? previous : 1;
}
function updateCursor() {
  grid.querySelectorAll(".chosen").forEach(el => el.classList.remove("chosen"));
  grid.querySelector(`[data-string="${selected.string}"][data-step="${selected.step}"]`)?.classList.add("chosen");
  $("cursor-label").textContent = `${score.tuning[selected.string]} · bar ${Math.floor(selected.step/barSteps(score))+1} · beat ${(Math.floor(selected.step/score.steps_per_beat)%score.beats_per_bar)+1}`;
}
function highlight(step) {
  active = step;
  grid.querySelectorAll(".playing").forEach(el => el.classList.remove("playing"));
  if (step < 0) return;
  const cells = grid.querySelectorAll(`[data-step="${step}"]`);
  cells.forEach(el => el.classList.add("playing"));
  const head = cells[0];
  if (head) {
    const bounds = head.getBoundingClientRect(), viewport = scroll.getBoundingClientRect();
    if (bounds.right > viewport.right || bounds.left < viewport.left + 60) scroll.scrollLeft += bounds.left - viewport.left - 100;
  }
}
function render(focus = false) {
  const first = page * pageSize * barSteps(score);
  const end = Math.min(totalSteps(score), first + pageSize * barSteps(score));
  grid.style.setProperty("--columns", end-first);
  grid.replaceChildren();
  const notes = new Map();
  for (const n of score.notes) if (n.step < end && n.step+n.duration > first) {
    for(let i=Math.max(first,n.step);i<Math.min(end,n.step+n.duration);i++) notes.set(n.string+":"+i,n);
  }
  for (let string = -1; string < score.tuning.length; string++) {
    const label = document.createElement("div");
    label.className = "string-name"; label.textContent = string < 0 ? "BAR" : score.tuning[string];
    grid.append(label);
    for(let step=first;step<end;step++){
      const button = document.createElement("button");
      button.type="button"; button.dataset.step=step;
      button.className = string < 0 ? "beat" : "tab-cell";
      if (step % barSteps(score) === 0) button.classList.add("bar-start");
      else if(step % score.steps_per_beat === 0) button.classList.add("beat-start");
      if (string < 0) {
        button.textContent = step%barSteps(score) === 0 ? `#${step/barSteps(score)+1}` : step%score.steps_per_beat===0 ? (Math.floor(step/score.steps_per_beat)%score.beats_per_bar)+1 : "·";
        button.setAttribute("aria-label", "Seek to subdivision " + (step+1));
        button.addEventListener("click", () => { select(selected.string, step); seek(step); });
      } else {
        button.dataset.string=string;
        const note=notes.get(string+":"+step), span=document.createElement("span");
        span.textContent=note ? (note.step===step ? note.fret : "—") : "";
        if(note && note.step!==step) button.classList.add("sustain");
        button.append(span);
        button.tabIndex = string===selected.string && step===selected.step ? 0 : -1;
        button.setAttribute("aria-label", `${score.tuning[string]}, subdivision ${step+1}, ${note ? note.fret : "empty"}`);
        button.addEventListener("click", () => select(string,step,true));
        button.addEventListener("keydown", handleKey);
      }
      grid.append(button);
    }
  }
  $("bar-label").textContent = `Bars ${first/barSteps(score)+1}–${end/barSteps(score)} of ${score.bars}`;
  $("jump-bar").value = Math.floor(selected.step/barSteps(score))+1;
  $("prev-bar").disabled = page===0;
  $("next-bar").disabled = end===totalSteps(score);
  $("add-bar").disabled = score.bars>=256 || totalSteps(score)+barSteps(score)>4096;
  updateCursor(); highlight(active);
  if(focus) {
    const cell=grid.querySelector(`[data-string="${selected.string}"][data-step="${selected.step}"]`);
    cell?.focus({preventScroll:true});
    if(cell) {
      const bounds=cell.getBoundingClientRect(), viewport=scroll.getBoundingClientRect();
      if(bounds.right>viewport.right || bounds.left<viewport.left+60)scroll.scrollLeft+=bounds.left-viewport.left-100;
    }
  }
}
function select(string, step, focus=false) {
  resetDigits();resumeStep=null;
  selected={string:Math.max(0,Math.min(score.tuning.length-1,string)),step:Math.max(0,Math.min(totalSteps(score)-1,step))};
  page=pageFor(selected.step); render(focus);
}
function inputFret(fret) {
  pause(); snapshot();
  placeNote(score,selected.string,selected.step,fret,Number($("note-length").value));
  changed(); render(true);
  if ($("play-tones").checked || source()==="score") {
    const note=noteAt(score,selected.string,selected.step);
    enableSound().then(()=>{stopVoices();sound(note,.2);}).catch(()=>{});
  }
}
function erase() { pause(); snapshot(); clearNote(score,selected.string,selected.step); changed(); render(true); }
function handleKey(event) {
  const key=event.key;
  if (/^\d$/.test(key) && !event.ctrlKey && !event.metaKey) {
    const cell=selected.string+":"+selected.step;
    digits=cell===lastDigitCell && performance.now()-lastDigit<700 ? digits+key : key;
    if(Number(digits)>24 || digits.length>2) digits=key;
    lastDigit=performance.now(); lastDigitCell=cell; inputFret(Number(digits));
  } else if (key==="x" || key==="X") { resetDigits(); inputFret("x"); }
  else if (key==="Delete" || key==="Backspace") { resetDigits(); erase(); }
  else if (key==="ArrowRight" || key==="Enter") select(selected.string,selected.step+1,true);
  else if (key==="ArrowLeft") select(selected.string,selected.step-1,true);
  else if (key==="ArrowUp") select(selected.string-1,selected.step,true);
  else if (key==="ArrowDown") select(selected.string+1,selected.step,true);
  else return;
  event.preventDefault();
}
function configure(key, value) {
  const next=clone(score); next[key]=value;
  if(key==="steps_per_beat") {
    const ratio=value/score.steps_per_beat;
    if(next.notes.some(n=>!Number.isInteger(n.step*ratio)||!Number.isInteger(n.duration*ratio))) {
      alert("This grid is too coarse for existing notes."); syncFields(); return;
    }
    next.notes=next.notes.map(n=>({...n,step:n.step*ratio,duration:n.duration*ratio}));
  }
  if(totalSteps(next)>4096) { alert("Maximum 4096 subdivisions."); syncFields(); return; }
  const clipped=next.notes.some(n=>n.string>=next.tuning.length || n.step+n.duration>totalSteps(next));
  if(clipped && !confirm("This removes or shortens notes outside the new grid. Continue?")) {syncFields();return;}
  next.notes=next.notes.filter(n=>n.string<next.tuning.length && n.step<totalSteps(next)).map(n=>({...n,duration:Math.min(n.duration,totalSteps(next)-n.step)}));
  pause(); snapshot(); score=next; changed(); syncFields(); select(selected.string,selected.step);
}
for (const [key, element] of Object.entries(fields)) element.addEventListener("change",()=>{
  if (!element.checkValidity() || element.value==="") {syncFields();return;}
  configure(key,Number(element.value));
});
$("string-count").addEventListener("change",()=>{
  const count=Number($("string-count").value);
  if (score.notes.length && !confirm("Change string count and reset tuning? Notes on removed strings will be lost.")) {syncFields();return;}
  // preserve the pitch of existing strings when adding/removing the high C string
  if(score.tuning.length===6 && count<6) {
    pause();snapshot();score.notes=score.notes.filter(n=>n.string>0 && n.string<=count).map(n=>({...n,string:n.string-1}));score.tuning=[...TUNINGS[count]];
  } else if(count===6 && score.tuning.length<6) {
    pause();snapshot();score.notes=score.notes.map(n=>({...n,string:n.string+1}));score.tuning=[...TUNINGS[count]];
  } else {pause();snapshot();score.tuning=[...TUNINGS[count]];score.notes=score.notes.filter(n=>n.string<count);}
  changed();syncFields();select(0,selected.step);
});
$("set-offset")?.addEventListener("click",()=>configure("offset_seconds",Math.min(600, Math.round(player.currentTime*100)/100)));
$("prev-bar").addEventListener("click",()=>select(selected.string,(page-1)*pageSize*barSteps(score)));
$("next-bar").addEventListener("click",()=>select(selected.string,(page+1)*pageSize*barSteps(score)));
$("jump-bar").addEventListener("change",()=>select(selected.string,(Math.max(1,Number($("jump-bar").value)||1)-1)*barSteps(score)));
$("add-bar").addEventListener("click",()=>{const old=totalSteps(score);configure("bars",score.bars+1);select(selected.string,old);});
$("undo-note").addEventListener("click",()=>{if(!history.length)return;pause();score=history.pop();changed();syncFields();select(selected.string,selected.step);});
for (const fret of [...Array.from({length:25},(_,i)=>i),"x","Clear"]) {
  const button=document.createElement("button");button.type="button";button.textContent=fret;
  button.addEventListener("click",()=>{resetDigits();fret==="Clear"?erase():inputFret(fret);});
  $("fret-buttons").append(button);
}
$("import-tab").addEventListener("click",()=>{
  try {
    const imported=importAscii($("bass-tab").value,score);
    if(score.notes.length && !confirm("Replace the current grid with the imported tab?"))return;
    pause();snapshot();score=imported;changed();syncFields();select(0,0);
    $("save-status").textContent="Imported · check timing before saving";
  } catch(error) {alert(error.message);}
});
$("legacy-form").addEventListener("submit",event=>{
  if(saved && !confirm("Saving changed plain text replaces the visual score. Continue?"))event.preventDefault();
});
$("score-form").addEventListener("submit",event=>{
  if(!saved && $("bass-tab").defaultValue.trim() && !confirm("Save visual tab in place of the previous plain-text tab?")){event.preventDefault();return;}
  $("score-json").value=JSON.stringify(score);dirty=false;
});
window.addEventListener("beforeunload",event=>{if(dirty){event.preventDefault();event.returnValue="";}});
function clock(time) {return `${Math.floor(time/60)}:${String(Math.floor(time%60)).padStart(2,"0")}`;}
function seek(step) {
  const time=timeAt(score,step);
  if(source()==="audio" && player) player.currentTime=Math.min(time,Number.isFinite(player.duration)?player.duration:time);
  startTime=time;startClock=performance.now();lastSound=-1;stopVoices();highlight(step);
}
function pause() {
  startTime=current();startClock=performance.now();running=false;cancelAnimationFrame(frame);
  if(player && !player.paused)player.pause();
  stopVoices();lastSound=-1;$("score-play").textContent="▶ Play";
}
async function play() {
  if(running){resumeStep=active>=0?active:selected.step;pause();return;}
  try {await enableSound();} catch {}
  loopStart=Math.floor(selected.step/barSteps(score))*barSteps(score);
  seek($("loop-bar").checked?loopStart:(resumeStep??selected.step));resumeStep=null;
  if(source()==="audio" && player){
    player.playbackRate=rate();
    try {await player.play();}catch {return;}
  }
  if(!running){running=true;startClock=performance.now();$("score-play").textContent="Ⅱ Pause";frame=requestAnimationFrame(tick);}
}
function tick() {
  if(!running)return;
  let time=current();
  if($("loop-bar").checked && time>=timeAt(score,loopStart+barSteps(score))){seek(loopStart);time=current();}
  else if(time>=timeAt(score,totalSteps(score))){pause();resumeStep=null;highlight(-1);return;}
  const step=stepAt(score,time);
  $("score-clock").textContent=clock(time);
  if(step!==active){
    if(step>=0 && pageFor(step)!==page){page=pageFor(step);render();}
    highlight(step);
  }
  if(step>=0 && step!==lastSound){
    lastSound=step;
    if(source()==="score" || $("play-tones").checked) {
      for(const note of score.notes.filter(n=>n.step===step))sound(note,note.duration*stepSeconds(score)/rate());
    }
  }
  frame=requestAnimationFrame(tick);
}
$("score-play").addEventListener("click",play);
$("score-stop").addEventListener("click",()=>{pause();select(selected.string,0);seek(0);highlight(-1);});
$("play-source").addEventListener("change",()=>{pause();seek(selected.step);});
$("play-tones").addEventListener("change",()=>{if($("play-tones").checked)enableSound().catch(()=>{});else stopVoices();});
$("playback-speed").addEventListener("change",()=>{if(source()==="score"&&running){pause();seek(active>=0?active:selected.step);}if(player)player.playbackRate=rate();});
if(player){
  player.addEventListener("play",()=>{if(source()!=="audio"){pause();$("play-source").value="audio";player.play().catch(()=>{});return;}if(!running){running=true;loopStart=Math.max(0,Math.floor(stepAt(score,player.currentTime)/barSteps(score))*barSteps(score));$("score-play").textContent="Ⅱ Pause";frame=requestAnimationFrame(tick);}});
  player.addEventListener("pause",()=>{if(source()==="audio"){running=false;cancelAnimationFrame(frame);stopVoices();$("score-play").textContent="▶ Play";}});
  player.addEventListener("seeked",()=>{if(source()==="audio"){lastSound=-1;stopVoices();const step=stepAt(score,player.currentTime);if(step>=0){page=pageFor(step);render();}highlight(step);}});
}
if(!player)$("play-tones").checked=true;
syncFields();render();$("undo-note").disabled=true;
