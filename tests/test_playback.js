'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { moveDuration, positionAt, buildFrameDirtyBounds, unionFrameDirtyBounds } = require('../web/playback-core.js');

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

test('falls back to nominal feed and gives zero-length moves zero travel time', () => {
  const noFeed = { start: [0, 0, 0], end: [3, 0, 0], code: 1 };
  const still = { start: [0, 0, 0], end: [0, 0, 0], code: 1, feed: 0 };
  assert.equal(moveDuration(noFeed), 0.06);
  assert.equal(moveDuration(still), 0);
});


test('G4 dwell consumes its declared seconds without moving the tool', () => {
  const dwell = { start: [12, -3, 5], end: [12, -3, 5], code: 4, dwell_seconds: 2.5 };
  assert.equal(moveDuration(dwell), 2.5);
  const sample = positionAt(dwell, 1.25);
  assert.equal(sample.progress, 0.5);
  assert.deepEqual(sample.position, [12, -3, 5]);
  assert.equal(sample.duration, 2.5);
});


test('precomputes exact dirty bounds for each material checkpoint', async () => {
  const frames = new Uint16Array([
    0, 0, 0,
    0, 0, 0,
    0, 5, 0,
    0, 0, 7,
    0, 5, 0,
    9, 0, 7,
  ]);
  const bounds = await buildFrameDirtyBounds(frames, 6, 3, 3);
  assert.deepEqual(Array.from(bounds), [
    -1, -1, -1, -1,
    1, 0, 2, 1,
    0, 1, 0, 1,
  ]);
});

test('unions changed regions across skipped checkpoints', async () => {
  const frames = new Uint16Array([
    0, 0, 0, 0,
    0, 2, 0, 0,
    0, 2, 0, 3,
    4, 2, 0, 3,
  ]);
  const bounds = await buildFrameDirtyBounds(frames, 4, 2, 4);
  assert.deepEqual(unionFrameDirtyBounds(bounds, 1, 3, 2, 2), [0, 0, 1, 1]);
  assert.deepEqual(unionFrameDirtyBounds(bounds, 2, 2, 2, 2), [1, 1, 1, 1]);
});

test('returns no dirty region for identical checkpoints and rejects invalid dimensions', async () => {
  const frames = new Uint16Array(12);
  const bounds = await buildFrameDirtyBounds(frames, 4, 2, 3);
  assert.equal(unionFrameDirtyBounds(bounds, 1, 2, 2, 2), null);
  await assert.rejects(() => buildFrameDirtyBounds(frames, 5, 2, 3), RangeError);
});



test('cancels dirty-bound indexing when its playback request becomes stale', async () => {
  const frames = new Uint16Array(4 * 40);
  let checks = 0;
  const result = await buildFrameDirtyBounds(
    frames, 4, 2, 40,
    () => ++checks >= 4
  );
  assert.equal(result, null);
  assert.equal(checks, 4);
});


test('checks cancellation again after yielding during a large dirty-bound scan', async () => {
  const frames = new Uint16Array(4 * 40);
  let cancelled = false;
  let checks = 0;
  const result = await buildFrameDirtyBounds(
    frames, 4, 2, 40,
    () => {
      checks++;
      if (checks === 10) cancelled = true;
      return cancelled;
    }
  );
  assert.equal(result, null);
  assert.ok(checks >= 10);
});



test('uses the dominant axis for coordinated G0 rapid moves', () => {
  const diagonal = { start: [0, 0, 0], end: [3000, 4000, 0], code: 0 };
  assert.equal(moveDuration(diagonal), 48);
});


test('uses inverse-time G93 F for one block and backend duration when supplied', () => {
  const inverse = { start: [0, 0, 0], end: [10, 0, 0], code: 1, feed: 2, feed_mode: 'G93' };
  const authoritative = { ...inverse, duration_seconds: 12.75 };
  assert.equal(moveDuration(inverse), 30);
  assert.equal(moveDuration(authoritative), 12.75);
});
