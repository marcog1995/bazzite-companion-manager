// jsQR 1.4.0 by Cosmo Wolfe, distributed under Apache-2.0.
export async function scanInvitation(decode, signal) {
  if (!globalThis.isSecureContext) {
    throw Error('In-browser camera scanning requires HTTPS. Scan the QR code with your phone’s Camera app, or use the pairing link and code.');
  }
  if (!navigator.mediaDevices?.getUserMedia) {
    throw Error('Camera access is unavailable. Use the pairing link and code.');
  }
  const dialog = document.createElement('dialog');
  const video = document.createElement('video');
  const status = document.createElement('p');
  const cancel = document.createElement('button');
  dialog.className = 'card scanner';
  dialog.setAttribute('aria-label', 'Scan the Manager pairing QR code');
  video.muted = video.playsInline = true;
  status.setAttribute('role', 'status');
  status.textContent = 'Waiting for camera access…';
  cancel.className = 'btn';
  cancel.textContent = 'Cancel';
  cancel.onclick = () => dialog.close();
  dialog.append(status, video, cancel);
  document.body.append(dialog);
  dialog.showModal();
  const stop = () => dialog.close();
  signal.addEventListener('abort', stop, {once:true});
  const closed = new Promise(resolve => dialog.addEventListener('close', () => resolve(null), {once:true}));
  let stream, timer;
  try {
    const camera = navigator.mediaDevices.getUserMedia({audio:false,
      video:{facingMode:{ideal:'environment'}, width:{ideal:1280}, height:{ideal:720}}}).then(result => {
      if (!dialog.open) result.getTracks().forEach(track => track.stop());
      else stream = result;
      return result;
    }).catch(() => { throw Error('Could not open the camera. Allow access or use the pairing link and code.'); });
    const ready = await Promise.race([closed, Promise.all([camera, import('./vendor/jsQR-1.4.0.js')])]);
    if (!ready || !dialog.open) return null;
    video.srcObject = stream;
    if (!await Promise.race([closed, video.play().then(() => true)])) return null;
    const canvas = document.createElement('canvas');
    const context = canvas.getContext('2d', {willReadFrequently:true});
    status.textContent = 'Point the camera at the QR code in the Manager.';
    const scan = new Promise((resolve, reject) => {
      function frame() {
        if (!dialog.open) return;
        try {
          if (video.readyState >= 2 && video.videoWidth) {
            const scale = Math.min(1, 960 / Math.max(video.videoWidth, video.videoHeight));
            const width = Math.round(video.videoWidth * scale);
            const height = Math.round(video.videoHeight * scale);
            if (canvas.width !== width || canvas.height !== height) {
              canvas.width = width;
              canvas.height = height;
            }
            context.drawImage(video, 0, 0, width, height);
            const pixels = context.getImageData(0, 0, width, height);
            const qr = globalThis.jsQR(pixels.data, width, height, {inversionAttempts:'dontInvert'});
            if (qr) {
              const invitation = decode(qr.data);
              if (invitation?.code) { resolve(invitation); return; }
              status.textContent = 'Use the QR code shown in this Manager’s BSM Remote section.';
            }
          }
          timer = setTimeout(frame, 180);
        } catch (error) { reject(error); }
      }
      frame();
    });
    return await Promise.race([closed, scan]);
  } finally {
    clearTimeout(timer);
    stream?.getTracks().forEach(track => track.stop());
    video.srcObject = null;
    signal.removeEventListener('abort', stop);
    dialog.close();
    dialog.remove();
  }
}
