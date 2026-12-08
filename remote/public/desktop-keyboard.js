const sentinel = '\u200b';
const segmenter = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter(undefined,{granularity:'grapheme'}) : null;
const graphemes = text => segmenter ? Array.from(segmenter.segment(text),entry=>entry.segment) : Array.from(text);
const encoder = new TextEncoder();

export function textEdit(previous, next) {
  const before = graphemes(previous);
  const after = graphemes(next);
  let shared = 0;
  while (shared < before.length && shared < after.length && before[shared] === after[shared]) shared++;
  return {erase:before.length-shared,text:after.slice(shared).join('')};
}

// Like the Moonlight native keyboard, this editable element opens the system
// keyboard. BCM retains a short suffix so IMEs can replace already typed words.
export class DesktopKeyboard {
  constructor(doc, {send, state, error, forward, signal}) {
    this.doc = doc;
    this.send = send;
    this.state = state;
    this.error = error;
    this.forward = forward;
    this.signal = signal;
    this.edits = [];
    this.composing = false;
    this.active = false;
    this.input = doc.createElement('textarea');
    this.input.className = 'bcm-keyboard-proxy';
    this.input.setAttribute('aria-label','Native keyboard for the remote desktop');
    this.input.autocomplete = 'off';
    this.input.tabIndex = -1;
    this.input.maxLength = 8000;
    doc.body.append(this.input);
    this.reset();

    const listen = (element,name,handler,options={}) =>
      element.addEventListener(name,handler,{...options,signal});
    listen(this.input,'compositionstart',() => { this.composing = true; });
    listen(this.input,'compositionend',() => {
      this.composing = false;
      this.seen = this.value();
      this.schedule();
    });
    listen(this.input,'paste',event => event.stopPropagation());
    listen(this.input,'beforeinput',event => {
      if (!event.cancelable || event.isComposing || this.composing) return;
      if (this.specialInput(event.inputType)) event.preventDefault();
    });
    listen(this.input,'input',event => {
      event.stopPropagation();
      if (event.isComposing || this.composing) return;
      if (this.specialInput(event.inputType,true)) return;
      this.seen = this.value();
      this.schedule();
    });
    for (const type of ['keydown','keyup']) {
      listen(this.input,type,event => {
        event.stopPropagation();
        if (event.isComposing || this.composing) return;
        const key = event.key;
        if ((event.ctrlKey || event.metaKey) && key.toLowerCase() === 'v') return;
        if (key === 'Escape') {
          event.preventDefault();
          if (type === 'keydown') this.close();
          return;
        }
        if (type === 'keydown' && !event.ctrlKey && !event.altKey && !event.metaKey) {
          if (key === 'Enter' || key === 'Delete') {
            event.preventDefault();
            this.special({key});
            return;
          }
          if (key === 'Backspace' && !this.value()) {
            event.preventDefault();
            this.special({erase:1});
            return;
          }
        }
        const modified = event.ctrlKey || event.altKey || event.metaKey;
        if (modified || /^(Arrow|F[0-9])/.test(key) || ['Tab','Home','End','PageUp','PageDown'].includes(key) ||
            this.forwarded?.has(event.code)) {
          event.preventDefault();
          if (type === 'keydown') {
            this.forwarded ??= new Set();
            this.forwarded.add(event.code);
            this.boundary();
          } else this.forwarded?.delete(event.code);
          forward(event);
        }
      });
    }
    listen(doc,'focusout',event => {
      if (event.target === this.input && this.active) this.close();
    });
    // Moonlight focuses its input surface on pointer and touch interaction.
    // Keep the editable element focused while the system keyboard is open.
    const surface = doc.getElementById('input');
    const focus = surface?.focus;
    if (focus) surface.focus = options => { if (!this.active) focus.call(surface,options); };
    const resetOnPointer = event => {
      if (this.active && event.target !== this.input) this.boundary();
    };
    listen(doc,'mousedown',resetOnPointer,{capture:true});
    listen(doc,'touchstart',resetOnPointer,{capture:true,passive:true});
    signal.addEventListener('abort',() => {
      clearTimeout(this.timer);
      this.edits.length = 0;
      this.active = false;
      this.input.remove();
      if (focus) surface.focus = focus;
      state(false);
    },{once:true});
  }

  value() {
    return this.input.value.startsWith(sentinel) ? this.input.value.slice(1) : this.input.value;
  }

  reset() {
    this.recorded = '';
    this.seen = '';
    this.input.value = sentinel;
    this.input.setSelectionRange(1,1);
  }

  toggle() {
    if (this.active) return this.close(true);
    this.reset();
    this.active = true;
    this.input.focus({preventScroll:true});
    this.active = this.doc.activeElement === this.input;
    this.state(this.active);
    return this.active;
  }

  close(restoreFocus = false) {
    if (!this.active) return false;
    if (!this.composing) this.record();
    this.active = false;
    this.composing = false;
    for (const code of this.forwarded || []) this.forward({type:'keyup',key:code,code});
    this.forwarded?.clear();
    this.input.blur();
    if (restoreFocus) this.doc.getElementById('input')?.focus({preventScroll:true});
    this.reset();
    this.state(false);
    void this.flush();
    return true;
  }

  boundary() {
    if (this.composing) return;
    this.record();
    this.reset();
    void this.flush();
  }

  specialInput(type, completed = false) {
    if (type === 'insertParagraph' || type === 'insertLineBreak') {
      if (completed) this.input.value = sentinel+this.value().replace(/\n$/,'');
      this.special({key:'Enter'});
      return true;
    }
    if (type === 'deleteContentForward') {
      this.special({key:'Delete'});
      return true;
    }
    if (type === 'deleteContentBackward' && !(completed ? this.seen : this.value()) && !this.value()) {
      this.special({erase:1});
      return true;
    }
    return false;
  }

  special(edit) {
    this.record();
    const last = this.edits.at(-1);
    if (edit.erase && last?.erase && !last.text && !last.key && last.erase < 256) last.erase++;
    else this.edits.push(edit);
    this.reset();
    this.schedule();
  }

  paste(text) {
    if (!text) return;
    if (text.length > 8000 || (this.active && this.input.value.length -
        (this.input.selectionEnd-this.input.selectionStart) + text.length > 8001)) {
      this.error('Paste up to 8,000 characters at a time.');
      return;
    }
    if (this.active) {
      this.input.setRangeText(text,this.input.selectionStart,this.input.selectionEnd,'end');
      this.seen = this.value();
    } else {
      this.edits.push({text});
    }
    this.schedule();
  }

  record() {
    if (this.composing) return;
    const value = this.value();
    const edit = textEdit(this.recorded,value);
    if (edit.erase || edit.text) this.edits.push(edit);
    const suffix = graphemes(value).slice(-192).join('');
    if (suffix !== value) {
      this.input.value = sentinel+suffix;
      this.input.setSelectionRange(this.input.value.length,this.input.value.length);
    }
    this.recorded = suffix;
    this.seen = suffix;
  }

  schedule() {
    if (this.signal.aborted) return;
    this.queuedAt ||= Date.now();
    clearTimeout(this.timer);
    this.timer = setTimeout(() => void this.flush(),Math.max(0,Math.min(115,240-(Date.now()-this.queuedAt))));
  }

  async flush() {
    clearTimeout(this.timer);
    this.queuedAt = 0;
    if (this.active && !this.composing) this.record();
    if (this.sending) return this.sending;
    if (!this.edits.length || this.signal.aborted) return;
    this.sending = (async () => {
      try {
        while (this.edits.length && !this.signal.aborted) {
          let bytes = 0;
          let count = 0;
          for (const edit of this.edits.slice(0,32)) {
            bytes += encoder.encode(edit.text || '').length;
            if (bytes > 32768) break;
            count++;
          }
          if (!count) throw Error('Remote keyboard batch is too large');
          await this.send(this.edits.splice(0,count));
        }
      } catch {
        if (!this.signal.aborted) {
          this.edits.length = 0;
          this.reset();
          this.close();
          this.error('Remote typing stopped because the PC did not confirm the input.');
        }
      }
    })();
    try { await this.sending; }
    finally {
      this.sending = null;
      if (this.edits.length) this.schedule();
    }
  }
}
