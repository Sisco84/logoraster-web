'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { moveDuration, positionAt } = require('../web/playback-core.js');

test('interpolates XYZ linearly inside a move', () => {
  const move = { start: [0, 10, 2], end: [20, 30, -2], code: 1, feed: 1200 };
  const duration = moveDuration(move);
  const sample = positionAt(move, duration * 0.5);
  assert.equal(sample.progress, 0.5);
  assert.deepEqual(sample.position, [10, 20, 0]);
  assert.equal(sample.duration, duration);
});

test('clamps positions before the start and after the end', () => {
  const move = { start: [1, 2, 3], end: [5, 6, 7], code: 1, feed: 600 };
  assert.deepEqual(positionAt(move, -5).position, [1, 2, 3]);
  assert.deepEqual(positionAt(move, 100).position, [5, 6, 7]);
});

test('uses rapid feed for G0 and the declared modal feed for G1', () => {
  const rapid = { start: [0, 0, 0], end: [0, 0, 5], code: 0, feed: 100 };
  const cut = { start: [0, 0, 0], end: [0, 0, 5], code: 1, feed: 600 };
  assert.equal(moveDuration(rapid), 0.06);
  assert.equal(moveDuration(cut), 0.5);
});

test('falls back to the nominal feed and minimum duration for degenerate moves', () => {
  const noFeed = { start: [0, 0, 0], end: [3, 0, 0], code: 1 };
  const still = { start: [0, 0, 0], end: [0, 0, 0], code: 1, feed: 0 };
  assert.equal(moveDuration(noFeed), 0.06);
  assert.equal(moveDuration(still), 0.018);
});


test('G4 dwell consumes its declared seconds without moving the tool', () => {
  const dwell = { start: [12, -3, 5], end: [12, -3, 5], code: 4, dwell_seconds: 2.5 };
  assert.equal(moveDuration(dwell), 2.5);
  const sample = positionAt(dwell, 1.25);
  assert.equal(sample.progress, 0.5);
  assert.deepEqual(sample.position, [12, -3, 5]);
  assert.equal(sample.duration, 2.5);
});
