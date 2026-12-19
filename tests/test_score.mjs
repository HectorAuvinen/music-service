import test from "node:test";
import assert from "node:assert/strict";
import {defaultScore, totalSteps, timeAt, stepAt, frequency, placeNote, clearNote, noteAt, importAscii} from "../music_service/static/score.js";

test("timing follows tempo, subdivision, and audio offset", () => {
  const score = {...defaultScore(), bpm: 120, offset_seconds: 1.5};
  assert.equal(totalSteps(score),64);
  assert.equal(timeAt(score,4),2);
  assert.equal(stepAt(score,2),4);
  assert.equal(stepAt(score,1.49),-1);
  assert.equal(stepAt(score,timeAt(score,64)),-1);
});

test("notes obey frets and grid, shorten held notes without overlapping",()=>{
  const score=defaultScore();
  placeNote(score,0,0,12,8);
  placeNote(score,0,3,7,2);
  placeNote(score,0,1,25);
  placeNote(score,0,64,3);
  assert.equal(score.notes.length,2);
  assert.equal(noteAt(score,0,2).fret,12);
  assert.equal(noteAt(score,0,3).fret,7);
  assert.equal(score.notes[0].duration,3);
  clearNote(score,0,4);
  assert.equal(score.notes.length,1);
});

test("bass pitch uses scientific note and octave",()=>{
  assert.equal(frequency("A4",0),440);
  assert.ok(Math.abs(frequency("E1",0)-41.203)<.01);
  assert.equal(frequency("Bb1",0),frequency("A#1",0));
});

test("import aligned fret numbers and mutes, reject unsupported or mismatched strings",()=>{
  const text="G|--12--|\nD|------|\nA|x-----|\nE|----3-|";
  const score=importAscii(text,defaultScore());
  assert.equal(noteAt(score,0,2).fret,12);
  assert.equal(noteAt(score,2,0).fret,"x");
  assert.equal(noteAt(score,3,4).fret,3);
  assert.throws(()=>importAscii(text.replace("12","h2"),defaultScore()));
  assert.throws(()=>importAscii(text.replace("G|","B|"),defaultScore()));
});
