import {request} from './model.js';

const HEARTBEAT_MS = 18_000;
const HEARTBEAT_TIMEOUT_MS = 45_000;
const RETRY_MS = [600, 1200, 2500, 5000, 9000, 15000];

export class RemoteInputSession {
  constructor(pc, changed) {
    this.pc = pc;
    this.changed = changed;
    this.socket = null;
    this.state = 'Disconnected';
    this.generation = 0;
    this.desired = false;
    this.suspended = false;
    this.attempt = 0;
    this.connecting = null;
    this.retryTimer = null;
    this.heartbeatTimer = null;
  }

  update(state, message = '') {
    this.state = state;
    this.message = message;
    this.changed?.(state, message);
  }

  connect() {
    this.desired = true;
    this.suspended = false;
    this.attempt = 0;
    return this.open();
  }

  resume() {
    if (!this.desired) return Promise.resolve();
    this.suspended = false;
    return this.open();
  }

  open() {
    if (!this.desired || this.suspended || !navigator.onLine || document.visibilityState === 'hidden')
      return Promise.resolve();
    if (this.socket?.readyState === WebSocket.OPEN) return Promise.resolve();
    if (this.connecting) return this.connecting;
    if (this.retryTimer) return Promise.resolve();
    const generation = ++this.generation;
    this.update(this.attempt ? 'Reconnecting' : 'Connecting',
      this.attempt ? 'Restoring the authenticated input connection…' : 'Opening an authenticated input channel…');
    const attempt = this.openOnce(generation).catch(error => {
      if (generation === this.generation && this.desired && !this.suspended) {
        if (error.permanent || [401,403,404].includes(error.status)) {
          this.desired = false;
          this.update('Connection error',error.message || 'Remote Input is unavailable.');
        } else {
          this.update('Reconnecting',error.message || 'The connection was interrupted. Reconnecting…');
          this.scheduleRetry();
        }
      }
      throw error;
    });
    const tracked = attempt.finally(() => { if (this.connecting === tracked) this.connecting = null; });
    this.connecting = tracked;
    return tracked;
  }

  async openOnce(generation) {
    const status = await request(this.pc,'status');
    if (generation !== this.generation || !this.desired || this.suspended) return;
    if (!status.components?.['remote-input'] || status.componentEnabled?.['remote-input'] === false ||
        !status.scopes?.includes('remote-input')) {
      const error=Error('Remote Input is unavailable or not authorized for this device.');
      error.permanent=true;
      throw error;
    }
    const endpoint = new URL(this.pc.endpoint);
    endpoint.protocol = endpoint.protocol === 'https:' ? 'wss:' : 'ws:';
    endpoint.pathname = '/bcm/v1/remote-input-socket';
    endpoint.search = '';
    endpoint.hash = '';
    const socket = new WebSocket(endpoint.href,[
      'bcm-remote-input-v1',`bcm-auth.${this.pc.device}.${this.pc.token}`,
    ]);
    this.socket = socket;
    let readyTimer;
    const ready = new Promise((resolve,reject) => {
      readyTimer = setTimeout(() => reject(Error('The PC did not confirm the input channel.')),12_000);
      socket.addEventListener('message',event => {
        if (socket !== this.socket) return;
        try {
          const message = JSON.parse(event.data);
          if (message.type === 'ready') {
            clearTimeout(readyTimer);
            this.attempt = 0;
            this.lastHeartbeat = Date.now();
            this.startHeartbeat(socket);
            this.update('Connected','Connected securely to this PC.');
            resolve();
          } else if (message.type === 'text-unavailable') {
            this.update('Connected','Some text could not be typed with the active Gamescope keyboard layout.');
            document.querySelector('.remote-input-page')?.dispatchEvent(new Event('input-text-rejected'));
          } else if (message.type === 'heartbeat') {
            this.lastHeartbeat = Date.now();
          }
        } catch { socket.close(1002,'Invalid server response'); }
      });
      socket.addEventListener('close',event => {
        clearTimeout(readyTimer);
        reject(Error('The input channel closed before it was ready.'));
        if (socket !== this.socket) return;
        this.stopHeartbeat();
        this.socket = null;
        if (event.code === 1008) {
          this.desired = false;
          clearTimeout(this.retryTimer);
          this.retryTimer = null;
          this.update('Connection error','The input permission or feature is no longer available.');
          return;
        }
        if (this.desired && !this.suspended) {
          this.update('Reconnecting','The input connection closed. Reconnecting automatically…');
          this.scheduleRetry();
        } else this.update('Disconnected','Input stopped.');
      });
      socket.addEventListener('error',() => {
        if (socket !== this.socket) return;
        if (this.state !== 'Connected') reject(Error('Could not connect. Check the PC and Remote Input permission.'));
        // A WebSocket error is followed by close. Let the close handler own retry.
      });
    });
    // Close can arrive before open settles.
    ready.catch(()=>{});
    try {
      await new Promise((resolve,reject) => {
        const timer = setTimeout(() => reject(Error('Connection timed out.')),10_000);
        socket.addEventListener('open',() => { clearTimeout(timer); resolve(); },{once:true});
        socket.addEventListener('error',() => { clearTimeout(timer); reject(Error('Connection was refused.')); },{once:true});
        socket.addEventListener('close',() => { clearTimeout(timer); reject(Error('Connection closed.')); },{once:true});
      });
      if (generation !== this.generation || socket.protocol !== 'bcm-remote-input-v1')
        throw Error('The PC refused the Remote Input session.');
      await ready;
    } catch (error) {
      clearTimeout(readyTimer);
      if (this.socket === socket && socket.readyState < WebSocket.CLOSING) socket.close(1001,'Retry connection');
      throw error;
    }
  }

  startHeartbeat(socket) {
    this.stopHeartbeat();
    this.heartbeatTimer = setInterval(() => {
      if (socket !== this.socket || socket.readyState !== WebSocket.OPEN) return;
      if (Date.now()-this.lastHeartbeat > HEARTBEAT_TIMEOUT_MS) {
        socket.close(1001,'Remote Input heartbeat timed out');
        return;
      }
      if (socket.bufferedAmount > 2048) { socket.close(1001,'Input connection is congested'); return; }
      try { socket.send('{"type":"keepalive"}'); }
      catch { socket.close(1001,'Input connection failed'); }
    },HEARTBEAT_MS);
  }

  stopHeartbeat() {
    clearInterval(this.heartbeatTimer);
    this.heartbeatTimer = null;
  }

  scheduleRetry() {
    if (!this.desired || this.suspended || this.retryTimer || !navigator.onLine || document.visibilityState === 'hidden') return;
    const delay = RETRY_MS[Math.min(this.attempt++,RETRY_MS.length-1)];
    this.update('Reconnecting',`Reconnecting in ${Math.max(1,Math.round(delay/1000))} seconds…`);
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null;
      this.open().catch(()=>{});
    },delay);
  }

  send(event) {
    const socket = this.socket;
    if (this.state !== 'Connected' || !socket || socket.readyState !== WebSocket.OPEN || socket.bufferedAmount > 2048) return false;
    try { socket.send(JSON.stringify(event)); return true; }
    catch { socket.close(1001,'Input connection failed'); return false; }
  }

  suspend(message = 'Paused while BCM Remote is in the background.') {
    if (!this.desired) return;
    this.suspended = true;
    this.generation++;
    this.connecting = null;
    clearTimeout(this.retryTimer);
    this.retryTimer = null;
    this.stopHeartbeat();
    const socket = this.socket;
    this.socket = null;
    if (socket && socket.readyState === WebSocket.OPEN) {
      try { socket.send('{"type":"release"}'); } catch {}
    }
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close(1001,'Input paused');
    this.update('Disconnected',message);
  }

  disconnect() {
    this.desired = false;
    this.suspended = false;
    this.generation++;
    this.connecting = null;
    clearTimeout(this.retryTimer);
    this.retryTimer = null;
    this.stopHeartbeat();
    const socket = this.socket;
    if (socket && socket.readyState === WebSocket.OPEN) {
      try { socket.send('{"type":"release"}'); } catch {}
    }
    if (socket && socket.readyState < WebSocket.CLOSING) socket.close(1000,'Remote Input stopped');
    this.update('Disconnected','Input stopped.');
  }
}
