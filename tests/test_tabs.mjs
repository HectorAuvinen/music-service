import { test } from "node:test";
import assert from "node:assert/strict";
import { parseTabs, activeSection, formatTime } from "../music_service/static/tabs.js";

test("untimed ASCII tabs remain visible", () => {
  assert.deepEqual(parseTabs("E|--2--|"), [{ time: null, text: "E|--2--|" }]);
});
test("timestamps parse and seek to the latest block", () => {
  const tabs = parseTabs("[00:00.000]\nE|--2--|\n[00:08.500]\nE|--3--|");
  assert.deepEqual(tabs.map(tab => tab.time), [0, 8.5]);
  assert.equal(activeSection(tabs, 8.49), 0);
  assert.equal(activeSection(tabs, 8.5), 1);
  assert.equal(activeSection(tabs, 60), 1);
});
test("format timestamps including rounding over a minute", () => {
  assert.equal(formatTime(59.9998), "01:00.000");
  assert.equal(formatTime(125.1), "02:05.100");
});
