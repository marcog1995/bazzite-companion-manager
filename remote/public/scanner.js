// Preview and image imports use the same local decoder, off the UI thread.
async function qrDecoder() {
  if (typeof Worker === 'function') {
    let worker;
    try { worker = new Worker(new URL('./qr-worker.js',document.baseURI)); }
    catch { /* Use the same decoder on the main thread if workers are unavailable. */ }
    if (worker) {
      let pending, sequence = 0, broken = false;
      worker.onmessage = ({data}) => {
        if (pending?.id !== data.id) return;
        const {resolve,reject} = pending;
        pending = null;
        if (data.error) reject(Error('The QR decoder could not read this image.'));
        else resolve(data.code);
      };
      worker.onerror = event => {
        event.preventDefault();
        broken = true;
        pending?.reject(Error('The QR decoder could not start.'));
        pending = null;
      };
      return {
        read(image,enhance,inversionAttempts) {
          if (broken) return Promise.reject(Error('The QR decoder is unavailable.'));
          pending?.resolve(null);
          const id = ++sequence;
          return new Promise((resolve,reject) => {
            pending = {id,resolve,reject};
            const {data,width,height} = image;
            worker.postMessage({id,pixels:data.buffer,width,height,enhance,inversionAttempts},[data.buffer]);
          });
        },
        close() { pending?.resolve(null); pending=null; worker.terminate(); },
      };
    }
  }
  await import('./vendor/jsQR-1.4.0.js');
  return {
    async read({data,width,height},_enhance,inversionAttempts) {
      await new Promise(resolve=>setTimeout(resolve,0));
      return globalThis.jsQR(data,width,height,{inversionAttempts})?.data || null;
    },
    close() {},
  };
}

export async function scanInvitation(decode, signal) {
  if (signal.aborted) return null;
  const dialog = document.createElement('dialog');
  const video = document.createElement('video');
  const status = document.createElement('p');
  const controls = document.createElement('div');
  const canvas = document.createElement('canvas');
  const context = canvas.getContext('2d', {willReadFrequently:true});
  const hasCamera = globalThis.isSecureContext && typeof navigator.mediaDevices?.getUserMedia === 'function';
  const fallback = 'Take a photo or choose an image of the pairing QR code.';
  if (!context) throw Error('This browser cannot read QR images. Use the pairing link and code.');

  dialog.className = 'card scanner';
  dialog.setAttribute('aria-label', 'Scan the Manager pairing QR code');
  video.muted = video.playsInline = video.autoplay = true;
  video.hidden = !hasCamera;
  controls.className = 'toolbar';
  status.setAttribute('role', 'status');
  status.textContent = hasCamera ? 'Waiting for camera access…' : fallback;

  let stream, timer, decoder, cameraRequest = 0, imageRequest = 0;
  let finish;
  const result = new Promise(resolve => { finish = resolve; });
  const stop = () => dialog.close();
  function stopCamera() {
    cameraRequest++;
    clearTimeout(timer);
    if (stream) {
      stream.getTracks().forEach(track => track.stop());
      stream = undefined;
      video.srcObject = null;
    }
    video.hidden = true;
  }
  async function inspect(source, region, max, inversionAttempts, enhance = false) {
    const [x,y,width,height] = region;
    const scale = Math.min(1, max / Math.max(width,height));
    const w = Math.max(1,Math.round(width*scale));
    const h = Math.max(1,Math.round(height*scale));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    context.fillStyle = '#fff';
    context.fillRect(0,0,w,h);
    context.drawImage(source,x,y,width,height,0,0,w,h);
    decoder ||= qrDecoder();
    return (await decoder).read(context.getImageData(0,0,w,h),enhance,inversionAttempts);
  }
  function accept(code) {
    if (!code) return false;
    try {
      if (!code.includes('#pair=')) throw Error('This QR code is not a BSM Remote pairing invitation.');
      const invitation = decode(code);
      if (!invitation.code) throw Error('This link has no pairing code. Enter the code provided by the Manager.');
      finish(invitation);
    } catch (error) {
      status.textContent = error.message;
    }
    return true;
  }
  async function startCamera() {
    if (stream) stopCamera();
    const request = ++cameraRequest;
    status.textContent = 'Waiting for camera access…';
    try {
      const camera = navigator.mediaDevices.getUserMedia({audio:false,video:{
        facingMode:{ideal:'environment'}, width:{ideal:1280}, height:{ideal:720}
      }}).then(media => {
        if (!dialog.open || request !== cameraRequest) {
          media.getTracks().forEach(track => track.stop());
          return;
        }
        stream = media;
      });
      await camera;
      if (!dialog.open || request !== cameraRequest) return;
      video.hidden = false;
      video.srcObject = stream;
      const track = stream.getVideoTracks()[0];
      if (track?.getCapabilities?.()?.focusMode?.includes('continuous')) {
        void track.applyConstraints({advanced:[{focusMode:'continuous'}]}).catch(()=>{});
      }
      status.textContent = 'Waiting for a camera picture…';
      timer = setTimeout(() => {
        stopCamera();
        status.textContent = 'The camera did not deliver a picture. ' + fallback;
      },8000);
      await video.play();
      if (!dialog.open || request !== cameraRequest) return;
      clearTimeout(timer);
      status.textContent = 'Point the camera at the QR code in the Manager.';
      async function frame() {
        if (!dialog.open || request !== cameraRequest) return;
        try {
          if (video.readyState >= 2 && video.videoWidth) {
            const code = await inspect(video,[0,0,video.videoWidth,video.videoHeight],1280,'attemptBoth');
            if (!dialog.open || request !== cameraRequest) return;
            accept(code);
          }
          timer = setTimeout(frame,180);
        } catch {
          stopCamera();
          status.textContent = 'Live scanning stopped. ' + fallback;
        }
      }
      frame();
    } catch (error) {
      if (!dialog.open || request !== cameraRequest) return;
      stopCamera();
      status.textContent = (error.name === 'NotAllowedError' ? 'Camera access was denied. ' :
        'Could not open the camera. ') + fallback;
    }
  }
  function button(label, action) {
    const control = document.createElement('button');
    control.type = 'button';
    control.className = 'btn';
    control.textContent = label;
    control.onclick = action;
    return control;
  }
  function picker(label, capture) {
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';
    input.hidden = true;
    input.dataset.qrImage = capture ? 'photo' : 'file';
    if (capture) input.setAttribute('capture','environment');
    input.addEventListener('cancel',() => {
      delete dialog.dataset.picking;
      status.textContent = fallback;
    });
    input.addEventListener('change',async () => {
      delete dialog.dataset.picking;
      const file = input.files?.[0];
      input.value = '';
      if (!file?.size) {
        status.textContent = 'No photo or image was received. Open the picker and try again.';
        return;
      }
      const request = ++imageRequest;
      if (file.size > 20 * 1024 * 1024) {
        status.textContent = 'Choose a QR image smaller than 20 MB.';
        return;
      }
      status.textContent = 'Reading the QR image on this device…';
      const url = URL.createObjectURL(file);
      const image = new Image();
      try {
        await new Promise((resolve,reject) => {
          image.onload = resolve;
          image.onerror = () => reject(Error(/heic|heif/i.test(file.type+' '+file.name) ?
            'This browser cannot open that HEIC or HEIF image. Choose a JPEG, PNG or screenshot.' :
            'The browser could not open this image. Choose a supported image or take a new photo.'));
          image.src = url;
        });
        const width = image.naturalWidth, height = image.naturalHeight;
        if (!width || !height || width*height>65_000_000) throw Error('Choose an image up to 65 megapixels.');
        const w = Math.ceil(width*.6), h = Math.ceil(height*.6);
        const whole = [0,0,width,height];
        const attempts = [[whole,1600,false], [[(width-w)/2,(height-h)/2,w,h],1800,false],
          [whole,2200,true]];
        if (width>1600 || height>1600) for (const y of [0,height-h]) for (const x of [0,width-w]) {
          attempts.push([[x,y,w,h],1800,true]);
        }
        for (const [region,max,contrast] of attempts) {
          if (!dialog.open || request !== imageRequest) return;
          const code = await inspect(image,region,max,'attemptBoth',contrast);
          if (!dialog.open || request !== imageRequest || accept(code)) return;
        }
        status.textContent = 'No QR code found. Move closer and include the full white border.';
      } catch (error) {
        if (dialog.open && request === imageRequest) status.textContent = error.message || 'The QR decoder could not read this image.';
      } finally {
        image.removeAttribute('src');
        URL.revokeObjectURL(url);
      }
    });
    const open = () => {
      stopCamera();
      imageRequest++;
      dialog.dataset.picking = '';
      input.click();
    };
    controls.append(button(label,open),input);
    return open;
  }

  if (hasCamera) controls.append(button('Use live camera',() => {
    imageRequest++;
    delete dialog.dataset.picking;
    void startCamera();
  }));
  const photo = picker('Take QR photo',true);
  picker('Choose QR image',false);
  controls.append(button('Cancel',stop));
  dialog.append(status,video,controls);
  document.body.append(dialog);
  dialog.addEventListener('close',() => finish(null),{once:true});
  signal.addEventListener('abort',stop,{once:true});
  dialog.showModal();
  if (hasCamera) void startCamera();
  else if (matchMedia('(any-pointer:coarse)').matches || /iPhone|iPad|Android/.test(navigator.userAgent)) photo();
  try {
    return await result;
  } finally {
    stopCamera();
    imageRequest++;
    void decoder?.then(value=>value.close()).catch(()=>{});
    signal.removeEventListener('abort',stop);
    if (dialog.open) dialog.close();
    dialog.remove();
  }
}
