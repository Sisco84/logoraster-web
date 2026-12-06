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
    if (Number(move && move.code) === 4) {
      return Math.max(0, finiteNumber(move && move.dwell_seconds, 0));
    }
    const rapidFeed = finiteNumber(options.rapidFeed, 5000);
    const defaultFeed = finiteNumber(options.defaultFeed, 3000);
    const minLength = Math.max(0, finiteNumber(options.minLength, 0));
    const minDuration = Math.max(0, finiteNumber(options.minDuration, 0));
    const start = Array.isArray(move && move.start) ? move.start : [0, 0, 0];
    const end = Array.isArray(move && move.end) ? move.end : start;
    const distance = Math.hypot(
      finiteNumber(end[0], 0) - finiteNumber(start[0], 0),
      finiteNumber(end[1], 0) - finiteNumber(start[1], 0),
      finiteNumber(end[2], 0) - finiteNumber(start[2], 0)
    );
    const length = Math.max(minLength, Number.isFinite(distance) ? distance : minLength);
    if (length <= 1e-9) return 0;
    const declaredFeed = finiteNumber(move && move.feed, defaultFeed);
    const feed = Number(move && move.code) === 0
      ? rapidFeed
      : (declaredFeed > 0 ? declaredFeed : defaultFeed);
    const safeFeed = feed > 0 ? feed : defaultFeed;
    return Math.max(minDuration, length / safeFeed * 60);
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

  return Object.freeze({ moveDuration, positionAt });
});
