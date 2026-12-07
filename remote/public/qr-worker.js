// jsQR 1.4.0 by Cosmo Wolfe, Apache-2.0.
importScripts('./vendor/jsQR-1.4.0.js');

self.onmessage = ({data:{id,pixels,width,height,enhance,inversionAttempts}}) => {
  try {
    const bytes = new Uint8ClampedArray(pixels);
    if (enhance) {
      // An inexpensive contrast stretch helps shaded or low-contrast photos.
      const levels = new Uint32Array(256);
      for (let i=0;i<bytes.length;i+=4) {
        const gray = (bytes[i]*77+bytes[i+1]*150+bytes[i+2]*29)>>8;
        bytes[i]=bytes[i+1]=bytes[i+2]=gray;
        levels[gray]++;
      }
      const cutoff = width*height*.04;
      let low=0, high=255, count=0;
      while (low<255 && (count+=levels[low])<cutoff) low++;
      count=0;
      while (high>0 && (count+=levels[high])<cutoff) high--;
      if (high-low>=6) for (let i=0;i<bytes.length;i+=4) {
        bytes[i]=bytes[i+1]=bytes[i+2]=(bytes[i]-low)*255/(high-low);
      }
    }
    const result = self.jsQR(bytes,width,height,{inversionAttempts});
    self.postMessage({id,code:result?.data || null});
  } catch {
    self.postMessage({id,error:true});
  }
};
