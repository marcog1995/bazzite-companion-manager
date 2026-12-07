function silence() {
  const buffer = new ArrayBuffer(204);
  const view = new DataView(buffer);
  for (const [offset,label] of [[0,'RIFF'],[8,'WAVEfmt '],[36,'data']]) {
    for (let i=0;i<label.length;i++) view.setUint8(offset+i,label.charCodeAt(i));
  }
  view.setUint32(4,196,true);
  view.setUint32(16,16,true);
  view.setUint16(20,1,true);
  view.setUint16(22,1,true);
  view.setUint32(24,8000,true);
  view.setUint32(28,16000,true);
  view.setUint16(32,2,true);
  view.setUint16(34,16,true);
  view.setUint32(40,160,true);
  return URL.createObjectURL(new Blob([buffer],{type:'audio/wav'}));
}

export async function playbackSample(player, peer, track) {
  let packets, samples;
  try {
    const report = await peer?.getReceivers().find(receiver => receiver.track === track)?.getStats();
    for (const row of report?.values() || []) {
      if (row.type !== 'inbound-rtp' || (row.kind || row.mediaType) !== 'audio') continue;
      packets = row.packetsReceived;
      samples = row.jitterBufferEmittedCount ?? row.totalSamplesReceived ?? row.totalSamplesDuration;
      break;
    }
  } catch {
    // Older browsers may only report progress on the media element.
  }
  return {packets,samples,time:player.currentTime};
}

export function playbackState(previous, next) {
  if (next.packets === 0 || (previous.packets !== undefined && next.packets === previous.packets &&
      next.time <= previous.time)) return 'waiting';
  if (next.time > previous.time && (next.samples === undefined || previous.samples === undefined ||
      next.samples > previous.samples)) return 'playing';
  return 'stalled';
}

export class DesktopAudio {
  constructor(stage, signal) {
    this.signal = signal;
    this.stage = stage;
    this.button = stage.querySelector('#desktop-audio');
    this.enabled = true;
    this.player = document.createElement('audio');
    this.player.hidden = true;
    stage.append(this.player);
    this.primer = silence();
    this.player.src = this.primer;
    const recover = () => { if (!document.hidden) this.recover(); };
    document.addEventListener('visibilitychange',recover,{signal});
    window.addEventListener('pageshow',recover,{signal});
    navigator.mediaDevices?.addEventListener?.('devicechange',recover,{signal});
    navigator.audioSession?.addEventListener?.('statechange',() => {
      if (navigator.audioSession.state === 'active' && this.player.paused) recover();
    },{signal});
    for (const name of ['pause','waiting','error','stalled']) {
      this.player.addEventListener(name,() => {
        if (this.track && !this.timer && !this.blocked && !document.hidden) this.probe(this.sample,0);
      },{signal});
    }
    signal.addEventListener('abort',() => {
      this.release();
      this.player.remove();
      URL.revokeObjectURL(this.primer);
    },{once:true});
    this.status('');
    // This call happens inside Start Streaming, before signaling or fullscreen.
    void this.player.play().catch(() => {});
  }

  attach(frame, signal) {
    const doc = frame.contentDocument;
    if (!doc) return;
    const inspect = () => {
      if (signal.aborted || this.source) return;
      const source = doc.querySelector('audio.audio-stream');
      if (source?.srcObject) {
        this.source = source.srcObject;
        // Keep one output and the browser's native Opus decoder. The upstream
        // player still owns the track and its lifetime.
        source.srcObject = null;
        const sync = () => this.setTrack(this.source?.getAudioTracks()[0],frame.contentWindow?.bsmDesktopPeer,signal);
        this.source.addEventListener('addtrack',sync,{signal});
        this.source.addEventListener('removetrack',sync,{signal});
        observer.disconnect();
        sync();
      }
    };
    const observer = new MutationObserver(inspect);
    observer.observe(doc.body,{childList:true,subtree:true});
    signal.addEventListener('abort',() => {
      observer.disconnect();
      this.release();
    },{once:true});
    inspect();
  }

  setTrack(track, peer, signal) {
    if (this.track === track && this.peer === peer) return;
    this.track = track;
    this.peer = peer;
    this.sample = null;
    this.resetOutput();
    if (track) {
      track.addEventListener('unmute',() => { if (this.track === track) this.recover(); },{signal});
      this.recover();
    }
  }

  resetOutput() {
    this.player.removeAttribute('src');
    this.player.srcObject = this.track ? new MediaStream([this.track]) : null;
    this.player.muted = !this.enabled;
  }

  release() {
    clearTimeout(this.timer);
    this.timer = null;
    this.run = {};
    this.source = this.track = this.peer = null;
    this.player.pause();
    this.player.srcObject = null;
    this.player.removeAttribute('src');
    this.player.load();
  }

  status(message, blocked = false) {
    this.blocked = blocked;
    this.button.textContent = blocked ? 'Resume Audio' : this.enabled ? 'Mute Audio' : 'Unmute Audio';
    this.stage.querySelector('#desktop-audio-status').textContent = message;
  }

  toggle() {
    if (!this.blocked) this.enabled = !this.enabled;
    this.player.muted = !this.enabled;
    if (this.enabled) this.recover(true);
    else {
      clearTimeout(this.timer);
      this.timer = null;
      this.run = {};
      this.status('');
    }
  }

  recover(manual = false) {
    if (!this.track || !this.enabled || this.signal.aborted) return;
    if (manual && (this.player.error || this.blocked)) this.resetOutput();
    this.status('');
    this.play();
    this.probe(null,0);
  }

  play() {
    const stream = this.player.srcObject;
    void this.player.play().catch(error => {
      if (this.enabled && this.track && this.player.srcObject === stream && error.name === 'NotAllowedError') {
        this.status('The browser paused remote audio. Select Resume Audio.',true);
      }
    });
  }

  probe(previous, attempt) {
    if (!this.enabled || !this.track || document.hidden) return;
    clearTimeout(this.timer);
    const run = this.run = {};
    this.timer = setTimeout(async () => {
      this.timer = null;
      const current = await playbackSample(this.player,this.peer,this.track);
      if (run !== this.run || this.signal.aborted || document.hidden) return;
      this.sample = current;
      if (!previous) return this.probe(current,attempt);
      const state = playbackState(previous,current);
      if (state === 'playing' && !this.player.paused && !this.player.error) {
        this.status('');
        return;
      }
      if (attempt < 2 && !this.blocked) {
        if (state === 'stalled' || this.player.error) this.resetOutput();
        this.play();
        this.probe(current,attempt+1);
      } else if (!this.blocked) {
        this.status(state === 'waiting' ? 'Remote audio packets have not arrived.' :
          'Remote audio playback stalled. Select Resume Audio.',true);
      }
    },previous ? 1400 : 500);
  }
}
