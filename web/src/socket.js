// Resilient world sync: an outbox with acknowledged delivery, an epoch guard
// against stale replies, and reconnect -> resubscribe -> refetch of every
// subscribed chunk from its watermark (the lastSeq of its previous fetch).
import { io } from 'socket.io-client';
import { getChunk } from './api.js';

const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const BACKOFF = [1000, 2000, 4000];

export class WorldSync {
  constructor({ canvasId, store, onState, onError, onChange = () => {}, onEvent = () => {}, onChunk = () => {},
    onClock = () => {}, onEditSkipped = () => {}, transport, fetchChunk = getChunk, sleep = wait }) {
    Object.assign(this, { canvasId, store, onState, onError, onChange, onEvent, onChunk, onClock, onEditSkipped, fetchChunk, sleep });
    this.socket = transport || io({ autoConnect: false });
    this.outbox = [];
    this.wanted = [];
    this.ready = false;       // subscribed and caught up since the last connect
    this.busy = false;        // an outbox flush is running
    this.pumping = false;     // a viewport update is running
    this.viewportDirty = false;
    this.refetchAll = false;
    this.stopped = false;
    this.epoch = 0;
    this.socket.on('connect', () => {
      this.epoch++; this.ready = false; this.refetchAll = true;
      this.state();
      this.requestViewport();
      this.syncClock();
    });
    this.socket.on('disconnect', () => { this.epoch++; this.ready = false; this.state(); });
    this.socket.on('connect_error', error => {
      this.ready = false;
      this.state();
      if (error?.data?.code) this.onError(error.data.code, error.data.details);
    });
    this.socket.on('stroke:new', stroke => {
      if (!this.stopped && this.store.addStroke(stroke)) this.onChange();
    });
    this.socket.on('stroke:owned', stroke => {
      if (!this.stopped && stroke.canvasId === this.canvasId) this.store.markOwn(stroke);
    });
    this.socket.on('stroke:visibility', ({ changes }) => {
      if (!this.stopped) this.applyVisibility(changes);
    });
    this.socket.on('stroke:fate', ({ seqs, fate, entityId }) => {
      if (!this.stopped && this.store.applyFate(seqs, fate, entityId)) this.onChange();
    });
    for (const name of ['alive:goo', 'alive:progress', 'alive:parts', 'alive:choose', 'alive:failed', 'world:event',
      'world:snapshot', 'world:delta', 'control:granted', 'control:revoked', 'canvas:frozen',
      'canvas:kicked', 'canvas:replaced', 'canvas:role', 'cursor:move', 'cursor:leave', 'world:banned']) {
      this.socket.on(name, data => { if (!this.stopped) this.onEvent(name, data); });
    }
  }

  async syncClock() {
    const sent = performance.now();
    try {
      const reply = await this.ack('world:clock', {});
      const received = performance.now();
      if (Number.isFinite(reply.serverTime)) this.onClock(reply.serverTime, sent, received);
    } catch { /* Reconnect retries the clock sample. */ }
  }

  start() { this.socket.connect(); this.clockTimer = setInterval(() => this.syncClock(), 30000); }
  stop() { clearInterval(this.clockTimer); this.stopped = true; this.epoch++; this.ready = false; this.socket.disconnect(); }
  state() { if (!this.stopped) this.onState({ connected: this.ready, pending: this.outbox.length }); }

  ack(event, data) {
    return new Promise((resolve, reject) => {
      this.socket.timeout(5000).emit(event, data, (error, reply) => {
        if (error || !reply) reject(error || new Error('Empty acknowledgement'));
        else resolve(reply);
      });
    });
  }

  // Fire-and-forget (control input) and request/reply (claims, interactions).
  send(event, data) { if (this.socket.connected) this.socket.emit(event, data); }
  request(event, data) { return this.ack(event, data); }

  // chunks: [[cx, cy], …], at most the server's limit.
  setViewport(chunks) {
    const same = chunks.length === this.wanted.length
      && chunks.every(([cx, cy], i) => this.wanted[i][0] === cx && this.wanted[i][1] === cy);
    if (same) return;
    this.wanted = chunks;
    this.requestViewport();
  }

  requestViewport() {
    this.viewportDirty = true;
    if (!this.pumping) this.pump();
  }

  // One loop owns the subscription: enter the rooms first, then fetch, so nothing
  // committed in between can be missed. Changes made meanwhile run another round.
  async pump() {
    this.pumping = true;
    let failures = 0;
    try {
      while (this.viewportDirty && !this.stopped && this.socket.connected) {
        const epoch = this.epoch, full = this.refetchAll, chunks = this.wanted;
        this.viewportDirty = false; this.refetchAll = false;
        const current = () => epoch === this.epoch && !this.stopped;
        try {
          const reply = await this.ack('viewport:set', { canvasId: this.canvasId, chunks });
          if (!current()) { this.refetchAll = true; this.viewportDirty = true; continue; }
          if (!reply.ok) {
            const code = reply.error?.code || 'INTERNAL';
            if (code !== 'RATE_LIMITED' && code !== 'INTERNAL') { this.onError(code, reply.error?.details); return; }
            throw new Error(code);
          }
          this.store.retain(chunks);
          await Promise.all(chunks.filter(([cx, cy]) => full || !this.store.isLoaded(cx, cy)).map(async ([cx, cy]) => {
            const data = await this.fetchChunk(this.canvasId, cx, cy, this.store.watermark(cx, cy));
            if (current()) { this.store.merge(cx, cy, data); this.onChunk(cx, cy, data); }
          }));
          if (!current()) { this.refetchAll = true; this.viewportDirty = true; continue; }
          failures = 0;
          this.onChange();
          if (!this.ready) { this.ready = true; this.state(); this.flush(); }
          // Stay under the server's viewport rate limit when panning continuously.
          if (this.viewportDirty) await this.sleep(300);
        } catch (error) {
          if (current() && ['UNAUTHENTICATED', 'WORLD_BANNED'].includes(error?.code)) {
            this.onError(error.code, error.details);
            return;
          }
          this.refetchAll ||= full; this.viewportDirty = true;
          if (!current() || !this.socket.connected) continue;
          failures++;
          if (failures === 4) this.onError('INTERNAL');
          await this.sleep(BACKOFF[Math.min(failures - 1, 2)]);
        }
      }
    } finally {
      this.pumping = false;
    }
  }

  enqueue(stroke) {
    this.outbox.push(stroke);
    this.state();
    this.flush();
  }

  // The unsent pieces of the drag a piece came from (the server does the same for sent ones).
  gesturePieces(clientId) {
    const gestureId = this.outbox.find(item => item.clientId === clientId)?.gestureId;
    if (!gestureId) return [clientId];
    return this.outbox.filter(item => item.points && item.gestureId === gestureId).map(item => item.clientId);
  }

  edit({ seqs = [], strokeIds = [], hidden }) {
    strokeIds = [...new Set(strokeIds.flatMap(id => this.gesturePieces(id)))];
    for (let i = 0; i < Math.max(seqs.length, strokeIds.length); i += 200) {
      this.enqueue({ clientId: crypto.randomUUID(), canvasId: this.canvasId,
        seqs: seqs.slice(i, i + 200), strokeIds: strokeIds.slice(i, i + 200), hidden });
    }
  }

  applyVisibility(changes) {
    let changed = false;
    for (const change of changes) changed = this.store.applyVisibility(change) || changed;
    if (changed) this.onChange();
  }

  pendingStrokes() {
    const hidden = new Set();
    for (const edit of this.outbox) {
      for (const id of edit.strokeIds ?? []) {
        if (edit.hidden) hidden.add(id);
        else hidden.delete(id);
      }
    }
    return this.outbox.filter(item => item.points && !hidden.has(item.clientId));
  }

  async flush() {
    if (this.busy || !this.ready || this.stopped) return;
    this.busy = true;
    let failures = 0;
    try {
      while (this.ready && this.socket.connected && this.outbox.length && !this.stopped) {
        const stroke = this.outbox[0];
        try {
          const adding = !!stroke.points;
          const reply = await this.ack(adding ? 'stroke:add' : 'stroke:edit', stroke);
          if (this.stopped) return;
          if (reply.ok) {
            if (adding) {
              this.store.markOwn(reply);
              this.store.addStroke({ ...stroke, seq: reply.seq, cx: reply.cx, cy: reply.cy, createdAt: Date.now() });
            } else {
              this.applyVisibility(reply.changes);
              // The server skips ink that ALIVE has locked or already used.
              if (reply.skipped) this.onEditSkipped();
            }
            this.outbox.shift(); failures = 0; this.state(); this.onChange();
            continue;
          }
          const code = reply.error?.code || 'INTERNAL';
          if (code === 'RATE_LIMITED') { await this.sleep(2000); continue; }
          if (code === 'NOT_JOINED') { this.ready = false; this.refetchAll = true; this.requestViewport(); break; }
          if (code === 'INTERNAL') throw new Error(code);
          this.outbox.shift();
          this.onError(code, reply.error?.details);
          this.state();
        } catch {
          if (!this.ready || !this.socket.connected || this.stopped) break;
          failures++;
          if (failures === 4) this.onError('INTERNAL');
          await this.sleep(BACKOFF[Math.min(failures - 1, 2)]);
        }
      }
    } finally {
      this.busy = false;
      // A reconnect/resync can finish while an old ack is timing out.
      if (this.ready && this.socket.connected && this.outbox.length && !this.stopped) this.flush();
    }
  }
}
