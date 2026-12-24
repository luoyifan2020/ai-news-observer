"use strict";

const graphKinds = {domain:'领域概念', skill:'工程术语', news:'资讯'};
const desktopWorld = {width:960, height:475};

function compactLayout(graph, availableWidth) {
  const width = Math.max(310,availableWidth);
  const terms = ['domain','skill'].map(kind => graph.nodes.filter(node => node.kind === kind && node.id !== graph.center));
  const news = graph.nodes.filter(node => node.kind === 'news');
  const termHeight = Math.max(223,...terms.map(list => 25+list.length*44));
  const articleStart = termHeight+22;
  const height = news.length ? articleStart+52*(Math.ceil(news.length/3)-1)+35 : termHeight+22;
  const points = new Map([[graph.center,{x:width/2,y:termHeight/2}]]);
  terms.forEach((list,column) => {
    const x = width*(column ? .82 : .18);
    list.forEach((node,index) => points.set(node.id,{x,y:termHeight/2+(index-(list.length-1)/2)*44}));
  });
  news.forEach((node,index) => {
    const row = Math.floor(index/3);
    const col = index%3;
    const n = Math.min(3,news.length-row*3);
    points.set(node.id,{x:width*(col+1)/(n+1),y:articleStart+row*52});
  });
  return {world:{width,height},points};
}

function layoutRelations(graph, availableWidth) {
  if (availableWidth < 620) return compactLayout(graph,availableWidth);
  const points = new Map([[graph.center,{x:480,y:188}]]);
  for (const kind of ['domain','skill']) {
    const peers = graph.nodes.filter(node => node.kind === kind && node.id !== graph.center);
    const columns = Math.ceil(peers.length/4);
    peers.forEach((node,index) => {
      const col = Math.floor(index/4);
      const row = index%4;
      const rows = Math.min(4,peers.length-col*4);
      const shift = columns === 1 ? 0 : col*146;
      const x = kind === 'domain' ? 136+shift : 824-shift;
      const y = rows === 1 ? 174 : 63+row*(220/(rows-1));
      points.set(node.id,{x,y});
    });
  }
  const news = graph.nodes.filter(node => node.kind === 'news');
  news.forEach((node,index) => {
    const row = Math.floor(index/5);
    const columns = Math.min(5,news.length-row*5);
    const col = index%5;
    points.set(node.id,{x:(desktopWorld.width/(columns+1))*(col+1),y:news.length > 5 ? 350+row*72 : 383});
  });
  return {world:desktopWorld,points};
}

class RelationGraph {
  constructor(viewport, graph) {
    this.viewport = viewport;
    this.canvas = viewport.querySelector('canvas');
    this.layer = viewport.querySelector('.graph-nodes');
    this.graph = graph;
    this.center = graph.center;
    this.edges = graph.edges;
    this.buttons = new Map();
    this.offset = {x:0,y:0};
    this.zoom = 1;
    this.highlight = '';
    this.drag = null;
    this.mountNodes(graph.nodes);
    this.resize = new ResizeObserver(() => this.draw());
    this.resize.observe(viewport);
    this.attach();
    this.draw();
  }

  mountNodes(nodes) {
    for (const node of nodes) {
      const button = document.createElement('button');
      const caption = document.createElement('span');
      const detail = document.createElement('small');
      const kind = graphKinds[node.kind];
      button.type = 'button';
      button.className = `graph-node graph-node-${node.kind}`;
      button.title = `${node.label} · ${kind}${node.category ? ` · ${node.category}` : ''}`;
      button.setAttribute('aria-label', `${node.label}，${kind}${node.category ? `，${node.category}` : ''}`);
      if (node.kind === 'news') button.dataset.news = node.id;
      else button.dataset.networkTerm = node.id;
      if (node.id === this.center) {
        button.classList.add('is-center');
        button.setAttribute('aria-current','true');
      }
      caption.textContent = node.label;
      detail.textContent = node.kind === 'news' ? node.day || kind : node.category || kind;
      button.append(caption,detail);
      button.addEventListener('pointerenter',() => this.emphasize(node.id));
      button.addEventListener('pointerleave',() => this.emphasize(''));
      button.addEventListener('focus',() => this.emphasize(node.id));
      button.addEventListener('blur',() => this.emphasize(''));
      this.layer.append(button);
      this.buttons.set(node.id,button);
    }
  }

  attach() {
    this.viewport.addEventListener('pointerdown',event => {
      if (event.button !== 0 || event.target.closest('button') || this.drag) return;
      this.drag = {id:event.pointerId,x:event.clientX,y:event.clientY};
      this.viewport.setPointerCapture(event.pointerId);
      this.viewport.classList.add('is-panning');
    });
    this.viewport.addEventListener('pointermove',event => {
      if (!this.drag || event.pointerId !== this.drag.id) return;
      this.offset.x += event.clientX-this.drag.x;
      this.offset.y += event.clientY-this.drag.y;
      this.drag.x = event.clientX;
      this.drag.y = event.clientY;
      this.draw();
    });
    for (const type of ['pointerup','pointercancel','lostpointercapture']) {
      this.viewport.addEventListener(type,event => {
        if (event.pointerId !== this.drag?.id) return;
        this.drag = null;
        this.viewport.classList.remove('is-panning');
      });
    }
    this.viewport.addEventListener('wheel',event => {
      if (!event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      this.adjust(event.deltaY < 0 ? 'in' : 'out');
    },{passive:false});
  }

  adjust(action) {
    if (action === 'fit') {
      this.zoom = 1;
      this.offset = {x:0,y:0};
    } else {
      this.zoom = Math.min(2.4,Math.max(.60,this.zoom*(action === 'in' ? 1.22 : 1/1.22)));
    }
    this.draw();
  }

  emphasize(id) {
    this.highlight = id;
    const neighbors = new Set([id]);
    for (const edge of this.edges) {
      if (edge.from === id) neighbors.add(edge.to);
      if (edge.to === id) neighbors.add(edge.from);
    }
    for (const [node,button] of this.buttons) button.classList.toggle('is-muted',Boolean(id) && !neighbors.has(node));
    this.draw();
  }

  draw() {
    const width = this.viewport.clientWidth;
    const height = this.viewport.clientHeight;
    if (!width || !height) return;
    if (width !== this.layoutWidth) {
      this.viewport.classList.toggle('is-compact',width < 620);
      this.layout = layoutRelations(this.graph,width);
      this.layoutWidth = width;
    }
    const pixelRatio = Math.min(2,window.devicePixelRatio || 1);
    if (this.canvas.width !== Math.round(width*pixelRatio) || this.canvas.height !== Math.round(height*pixelRatio)) {
      this.canvas.width = Math.round(width*pixelRatio);
      this.canvas.height = Math.round(height*pixelRatio);
    }
    const ctx = this.canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(pixelRatio,0,0,pixelRatio,0,0);
    ctx.clearRect(0,0,width,height);
    const {world,points} = this.layout;
    const scale = Math.min(width/world.width,height/world.height)*this.zoom;
    const frame = new Map();
    for (const [id,point] of points) {
      const x = width/2+(point.x-world.width/2)*scale+this.offset.x;
      const y = height/2+(point.y-world.height/2)*scale+this.offset.y;
      const node = this.buttons.get(id);
      frame.set(id,{x,y});
      node.style.left = `${x}px`;
      node.style.top = `${y}px`;
      node.style.setProperty('--node-scale',Math.min(1.36,Math.max(.55,scale+.10)));
    }
    const colors = {term:'#6b83c5', shared:'#9cabc5', news:'#6c9fa0'};
    for (const edge of this.edges) {
      const from = frame.get(edge.from);
      const to = frame.get(edge.to);
      if (!from || !to) continue;
      const touches = !this.highlight || edge.from === this.highlight || edge.to === this.highlight;
      ctx.strokeStyle = colors[edge.kind];
      ctx.globalAlpha = touches ? .88 : .20;
      ctx.lineWidth = edge.kind === 'term' ? 1.65 : 1.25;
      ctx.setLineDash(edge.kind === 'shared' ? [5,5] : []);
      ctx.beginPath();
      ctx.moveTo(from.x,from.y);
      if (edge.kind === 'news') {
        const middle = (from.y+to.y)/2;
        ctx.bezierCurveTo(from.x,middle,to.x,middle,to.x,to.y);
      } else {
        ctx.lineTo(to.x,to.y);
      }
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  destroy() {
    this.resize.disconnect();
  }
}
