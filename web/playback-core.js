(function attachPlaybackCore(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.LogoRasterPlayback = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function createPlaybackCore() {
  'use strict';

  function finiteNumber(value, fallback) {
    const number = Number(value);
    return Number.isFinite(number) ? number : fallback;
  }

  function moveDuration(move, options = {}) {
    const explicitDuration = Number(move && move.duration_seconds);
    if (move && move.duration_seconds !== null && move.duration_seconds !== undefined &&
        Number.isFinite(explicitDuration) && explicitDuration >= 0) {
      return explicitDuration;
    }
    if (Number(move && move.code) === 4) {
      return Math.max(0, finiteNumber(move && move.dwell_seconds, 0));
    }
    const rapidFeed = finiteNumber(options.rapidFeed, 5000);
    const defaultFeed = finiteNumber(options.defaultFeed, 3000);
    const defaultEntryFeed = finiteNumber(options.defaultEntryFeed, 800);
    const minLength = Math.max(0, finiteNumber(options.minLength, 0));
    const minDuration = Math.max(0, finiteNumber(options.minDuration, 0));
    const start = Array.isArray(move && move.start) ? move.start : [0, 0, 0];
    const end = Array.isArray(move && move.end) ? move.end : start;
    const dx = finiteNumber(end[0], 0) - finiteNumber(start[0], 0);
    const dy = finiteNumber(end[1], 0) - finiteNumber(start[1], 0);
    const dz = finiteNumber(end[2], 0) - finiteNumber(start[2], 0);
    const code = Number(move && move.code);
    const distance = code === 0
      ? Math.max(Math.abs(dx), Math.abs(dy), Math.abs(dz))
      : Math.hypot(dx, dy, dz);
    const length = Math.max(minLength, Number.isFinite(distance) ? distance : minLength);
    if (length <= 1e-9) return 0;
    const declaredFeed = finiteNumber(move && move.feed, 0);
    const feedMode = String(move && move.feed_mode || 'G94').toUpperCase();
    if (code !== 0 && feedMode === 'G93' && declaredFeed > 0) {
      return Math.max(minDuration, 60 / declaredFeed);
    }
    const verticalEntry = Math.abs(dz) > 0.015 && Math.hypot(dx, dy) <= 0.03;
    const feed = code === 0 ? rapidFeed :
      (declaredFeed > 0 ? declaredFeed : (verticalEntry ? defaultEntryFeed : defaultFeed));
    const safeFeed = feed > 0 ? feed : defaultFeed;
    return Math.max(minDuration, length / safeFeed * 60);
  }

  async function buildFrameDirtyBounds(frames, frameSize, width, frameCount, shouldCancel = null) {
    const size = Math.max(0, Math.floor(Number(frameSize) || 0));
    const columns = Math.max(1, Math.floor(Number(width) || 1));
    const count = Math.max(0, Math.floor(Number(frameCount) || 0));
    if (!size || !count || size % columns !== 0 || !frames || frames.length < size * count) {
      throw new RangeError('Invalid playback frame dimensions.');
    }
    const cancelled = () => typeof shouldCancel === 'function' && shouldCancel();
    if (cancelled()) return null;
    const rows = size / columns;
    const bounds = new Int32Array(count * 4);
    bounds.fill(-1);
    for (let frame = 1; frame < count; frame++) {
      if (cancelled()) return null;
      const previousOffset = (frame - 1) * size;
      const currentOffset = frame * size;
      let minI = columns, minJ = rows, maxI = -1, maxJ = -1;
      // Walk row spans directly: avoid per-cell modulo/division while keeping
      // the scan allocation-free for large checkpoint stacks.
      for (let j = 0; j < rows; j++) {
        const rowOffset = j * columns;
        for (let i = 0; i < columns; i++) {
          const k = rowOffset + i;
          if (frames[previousOffset + k] === frames[currentOffset + k]) continue;
          if (i < minI) minI = i;
          if (i > maxI) maxI = i;
          if (j < minJ) minJ = j;
          if (j > maxJ) maxJ = j;
        }
      }
      const offset = frame * 4;
      if (maxI >= 0) {
        bounds[offset] = minI;
        bounds[offset + 1] = minJ;
        bounds[offset + 2] = maxI;
        bounds[offset + 3] = maxJ;
      }
      // Yield periodically: a large 240-frame stock must not block the UI
      // while the per-checkpoint dirty regions are being indexed.
      if (frame % 8 === 0) {
        await new Promise(resolve => setTimeout(resolve, 0));
        if (cancelled()) return null;
      }
    }
    return bounds;
  }

  function unionFrameDirtyBounds(bounds, firstFrame, lastFrame, width, height) {
    const columns = Math.max(1, Math.floor(Number(width) || 1));
    const rows = Math.max(1, Math.floor(Number(height) || 1));
    if (!bounds || bounds.length % 4 !== 0) return null;
    const last = Math.min(bounds.length / 4 - 1, Math.floor(Number(lastFrame) || 0));
    const first = Math.max(1, Math.floor(Number(firstFrame) || 1));
    let minI = columns, minJ = rows, maxI = -1, maxJ = -1;
    for (let frame = first; frame <= last; frame++) {
      const offset = frame * 4;
      const a = bounds[offset], b = bounds[offset + 1];
      const c = bounds[offset + 2], d = bounds[offset + 3];
      if (c < a || d < b) continue;
      minI = Math.min(minI, a); minJ = Math.min(minJ, b);
      maxI = Math.max(maxI, c); maxJ = Math.max(maxJ, d);
    }
    return maxI < 0 ? null : [minI, minJ, maxI, maxJ];
  }

  function positionAt(move, elapsedSeconds) {
    const start = Array.isArray(move && move.start) ? move.start : [0, 0, 0];
    const end = Array.isArray(move && move.end) ? move.end : start;
    const duration = moveDuration(move);
    const elapsed = finiteNumber(elapsedSeconds, 0);
    const progress = duration > 0 ? Math.max(0, Math.min(1, elapsed / duration)) : 1;
    const position = [0, 1, 2].map(axis => {
      const from = finiteNumber(start[axis], 0);
      const to = finiteNumber(end[axis], from);
      return from + (to - from) * progress;
    });
    return { progress, position, duration };
  }

  return Object.freeze({ moveDuration, positionAt, buildFrameDirtyBounds, unionFrameDirtyBounds });
});
