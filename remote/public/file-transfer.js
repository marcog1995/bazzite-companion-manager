import {connectionAddress, request} from './model.js';

const fileId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),
  byte => byte.toString(16).padStart(2, '0')).join('');

function size(bytes) {
  const unit = ['B','KiB','MiB','GiB'][Math.min(3, Math.floor(Math.log(Math.max(1,bytes)) / Math.log(1024)))];
  return new Intl.NumberFormat(undefined,{maximumFractionDigits:1}).format(bytes / 1024 ** ['B','KiB','MiB','GiB'].indexOf(unit)) + ' ' + unit;
}

function upload(pc, item, progress, setRequest) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const params = new URLSearchParams({id:item.id,name:item.file.name});
    xhr.open('POST', connectionAddress(pc.endpoint) + '/bcm/v1/file-upload?' + params);
    xhr.responseType = 'json';
    xhr.setRequestHeader('Content-Type','application/octet-stream');
    xhr.setRequestHeader('X-BCM-Remote','1');
    xhr.setRequestHeader('Authorization','Bearer ' + pc.device + '.' + pc.token);
    // Adding upload listeners also requests CORS preflight where appropriate.
    xhr.upload.addEventListener('progress', event => { if (event.lengthComputable) progress(event.loaded); });
    xhr.addEventListener('load', () => xhr.status === 200 && xhr.response?.state === 'completed'
      ? resolve(xhr.response) : reject(Error(xhr.response?.error || 'The PC did not accept this file.')));
    xhr.addEventListener('error', () => reject(Error('Connection interrupted. Send the file again to retry.')));
    xhr.addEventListener('abort', () => reject(new DOMException('Transfer cancelled.', 'AbortError')));
    setRequest(xhr);
    xhr.send(item.file);
  });
}

export function filePanels(pc, state, h, node) {
  const action = (label, callback, options = {}) => node('button', {class:'btn', type:'button',
    onclick:callback, ...options}, label);
  const title = text => node('h2',{},text);
  const box = (heading, ...children) => node('section',{class:'card stack'},title(heading),children);
  const controls = (...children) => node('div',{class:'row'},children);
  const note = (text, attrs={}) => node('p',{class:'small',...attrs},text);
  const list = node('div',{class:'stack'});
  const incoming = box('Incoming Files', list);
  incoming.id = 'incoming-files';
  incoming.tabIndex = -1;
  const output = node('output',{'aria-live':'polite',class:'small'});
  const send = box('Send Files');
  const selected = node('div',{class:'stack'});
  const chooser = node('input',{type:'file',multiple:'',id:'transfer-files'});
  const items = [];
  let xhr;
  let running = false;
  let cancelled = false;
  let closePreview;
  let online, renderedFiles, allowed;

  function refresh(payload) {
    const {fileTransfer, incomingFiles} = payload;
    const connected = payload.connection === 'Online';
    if (online === connected && renderedFiles === incomingFiles && allowed === fileTransfer) return;
    online = connected;
    renderedFiles = incomingFiles;
    allowed = fileTransfer;
    const previouslyFocused = list.contains(document.activeElement) ? document.activeElement.dataset.fileAction : '';
    send.hidden = !fileTransfer;
    start.disabled = !online || running || !items.length;
    if (!fileTransfer) {
      xhr?.abort();
      closePreview?.();
      list.replaceChildren(note('Enable File Transfer for this device in the Manager.'));
    } else if (!online) {
      list.replaceChildren(note('Connect to the PC to see incoming files.'));
    } else {
      const current = incomingFiles || [];
      list.replaceChildren(...(current.length ? current.map(file => {
        const download = action(file.delivered?'Download again':'Download', () => downloadFile(file,download), {'data-file-action':file.id});
        const decline = action('Decline', async () => {
          decline.disabled = true;
          try {
            await request(pc,'file-decline',{id:file.id});
            await h.filesChanged();
          } catch (error) {
            output.textContent = error.message;
            decline.disabled = false;
          }
        }, {'data-file-action':file.id+'-decline'});
        return node('div',{class:'file-row'},
          node('div',{},node('strong',{},file.name),note(size(file.size)+' · '+
            new Date(file.created*1000).toLocaleString()+(file.delivered?' · Download sent':' · Ready to Download'))),
          controls(download,decline));
      }) : [note('No files ready to download.')]));
      if (previouslyFocused) [...list.querySelectorAll('button')].find(
        button => button.dataset.fileAction === previouslyFocused)?.focus({preventScroll:true});
    }
  }

  function downloadFile(file, button) {
    closePreview?.();
    const release = h.holdUpdate?.();
    const controller = new AbortController();
    const origin = connectionAddress(pc.endpoint);
    const dialog = node('dialog',{class:'file-preview','aria-labelledby':'file-preview-title'});
    const status = note('',{'aria-live':'polite'});
    const preview = node('div',{class:'file-preview-body'});
    const close = action('Back to BCM Remote',() => dialog.close());
    const dismiss = () => dialog.close();
    closePreview = dismiss;
    let previewURL, prepared, attachment;
    const canShare = typeof navigator.share === 'function' && typeof navigator.canShare === 'function';
    const picker = typeof window.showSaveFilePicker === 'function';
    const formats = {jpg:'image/jpeg',jpeg:'image/jpeg',png:'image/png',gif:'image/gif',
      webp:'image/webp',avif:'image/avif',pdf:'application/pdf'};
    const type = formats[file.name.split('.').at(-1).toLowerCase()];
    const canPreview = type && file.size <= 16*1024**2;
    async function filePath(previewOnly = false) {
      if (location.origin !== origin) throw Error('Open BCM Remote directly from the paired PC to download files.');
      const reply = await request(pc,'file-ticket',{id:file.id,purpose:previewOnly?'preview':'save'},fetch,controller.signal);
      const path = '/bcm/v1/file-download/'+file.id;
      if (reply.path !== path) throw Error('The PC returned an invalid download.');
      return path;
    }
    async function fileBody(previewOnly) {
      const response = await fetch(await filePath(previewOnly),{
        signal:controller.signal,cache:'no-store',redirect:'error',
      });
      if (!response.ok || !response.body) throw Error('The PC could not send this file.');
      return response.body;
    }

    function startAttachment(path) {
      // Keep any browser document preview inside the sandboxed download frame.
      const frame = document.getElementById('bcm-file-download-frame') ||
        node('iframe',{id:'bcm-file-download-frame',name:'bcm-file-download-frame',hidden:'',
          sandbox:'allow-downloads allow-same-origin',title:'File download'});
      if (!frame.isConnected) document.body.append(frame);
      const link = node('a',{href:path,target:frame.name,download:file.name,hidden:''});
      dialog.append(link);
      link.click();
      link.remove();
      status.textContent = 'Check your browser’s Downloads. If needed, tap Share or Save File again.';
    }

    const save = action('Share or Save File',async () => {
      // A repeated tap can start the authorized attachment synchronously on
      // browsers that require the user activation to survive the ticket request.
      if (attachment && performance.now() < attachment.validUntil) {
        startAttachment(attachment.path);
        return;
      }
      save.disabled = true;
      status.textContent = '';
      try {
        if (prepared && canShare && navigator.canShare({files:[prepared]})) {
          try {
            await navigator.share({files:[prepared]});
            return;
          } catch (error) {
            if (error.name === 'AbortError') return;
          }
        }
        if (picker) {
          let handle;
          try {
            handle = await window.showSaveFilePicker({suggestedName:file.name.replace(/^\.+/,'') || 'download'});
          } catch (error) {
            if (error.name !== 'SecurityError') throw error;
          }
          if (controller.signal.aborted) return;
          if (handle) {
            const stream = await fileBody(false);
            const writable = await handle.createWritable();
            await stream.pipeTo(writable,{signal:controller.signal});
            status.textContent = 'File saved.';
            return;
          }
        }
        const path = await filePath();
        if (controller.signal.aborted) return;
        attachment = {path,validUntil:performance.now()+60_000};
        startAttachment(path);
      } catch (error) {
        if (error.name !== 'AbortError') status.textContent = error.message;
      } finally { save.disabled = false; }
    });

    dialog.append(node('header',{class:'toolbar spread'},
      node('h2',{id:'file-preview-title'},file.name),close),
      note(size(file.size)),preview,status,controls(save));
    dialog.addEventListener('close',() => {
      controller.abort();
      if (previewURL) URL.revokeObjectURL(previewURL);
      dialog.remove();
      if (closePreview === dismiss) closePreview = undefined;
      release?.();
      if (button.isConnected) button.focus({preventScroll:true});
      else if (incoming.isConnected) incoming.focus({preventScroll:true});
    },{once:true});
    document.body.append(dialog);
    dialog.showModal();
    close.focus({preventScroll:true});

    if (!canPreview && (!canShare || file.size>16*1024**2)) {
      preview.append(note('This file has no in-app preview. You can save it from here.'));
      return;
    }
    save.disabled = true;
    void (async () => {
      status.textContent = 'Preparing file…';
      try {
        const stream = await fileBody(true);
        const reader = stream.getReader(), parts = [];
        let bytes = 0;
        while (true) {
          const {done,value} = await reader.read();
          if (done) break;
          bytes += value.byteLength;
          if (bytes > file.size) {
            await reader.cancel();
            throw Error('The PC returned an invalid file size.');
          }
          parts.push(value);
        }
        if (bytes !== file.size) throw Error('The downloaded file is incomplete.');
        if (controller.signal.aborted) return;
        prepared = new File(parts,file.name,{type:type||'application/octet-stream'});
        if (canPreview) {
          previewURL = URL.createObjectURL(prepared);
          if (type.startsWith('image/')) {
            preview.append(node('img',{src:previewURL,alt:file.name}));
          } else {
            preview.append(node('iframe',{src:previewURL,sandbox:'',title:'PDF preview'}),
              note('If your browser cannot display this PDF, use Share or Save File.'));
          }
        }
        status.textContent = '';
      } catch (error) {
        if (!controller.signal.aborted) status.textContent = error.message;
      } finally { save.disabled = false; }
    })();
  }

  function renderSelection() {
    start.disabled = !online || running || !items.length;
    cancel.hidden = !running;
    chooser.disabled = running;
    selected.replaceChildren(...items.map(item => node('div',{class:'file-row'},
      node('div',{},node('strong',{},item.file.name),note(size(item.file.size))),
      action('Remove', () => { items.splice(items.indexOf(item),1); renderSelection(); h.editorChanged?.(); },
        {disabled:running}))));
  }

  const start = action('Send Files', async () => {
    running = true;
    cancelled = false;
    const release = h.holdUpdate?.();
    renderSelection();
    try {
      for (const item of [...items]) {
        if (cancelled) break;
        output.textContent = 'Sending ' + item.file.name + '…';
        const reply = await upload(pc,item,loaded => {
          output.textContent = item.file.name + ' · ' + size(loaded) + ' / ' + size(item.file.size) +
            (item.file.size ? ' · ' + Math.floor(100*loaded/item.file.size) + '%' : '');
        },request => { xhr = request; });
        items.splice(items.indexOf(item),1);
        output.textContent = 'Saved on the PC as ' + reply.name + '.';
      }
      if (!items.length) output.textContent = 'Files saved on the PC.';
    } catch (error) {
      output.textContent = error.message;
    } finally {
      xhr = undefined;
      running = false;
      renderSelection();
      h.editorChanged?.();
      release?.();
    }
  },{disabled:true});
  const cancel = action('Cancel', () => { cancelled = true; xhr?.abort(); });
  chooser.addEventListener('change', () => {
    for (const file of chooser.files) items.push({id:fileId(),file});
    chooser.value = '';
    renderSelection();
    h.editorChanged?.();
  });
  send.append(node('label',{for:'transfer-files'},'Choose files'),chooser,selected,controls(start,cancel));
  renderSelection();
  const panel = node('div',{class:'stack',id:'file-transfer-panel',onfilechange:event => refresh(event.detail)},
    pc.mode === 'http' || pc.endpoint.startsWith('http:') ?
      note('Local HTTP sends files without encryption. Use Local HTTPS or Tailscale HTTPS for sensitive files.') : null,
    send,incoming,output,note('The PC sets the expiry when it sends a file. Downloads go to the browser’s Downloads folder or the location you choose.'),
    note('Each file can be up to 8 GiB. If a transfer is interrupted, start it again.'));
  Object.defineProperty(panel,'hasSelectedFiles',{get:() => items.length > 0});
  refresh(state);
  return panel;
}
