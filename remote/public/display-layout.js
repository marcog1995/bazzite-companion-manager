/* Shared by KDE Manager, LAN Web and BSM Remote. Positions use KScreen logical pixels. */
(() => {
  const svgNS = 'http://www.w3.org/2000/svg';
  const position = /^(-?\d+),(-?\d+)$/;
  const resolution = /^(\d{1,5})x(\d{1,5})(?:@|$)/;
  const limit = 99999;
  const clamp = value => Math.max(-limit, Math.min(limit, Math.round(value)));

  function geometry(id, output, live = {}) {
    const mode = live.modes?.find(mode => mode.value === output.mode);
    const dimensions = (mode?.resolution || output.mode || live.currentMode || '').match(resolution);
    const scale = Number(output.scale || live.scale) || 1;
    const orientation = output.orientation || live.orientation;
    const rotated = orientation === 'left' || orientation === 'right';
    const width = Number(dimensions?.[1] || 1920), height = Number(dimensions?.[2] || 1080);
    const pos = String(output.position || live.position || '0,0').match(position);
    const liveSize = (!output.mode || output.mode === live.currentMode) && scale === Number(live.scale || 1) &&
      orientation === live.orientation ? live.logicalSize : null;
    return {id, x:Number(pos?.[1]) || 0, y:Number(pos?.[2]) || 0,
      w:Math.max(1,Math.ceil(liveSize?.[0] || (rotated ? height : width)/scale)),
      h:Math.max(1,Math.ceil(liveSize?.[1] || (rotated ? width : height)/scale)),
      primary:Boolean(output.primary), estimated:!dimensions, description:dimensions ?
        width + '×' + height + ' · ' + scale + '×' : 'Estimated size'};
  }

  function snap(dragged, others, x, y, distance) {
    distance = Math.min(distance, 96);
    let moveX = Infinity, moveY = Infinity;
    const closest = (candidate, existing) => Math.abs(candidate) <= distance &&
      Math.abs(candidate) < Math.abs(existing) ? candidate : existing;
    for (const other of others) {
      if (dragged.id === other.id) continue;
      if (y + dragged.h >= other.y - distance && y <= other.y + other.h + distance) {
        moveX = closest(Math.floor(other.x + (other.w - dragged.w)/2) - x, moveX);
        for (const edge of [other.x, other.x + other.w]) {
          moveX = closest(edge - x, moveX);
          moveX = closest(edge - (x + dragged.w), moveX);
        }
      }
      if (x + dragged.w >= other.x - distance && x <= other.x + other.w + distance) {
        moveY = closest(Math.floor(other.y + (other.h - dragged.h)/2) - y, moveY);
        for (const edge of [other.y, other.y + other.h]) {
          moveY = closest(edge - y, moveY);
          moveY = closest(edge - (y + dragged.h), moveY);
        }
      }
    }
    return [clamp(x + (Number.isFinite(moveX) ? moveX : 0)), clamp(y + (Number.isFinite(moveY) ? moveY : 0))];
  }

  function element(tag, attributes = {}, text = '') {
    const item = document.createElementNS(svgNS, tag);
    for (const [key,value] of Object.entries(attributes)) item.setAttribute(key,value);
    if (text) item.textContent = text;
    return item;
  }

  function render(svg, description, outputs, inventory, onMove, useSnap) {
    const active = [];
    const hidden = [];
    for (const [id, output] of Object.entries(outputs || {})) {
      if (!output.enabled) hidden.push(id);
      else active.push(geometry(id, output, inventory.find(item => item.name === id)));
    }
    svg.replaceChildren();
    const text = hidden.length ? 'Disabled: ' + hidden.join(', ') + '. ' : '';
    if (!active.length) {
      description.textContent = text + 'Enable a display to arrange it.';
      return;
    }
    const minX = Math.min(...active.map(d => d.x));
    const minY = Math.min(...active.map(d => d.y));
    const width = Math.max(...active.map(d => d.x+d.w)) - minX;
    const height = Math.max(...active.map(d => d.y+d.h)) - minY;
    const size = svg.viewBox.baseVal;
    const zoom = Math.min(size.width*.74/width, size.height*.72/height);
    const offsetX = (size.width-width*zoom)/2-minX*zoom;
    const offsetY = (size.height-height*zoom)/2-minY*zoom;
    const overlaps = active.some((a,i) => active.slice(i+1).some(b =>
      a.x < b.x+b.w && b.x < a.x+a.w && a.y < b.y+b.h && b.y < a.y+a.h));
    description.textContent = text + (active.some(d => d.estimated) ? 'Choose a resolution for outputs with estimated sizes. ' : '') +
      (overlaps ? 'Some displays overlap. ' : '') + 'Drag a display or use its arrow keys to move it.';

    for (const d of active) {
      const w = d.w*zoom, h = d.h*zoom;
      const title = d.id + (d.primary ? ' · Primary' : '');
      const group = element('g', {tabindex:0, class:'layout-output', role:'group',
        'aria-label':title+' · '+d.description+' · position '+d.x+', '+d.y});
      const move = (x,y) => group.setAttribute('transform','translate('+(x*zoom+offsetX)+' '+(y*zoom+offsetY)+')');
      move(d.x,d.y);
      group.append(element('title',{}, title+' · '+d.description),
        element('rect',{width:w,height:h,rx:Math.min(7,w/8,h/8),fill:d.primary?'#244f76':'#293b62',
          stroke:d.primary?'#98e6dc':'#99b3e8','stroke-width':3}),
        element('text',{x:w/2,y:h/2,'text-anchor':'middle',fill:'white',
          'font-size':Math.max(7,Math.min(20,w/(title.length*.65),h/4))},title));
      if (h > 78 && w > 100) group.append(element('text',{x:w/2,y:h/2+21,'text-anchor':'middle',
        fill:'#c4d2ec','font-size':13},d.description));
      let drag;
      group.onpointerdown = event => {
        if (drag || event.button !== 0) return;
        const matrix = svg.getScreenCTM();
        if (!matrix) return;
        const inverse = matrix.inverse();
        const point = new DOMPoint(event.clientX,event.clientY).matrixTransform(inverse);
        drag = {pointer:event.pointerId,inverse,point,preview:[d.x,d.y]};
        svg.append(group);
        group.setPointerCapture(event.pointerId);
        group.focus({preventScroll:true});
        event.preventDefault();
      };
      group.onpointermove = event => {
        if (drag?.pointer !== event.pointerId) return;
        const point = new DOMPoint(event.clientX,event.clientY).matrixTransform(drag.inverse);
        const x = d.x + (point.x-drag.point.x)/zoom, y = d.y + (point.y-drag.point.y)/zoom;
        if (Math.hypot(point.x-drag.point.x,point.y-drag.point.y) < 3 && !drag.moved) return;
        drag.moved = true;
        const distance = 14*Math.max(Math.abs(drag.inverse.a),Math.abs(drag.inverse.d))/zoom;
        drag.preview = useSnap() && !event.altKey ? snap(d,active,x,y,distance) : [clamp(x),clamp(y)];
        move(...drag.preview);
      };
      group.onpointerup = event => {
        if (drag?.pointer !== event.pointerId) return;
        const {preview,moved} = drag;
        drag = undefined;
        if (moved && (preview[0] !== d.x || preview[1] !== d.y)) onMove(d.id,...preview);
      };
      group.onlostpointercapture = group.onpointercancel = () => {
        if (!drag) return;
        drag = undefined;
        move(d.x,d.y);
      };
      group.onkeydown = event => {
        const direction = {ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
        if (!direction) return;
        event.preventDefault();
        const step = event.shiftKey ? 100 : 10;
        onMove(d.id,clamp(d.x+direction[0]*step),clamp(d.y+direction[1]*step));
        [...svg.children].find(item => item.dataset.layoutOutput === d.id)?.focus();
      };
      group.dataset.layoutOutput = d.id;
      svg.append(group);
    }
    if (overlaps) {
      const label = document.createElement('label');
      label.textContent = ' Bring display to front ';
      const list = document.createElement('select');
      list.add(new Option('Choose a display',''));
      for (const display of active) list.add(new Option(display.id,display.id));
      list.onchange = () => {
        const target = [...svg.children].find(group => group.dataset.layoutOutput === list.value);
        if (target) { svg.append(target); target.focus({preventScroll:true}); }
      };
      label.append(list);
      description.append(label);
    }
  }

  globalThis.BSMDisplayLayout = {geometry,snap,render};
})();
