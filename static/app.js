"use strict";

const screen = document.querySelector('#screen');
const detailDialog = document.querySelector('#detail-dialog');
const termDialog = document.querySelector('#term-dialog');
const manualDialog = document.querySelector('#manual-dialog');
const searchBox = document.querySelector('#global-q');
const state = {
  view: 'overview', overview: null, filters: {}, offset: 0, term: '', termQuery: '', termLayer: '', termOffset: 0,
  graphTrail: [], graphArticles: true,
  eventView: true, browseLanguage: '', browseOrder: 'domain', reportTopic: '', reportOffsets: {events:0, backfill:0},
  manualTopics: [...manualDialog.querySelector('[name="topic"]').options].map(option => option.value),
  reportDay: '', messages: [], context: null, asking: false, version: 0, polling: null,
};
const pages = new Set(['overview', 'reports', 'graph', 'ask', 'saved', 'queue', 'sources', 'help']);
const pageSize = 24;
const termPageSize = 50;
const topicLabels = {'AI for Science': 'AI 科研', 'AI for Biology': 'AI 生物学', 'AI医疗': 'AI 医疗',
  'AI制药': 'AI 制药', '资本和投融资': '投融资'};
const channelLabels = [['', '全部'], ['primary', '一手与研究'], ['media', '媒体与研报'], ['social', '社交线索']];
let toastTimer;
let activeGraph = null;

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, (char) => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[char]);
}

function num(value) {
  return Number(value || 0).toLocaleString('zh-CN');
}

function external(url, label, className = '') {
  if (!url || !/^https?:\/\//i.test(url)) return '';
  return `<a class="${esc(className)}" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>`;
}

function evidenceLinkLabel(row, directLabel) {
  return row.evidence === 'Google 新闻索引' ? '新闻索引' : directLabel;
}

function toast(text) {
  const element = document.querySelector('#toast');
  element.textContent = text;
  element.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { element.hidden = true; }, 3700);
}

async function api(path, data) {
  const options = data === undefined ? undefined : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data),
  };
  const response = await fetch(path, options);
  const value = await response.json();
  if (!response.ok) {
    const error = new Error(value.error || '请求失败');
    error.status = response.status;
    throw error;
  }
  return value;
}

function query(params) {
  return new URLSearchParams(Object.entries(params).filter(([,value]) => value !== '' && value != null)).toString();
}

function heading(title, description = '', tools = '') {
  return `<section class="titlebar"><div><h1>${esc(title)}</h1>${description ? `<p>${esc(description)}</p>` : ''}</div>${tools}</section>`;
}

function metric(name, value, detail) {
  return `<div class="metric"><div class="metric-name">${esc(name)}</div><strong>${esc(value)}</strong>${detail ? `<small>${esc(detail)}</small>` : ''}</div>`;
}

function noResults(title, text = '') {
  return `<div class="empty"><strong>${esc(title)}</strong>${esc(text)}</div>`;
}

function verificationBadge(value) {
  const style = value === '已核实一手' ? 'chip-green' : value === '仅二手转述' ? 'chip-secondary' : 'chip-warn';
  return `<span class="chip ${style}">${esc(value || '待核实')}</span>`;
}

function newsRow(row, {basis = 'event', index = null} = {}) {
  const headline = row.headline || row.title;
  const title = index === null ? headline : `[${index}] ${headline}`;
  const date = basis === 'added' ? row.added_day : row.event_day;
  const link = external(row.url, evidenceLinkLabel(row,'原文'), 'record-link') || external(row.source_url, '来源', 'record-link') ||
    '<span class="subtle" title="未提供链接" aria-label="未提供链接">—</span>';
  return `<tr class="news-row">
    <td class="record-date">${date ? `<time datetime="${esc(date)}">${esc(date)}</time>` : '<span class="subtle">未标注</span>'}</td>
    <td class="record-title"><button class="news-title" data-news="${esc(row.id)}">${esc(title)}</button>
      <div class="record-tags">${row.topic ? `<button class="topic-tag" data-topic="${esc(row.topic)}">${esc(row.topic_label || row.topic)}</button>` : ''}
        ${row.favorite ? '<span class="record-flag" title="已收藏" aria-label="已收藏">★</span>' : ''}
        ${row.follow_up ? `<span>跟踪 ${esc(row.follow_up)}</span>` : ''}
        ${row.event_members > 1 ? `<span title="在详情查看同一事件的报道">${num(row.event_members)} 条报道</span>` : ''}
        ${['草稿','已审核','已发布','待写'].includes(row.publish_status) ? `<span>${esc(row.publish_status)}</span>` : ''}
        ${row.matched_words?.length ? `<span>命中 ${esc(row.matched_words.slice(0,3).join('、'))}</span>` : ''}
        ${row.version ? `<span>${esc(row.version)}</span>` : ''}
        ${row.title_lang === 'original' ? '<span>外文原题</span>' : ''}</div></td>
    <td class="record-source"><span>${esc(row.source_label || row.source || '来源待补')}</span><small>${esc(row.tier)}</small></td>
    <td class="record-status">${verificationBadge(row.verification)}</td><td class="record-evidence">${link}</td>
  </tr>`;
}

function newsList(items, emptyTitle, emptyText, options = {}) {
  if (!items.length) return noResults(emptyTitle, emptyText);
  return `<div class="rowlist"><table class="news-table"><colgroup><col class="date-column"><col><col class="source-column"><col class="status-column"><col class="evidence-column"></colgroup>
    <thead><tr><th scope="col">${options.basis === 'added' ? '收录日期' : '发生日期'}</th><th scope="col">资讯</th>
      <th scope="col">信源</th><th scope="col">核实状态</th><th scope="col">证据</th></tr></thead>
    <tbody>${items.map((row, ix) => newsRow(row, {...options, index: options.citations ? ix + 1 : null})).join('')}</tbody></table></div>`;
}

function browseControls() {
  const language = [['','全部语言'],['zh','中文标题'],['original','外文原题']];
  return `<div class="browse-controls">
    <div class="segments" aria-label="标题语言">${language.map(([key,label]) =>
      `<button data-browse-language="${key}" aria-pressed="${state.browseLanguage === key}">${label}</button>`).join('')}</div>
    <div class="segments" aria-label="资讯排序">${[['domain','按领域'],['latest','按时间']].map(([key,label]) =>
      `<button data-browse-order="${key}" aria-pressed="${state.browseOrder === key}">${label}</button>`).join('')}</div></div>`;
}

function browseList(items, emptyTitle, emptyText, options = {}) {
  if (state.browseOrder !== 'domain' || !items.length) return newsList(items,emptyTitle,emptyText,options);
  const groups = new Map();
  for (const row of items) {
    const key = JSON.stringify([row.title_lang,row.topic]);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(row);
  }
  return [...groups.values()].map(rows => {
    const first = rows[0];
    const domain = first.topic_label || first.topic || '未分领域';
    const language = first.title_lang === 'zh' ? '中文标题' : '外文原题';
    return `<section class="news-domain-group"><h3>${esc(domain)}${state.browseLanguage ? '' : ` <small>${language}</small>`}</h3>
      ${newsList(rows,'','',options)}</section>`;
  }).join('');
}

function pagination(result, offset, count, action, unit = '条') {
  if (result.total <= count) return '';
  return `<div class="row-footer"><span>${num(offset + 1)}–${num(Math.min(offset + count, result.total))} / ${num(result.total)} ${unit}</span>
    <div><button class="button button-subtle" data-page="${action}" data-offset="${Math.max(0,offset-count)}" ${offset ? '' : 'disabled'}>上一页</button>
    <button class="button button-subtle" data-page="${action}" data-offset="${offset+count}" ${offset + count < result.total ? '' : 'disabled'}>下一页</button></div></div>`;
}

function selectInput(name, caption, options, selected) {
  return `<label>${esc(caption)}<select name="${esc(name)}">${options.map(([value,label]) =>
    `<option value="${esc(value)}" ${value === selected ? 'selected' : ''}>${esc(label)}</option>`).join('')}</select></label>`;
}

function filterForm() {
  const f = state.filters;
  const o = state.overview;
  const choices = (values, label) => [['',label], ...values.filter(Boolean).map(value => [value,topicLabels[value] || value])];
  return `<form id="filters" class="filters">
    ${o.history ? selectInput('origin','记录来源',[['','全部记录'],['飞书 Excel','飞书历史导入'],['本地采集','本地采集'],['手动添加','手动添加']],f.origin || '') : ''}
    ${selectInput('topic','领域',choices(o.topics.map(t => t.name),'所有领域'),f.topic)}
    ${selectInput('tier','信源分层',choices(o.tiers,'全部分层'),f.tier)}
    ${selectInput('verification','核实状态',choices(o.verification,'所有状态'),f.verification)}
    ${selectInput('basis','日期按照',[['event','发生日期'],['added','收录日期']],f.basis || 'event')}
    <label>起始<input type="date" name="start" aria-label="起始日期" value="${esc(f.start)}"></label>
    <label>截止<input type="date" name="end" aria-label="截止日期" value="${esc(f.end)}"></label>
    <button type="button" class="button button-subtle filter-clear" data-action="clear-filters">重置</button>
  </form>`;
}

function overviewAside(o) {
  const maxTrend = Math.max(1, ...o.trend.flatMap(t => [t.count,t.happened]));
  const maxTopic = Math.max(1, ...o.topics.map(t => t.count));
  return `<aside class="stack" aria-label="资料库统计">
    <section class="panel pad"><div class="section-heading"><h2>资讯趋势</h2><span class="subtle">近 14 天</span></div>
      <div class="chart">${o.trend.map(d => `<button data-added-day="${esc(d.day)}" title="${esc(d.day)} · 发生 ${num(d.happened)} · 收录 ${num(d.count)}" aria-label="${esc(d.day)} 发生 ${num(d.happened)} 条，查看收录 ${num(d.count)} 条">
        <i class="chart-event" style="--bar:${Math.round(d.happened/maxTrend*100)}%"></i><i class="chart-added" style="--bar:${Math.round(d.count/maxTrend*100)}%"></i></button>`).join('')}</div>
      <div class="chart-caption"><span>${esc(o.trend[0].day.slice(5))}</span><span>${esc(o.today.slice(5))}</span></div>
      <div class="chart-legend"><span><i class="chart-event"></i>发生</span><span><i class="chart-added"></i>收录</span></div></section>
    <section class="panel pad"><div class="section-heading"><h2>主题分布</h2><span class="subtle">${num(o.topics.length)} 个主题</span></div>
      <div class="topic-list">${o.topics.slice(0,8).map(t => `<button data-topic="${esc(t.name)}"><span class="topic-count"><span>${esc(topicLabels[t.name] || t.name || '无主题')}</span><strong>${num(t.count)}</strong></span><span class="topic-track"><i style="--width:${t.count/maxTopic*100}%"></i></span></button>`).join('')}</div></section>
    <section class="panel pad"><div class="section-heading"><h2>知识图谱</h2></div><p class="subtle">${num(o.nodes)} 个术语 · ${num(o.edges)} 条关系</p>
      <button class="button button-subtle" data-view="graph">打开图谱 →</button></section>
  </aside>`;
}

async function overviewView(version) {
  const o = await api('/api/overview');
  const f = state.filters;
  const unit = state.eventView ? '件' : '条';
  const result = await api(`/api/news?${query({...f, lang:state.browseLanguage, order:state.browseOrder,
    grouped:state.eventView?'1':'', offset:state.offset, limit:pageSize})}`);
  if (version !== state.version) return;
  state.overview = o;
  if (o.runs[0]?.status === '运行中') followRun(version);
  const description = o.watched_topics.map(name => topicLabels[name] || name).join('、');
  if (!o.total) {
    screen.innerHTML = heading('资讯总览', description) + latestRun(o) + `<section class="panel pad"><h2>开始建立你的资讯库</h2>
      <p class="subtle watch-intro">从 8 组模板里选一个，或先浏览历史样例。</p><div class="watch-actions">
      <button class="button button-primary" data-watch="tab" data-tab="quick">快速订阅</button><a class="button button-outline" href="/sample.html" target="_blank" rel="noopener">样例日报 ↗</a><button class="button button-outline" data-view="help">使用帮助</button></div></section>`;
    return;
  }
  const firstHand = o.total ? Math.round(o.verified / o.total * 100) : 0;
  const headerActions = `<div class="title-actions"><span class="date-label">${esc(o.today)} · 北京时间</span>
    ${o.history ? `<button class="button button-outline" data-action="history" aria-pressed="${f.origin === '飞书 Excel'}">${f.origin === '飞书 Excel' ? '查看全部资讯' : `历史导入 · ${num(o.history)} 条`}</button>` : ''}
    <button class="button button-outline" data-view="reports">查看日报 →</button></div>`;
  const channels = `<div class="segments" aria-label="按信源浏览">${channelLabels.map(([key,label]) =>
    `<button data-channel="${key}" aria-pressed="${(f.channel || '') === key}">${label}</button>`).join('')}</div>`;
  const views = `<div class="segments" aria-label="资讯流展示方式">
    <button data-news-view="events" aria-pressed="${state.eventView}">按事件</button>
    <button data-news-view="records" aria-pressed="${!state.eventView}">按报道</button></div>`;
  screen.innerHTML = heading('资讯总览', description, headerActions) + latestRun(o) +
    `<section class="metrics" aria-label="资讯指标">
      ${metric('今日发生', num(o.happened),'')}
      ${metric('今日收录', num(o.added),'含历史补录')}
      ${metric('已核实一手', `${firstHand}%`, `${num(o.verified)} / ${num(o.total)} 条资讯`)}
      ${metric('有证据链接', num(o.linked), `库内共 ${num(o.total)} 条`)}
    </section>
    <div class="overview-grid"><section class="panel pad" aria-label="资讯流">
      <div class="section-heading"><h2>${f.origin === '飞书 Excel' ? '飞书历史资讯' : '资讯流'}</h2><span class="subtle">${num(result.total)} ${unit}${f.q || f.termName ? ` · ${esc(f.q || f.termName)}` : ''}</span></div>
      <div class="news-toolbar">${channels}${views}</div>${browseControls()}${filterForm()}
      ${browseList(result.items, '这个筛选范围暂无资讯', '可尝试扩大日期或清除筛选。',{basis:f.basis})}
      ${pagination(result,state.offset,pageSize,'news',unit)}</section>${overviewAside(o)}</div>`;
}

async function savedView(version, queueView) {
  const result = await api(`/api/news?${query({offset:state.offset,limit:pageSize,[queueView?'queue':'saved']:'1'})}`);
  if (version !== state.version) return;
  const title = queueView ? '发布队列' : '收藏与跟踪';
  const description = queueView ? '在资讯详情中生成、编辑和复制草稿。' : '收藏、有笔记或已设跟踪日期的资讯。';
  screen.innerHTML = heading(title,description) + `<section class="panel pad">
    <div class="section-heading"><h2>${queueView ? '待编辑与已处理的草稿' : '已标注资讯'}</h2><span class="subtle">${num(result.total)} 条</span></div>
    ${newsList(result.items,'这里暂时没有条目',queueView ? '打开任一资讯生成发布草稿。' : '打开资讯，保存收藏、笔记或跟踪日期。')}
    ${pagination(result,state.offset,pageSize,'news')}</section>`;
}

async function graphView(version) {
  const result = await api(`/api/terms?${query({q:state.termQuery,layer:state.termLayer,offset:state.termOffset,limit:termPageSize})}`);
  if (version !== state.version) return;
  const defaultTerm = !state.termQuery && !state.termLayer ? result.items.find(row => row.layer === 'domain' && row.news_count) ||
    result.items.find(row => row.layer === 'domain') : null;
  const selected = state.term || defaultTerm?.id || result.items[0]?.id;
  const detail = selected ? await api(`/api/terms/${encodeURIComponent(selected)}`) : null;
  if (version !== state.version) return;
  state.term = selected || '';
  const graph = detail ? mergeGraph(detail) : null;
  const diag = state.overview?.import?.unresolved || {};
  const unmatched = Object.values(diag).reduce((a,b) => a+b,0);
  const tabs = [['','所有术语'],['domain','领域概念'],['skill','工程术语']];
  screen.innerHTML = heading('知识图谱', '采集时按术语名称和别名匹配资讯。可编辑术语并手动调整单篇关联。',
    `<div class="title-actions"><button class="button button-outline" data-action="refresh-graph">重新匹配资讯</button>
    <button class="button button-primary" data-action="add-term">新增术语</button></div>`) + `<div class="graph-grid">
    <aside class="panel term-pane"><form id="term-search-form">
      <label class="sr-only" for="term-q">搜索术语</label><input class="term-search" id="term-q" name="q" type="search" value="${esc(state.termQuery)}" placeholder="术语、缩写或类别…">
      <div class="filters">${selectInput('layer','节点类型',tabs,state.termLayer)}</div>
    </form>
    <div class="term-list">${result.items.map(row => `<button class="term-item ${row.id === selected ? 'is-active' : ''}" data-term="${esc(row.id)}">
      <strong>${esc(row.name)}</strong><small>${esc(topicLabels[row.category] || row.category)} · ${num(row.news_count)} 条资讯</small></button>`).join('') || noResults('无匹配节点')}</div>
    ${pagination(result,state.termOffset,termPageSize,'terms')}
    <p class="subtle"><small>${num(result.status.terms)} 个术语 · ${num(result.status.links)} 条资讯关联</small></p>
    ${result.status.rebuilt_at ? `<p class="subtle"><small>全库匹配 ${esc(result.status.rebuilt_at.replace('T',' ').slice(0,16))}</small></p>` : ''}
    ${unmatched ? `<p class="subtle" title="${esc(Object.entries(diag).map(([k,v]) => `${k} ${v}`).join('；'))}"><small>${num(unmatched)} 处导出关联需要人工确认</small></p>` : ''}</aside>
    <div class="stack term-view">${detail ? graphPanel(detail,graph) + termDetail(detail) : `<section class="panel">${noResults('请选择一个术语')}</section>`}</div></div>`;
  if (graph) activeGraph = new RelationGraph(screen.querySelector('.graph-viewport'),graph);
}

function mergeGraph(detail) {
  const previous = state.graphTrail.filter(item => item.id !== detail.id);
  state.graphTrail = [...previous.slice(-3),detail];
  const slices = [detail,...previous.slice(-3).reverse()];
  const nodes = new Map();
  const edges = new Map();
  const sizes = {domain:0,skill:0,news:0};
  const max = {domain:8,skill:8,news:10};
  const add = node => {
    if (node && !nodes.has(node.id) && sizes[node.kind] < max[node.kind] && (node.kind !== 'news' || state.graphArticles)) {
      nodes.set(node.id,node);
      sizes[node.kind]++;
    }
  };
  for (const slice of slices) add(slice.graph.nodes.find(node => node.id === slice.id));
  for (const slice of slices) for (const node of slice.graph.nodes) add(node);
  for (const slice of slices) {
    for (const edge of slice.graph.edges) {
      if (!nodes.has(edge.from) || !nodes.has(edge.to)) continue;
      const key = `${[edge.from,edge.to].sort().join('/')}/${edge.kind}`;
      edges.set(key,edge);
    }
  }
  const visible = [...edges.values()];
  const linked = new Set([detail.id,...visible.flatMap(edge => [edge.from,edge.to])]);
  return {center:detail.id,nodes:[...nodes.values()].filter(node => linked.has(node.id)),edges:visible};
}

function graphPanel(detail,graph) {
  const trail = state.graphTrail.length > 1 ? `<div class="graph-trail" aria-label="已展开术语">${state.graphTrail.map(item =>
    `<button class="topic-tag" data-network-term="${esc(item.id)}" ${item.id === detail.id ? 'aria-current="true"' : ''}>${esc(item.name)}</button>`).join('')}
    <button class="button button-subtle" data-action="reset-graph-branch">收起分支</button></div>` : '';
  return `<section class="panel graph-panel" aria-label="术语关系网络"><header class="graph-header">
    <div><h2>${esc(detail.name)}</h2><p class="subtle">${num(graph.nodes.length)} 个可见节点 · ${num(graph.edges.length)} 条可见关系</p></div>
    <div class="graph-tools"><button class="button button-outline" data-action="toggle-graph-articles" aria-pressed="${state.graphArticles}">${state.graphArticles ? '隐藏资讯' : '显示资讯'}</button>
      <button class="icon-button" data-graph-control="out" aria-label="缩小">−</button><button class="icon-button" data-graph-control="in" aria-label="放大">＋</button>
      <button class="button button-outline" data-graph-control="fit">适应画布</button></div></header>
    ${trail}<div class="graph-viewport" role="group" aria-label="关系图节点"><canvas aria-hidden="true"></canvas><div class="graph-nodes"></div>
      ${graph.edges.length ? '' : '<p class="graph-empty">当前视图没有已记录的关系</p>'}</div>
    <footer class="graph-legend"><span><i class="legend-domain"></i>领域概念</span><span><i class="legend-skill"></i>工程术语</span><span><i class="legend-news"></i>资讯</span>
      <span><b class="legend-term-edge"></b>术语关联</span><span><b class="legend-news-edge"></b>资讯关联</span><span><b class="legend-shared-edge"></b>同篇资讯共现</span></footer></section>`;
}

function termDetail(detail) {
  const kind = detail.layer === 'domain' ? '领域概念' : '工程术语';
  return `<section class="panel pad graph-detail"><div class="section-heading"><h2>术语说明</h2><div class="watch-actions">
    <span class="chip">${kind} · ${esc(topicLabels[detail.category] || detail.category)}</span>
    <button class="button button-outline" data-action="edit-term" data-id="${esc(detail.id)}">编辑术语</button></div></div>
    ${detail.alias ? `<p class="subtle">${esc(detail.alias)}</p>` : ''}${detail.description ? `<p class="reading">${esc(detail.description)}</p>` : ''}
    ${detail.scenario ? `<p class="reading">${esc(detail.scenario)}</p>` : ''}</section>
    <section class="panel pad"><div class="section-heading"><h2>关联资讯</h2><span class="subtle">${num(detail.related.total)} 条</span>
      ${detail.related.total > detail.related.items.length ? `<button class="button button-subtle" data-term-news="${esc(detail.id)}" data-term-name="${esc(detail.name)}">查看全部</button>` : ''}</div>
    ${newsList(detail.related.items,'这个术语暂无关联资讯','可在资讯流搜索术语名称。')}</section>`;
}

function termModal(title, id, entity, fields, submit) {
  termDialog.innerHTML = `<form class="dialog-body" id="${id}" data-id="${esc(entity)}">
    <div class="dialog-header"><h2 id="term-dialog-title">${title}</h2><button type="button" class="icon-button" data-action="close-dialog" aria-label="关闭">×</button></div>
    ${fields}<p class="error" data-term-error role="alert" hidden></p>
    <div class="dialog-actions"><button class="button button-primary" type="submit">${submit}</button></div></form>`;
  if (!termDialog.open) termDialog.showModal();
}

async function openTermEditor(id) {
  const term = id ? await api(`/api/terms/${encodeURIComponent(id)}`) : {layer:'domain',auto:true};
  termModal(id ? '编辑术语' : '新增术语','graph-term-form',id || '',
    `<label>术语名称<input name="name" required maxlength="100" value="${esc(term.name)}"></label>
    <div class="form-pair"><label>类型<select name="layer" ${id ? 'disabled' : ''}>
      ${watchOptions([['domain','领域概念'],['skill','工程术语']],term.layer)}</select></label>
      <label>领域<input name="category" required maxlength="80" value="${esc(term.category)}" placeholder="例如 AI 制药"></label></div>
    <label>别名或英文缩写<textarea name="alias" maxlength="500" rows="2" placeholder="可以用逗号或换行分隔">${esc(term.alias)}</textarea></label>
    <label>说明<textarea name="description" maxlength="1200" rows="3">${esc(term.description)}</textarea></label>
    <label>使用场景<textarea name="scenario" maxlength="800" rows="2">${esc(term.scenario)}</textarea></label>
    <label class="check-label"><input type="checkbox" name="auto" ${term.auto ? 'checked' : ''}> 按名称和别名自动匹配资讯</label>`, '保存术语');
}

async function openNewsTermEditor(id, q = '') {
  const [item, terms] = await Promise.all([api(`/api/news/${encodeURIComponent(id)}`),api(`/api/terms?${query({q,limit:60})}`)]);
  const options = terms.items.filter(t => !item.terms.some(link => link.id === t.id));
  const links = item.terms.map(t => `<div class="source-entry"><span>${esc(t.name)} · ${esc(topicLabels[t.category] || t.category)}</span>
    <button type="button" class="button button-subtle" data-action="unlink-term" data-id="${esc(id)}" data-link-id="${esc(t.id)}">移除</button></div>`).join('');
  termModal('编辑资讯关联','graph-link-form',id,
    `<p class="reading">${esc(item.headline)}</p>${links ? `<div>${links}</div>` : '<p class="subtle">暂无术语关联</p>'}
    <div class="form-pair"><label>查找术语<input name="q" value="${esc(q)}" maxlength="150"></label>
      <button type="button" class="button button-outline" data-action="search-link-term" data-id="${esc(id)}">查找</button></div>
    <label>新增关联<select name="term" required>${watchOptions([['','请选择术语'],...options.map(t => [t.id,`${t.name} · ${topicLabels[t.category] || t.category}`])],'')}</select></label>`,
    '添加关联');
}

async function changeNewsTerm(id, term, linked) {
  const item = await api(`/api/news-terms/${encodeURIComponent(id)}`,{term,linked});
  buildDetail(item);
  state.graphTrail = [];
  await openNewsTermEditor(id,termDialog.querySelector('[name="q"]')?.value || '');
  if (state.view === 'graph') await render();
}

async function reportsView(version) {
  const list = await api('/api/reports');
  const day = state.reportDay || list.items[0]?.day || state.overview?.today;
  state.reportDay = day || '';
  let report = null;
  if (day) {
    try { report = await api(`/api/reports/${encodeURIComponent(day)}?${query({view:1, lang:state.browseLanguage,
      order:state.browseOrder,topic:state.reportTopic,...state.reportOffsets})}`); }
    catch (error) { if (error.status !== 404) throw error; }
  }
  if (version !== state.version) return;
  const actions = `<form class="report-control" id="report-form"><input aria-label="日报日期" type="date" name="day" value="${esc(day)}" required>
    <button class="button button-primary" type="submit">生成日报</button>
    ${report ? `<a class="button button-outline" href="/api/reports/${esc(day)}.md">导出 Markdown</a>` : ''}</form>`;
  const dates = list.items.length ? `<div class="pill-list" style="margin-bottom:13px">${list.items.slice(0,12).map(row =>
    `<button class="chip ${row.day === day ? 'chip-skill' : ''}" data-report-day="${esc(row.day)}">${esc(row.day)}</button>`).join('')}</div>` : '';
  screen.innerHTML = heading('每日报告','按发生日期看动态，按收录日期看补录。',actions) + dates +
    (report ? `<section class="metrics" aria-label="当日统计">
      ${metric('当日发生',num(report.event_count),'北京时间')}${metric('新增收录',num(report.added_count),'当日加入资料库')}
      ${metric('过往事件补录',num(report.backfill_count),'发生日期早于本期')}${metric('发生日未注明',num(report.undated_count),'新增记录中')}
    </section>
    <div class="report-browse">${browseControls()}<form class="filters" id="report-filters">
      ${selectInput('topic','领域',[['','所有领域'],...report.topic_options.map(name => [name,topicLabels[name] || name])],state.reportTopic)}
      </form></div>
    ${reportSection(report,'events','当日发生','这个范围内没有当天发生的资讯')}
    ${reportSection(report,'backfill','当日收录的其他记录','这个范围内没有补录条目')}`
    : `<div class="panel">${noResults('该日期还没有日报','点击生成日报，从本地资料库汇总。')}</div>`);
}

function reportSection(report, key, title, empty) {
  const rows = report.lists[key];
  return `<section class="panel report-block"><div class="section-heading"><h2>${title}</h2><span class="subtle">${num(rows.total)} 条</span></div>
    ${browseList(rows.items,empty,'')}${pagination(rows,state.reportOffsets[key],pageSize,`report-${key}`)}</section>`;
}

function setReportDay(day) {
  if (state.reportDay !== day) state.reportTopic = '';
  state.reportDay = day;
  state.reportOffsets = {events:0,backfill:0};
}

function askView() {
  const examples = ['最近一周 AI制药有哪些进展？','AI4S 最近两周有哪些一手资讯？','数据血缘是什么？'];
  const history = state.messages.map(msg => msg.role === 'user' ? `<div class="message user"><p>${esc(msg.text)}</p></div>` :
    `<article class="message"><div class="section-heading"><h3>${esc(msg.mode || '检索结果')}</h3></div><p>${esc(msg.answer)}</p>
      ${msg.terms?.length ? `<div class="pill-list" style="margin-top:9px">${msg.terms.map(term => `<button class="chip" data-term="${esc(term.id)}">${esc(term.name)} →</button>`).join('')}</div>` : ''}
      ${msg.items?.length ? newsList(msg.items,'', '',{citations:true}) : ''}</article>`).join('');
  screen.innerHTML = heading('证据问答','从本地资讯和术语库检索。回答附证据和核实状态。') + `<section class="panel">
    <div class="conversation">${history || `<div class="section-heading"><h2>你想查什么？</h2></div><div class="pill-list">${examples.map(value => `<button class="chip" data-question="${esc(value)}">${esc(value)}</button>`).join('')}</div>`}
      ${state.asking ? '<div class="message"><p>正在检索…</p></div>' : ''}</div>
    <form class="entrybar" id="ask-form"><label class="sr-only" for="question">问题</label>
      <input id="question" name="question" maxlength="800" required placeholder="询问一段时间的进展，或输入机构、药物、术语…" autocomplete="off">
      <button class="button button-primary" type="submit" ${state.asking ? 'disabled' : ''}>提问</button></form></section>`;
}

function runInfo(run) {
  const result = run.result || {};
  const text = run.status === '运行中' ? '正在访问公开信源…' :
    run.status === '中断' ? '本轮未完成，可以重新采集' : `新增 ${num(result.added)} · 去重 ${num(result.duplicates)}`;
  return `<details ${run.status === '运行中' ? 'open' : ''}><summary><strong>${esc(run.status)}</strong> · ${esc(run.kind)} · ${esc(run.started_at.replace('T',' ').slice(0,16))} · ${esc(text)}</summary>
    ${result.error || result.report_error ? `<p class="error">${esc(result.error || result.report_error)}</p>` : ''}
    ${result.note ? `<p class="subtle">${esc(result.note)}</p>` : ''}
    ${channelRows(result)}</details>`;
}

async function render() {
  clearTimeout(state.polling);
  const version = ++state.version;
  activeGraph?.destroy();
  activeGraph = null;
  document.querySelectorAll('.sidebar [data-view]').forEach(button => {
    button.classList.toggle('is-active',button.dataset.view === state.view);
    if (button.dataset.view === state.view) button.setAttribute('aria-current','page');
    else button.removeAttribute('aria-current');
  });
  try {
    if (state.view === 'overview') await overviewView(version);
    else if (state.view === 'graph') await graphView(version);
    else if (state.view === 'reports') await reportsView(version);
    else if (state.view === 'ask') askView();
    else if (state.view === 'sources') await sourcesView(version);
    else if (state.view === 'help') helpView();
    else await savedView(version,state.view === 'queue');
  } catch (error) {
    if (version === state.version) screen.innerHTML = `<section class="panel error">${noResults('暂时无法打开页面',error.message)}
      <div class="dialog-actions pad"><button class="button button-outline" data-action="refresh">重试</button></div></section>`;
  }
}

function go(view) {
  if (!pages.has(view)) view = 'overview';
  if (state.view !== view) {
    state.view = view;
    state.offset = 0;
    window.scrollTo(0,0);
  }
  if (location.hash !== `#${view}`) history.replaceState(null, '', `#${view}`);
  return render();
}

function buildDetail(item) {
  const notes = `<form id="annotation-form" data-id="${esc(item.id)}" class="detail-section">
    <h3>个人标注</h3><div class="form-pair"><label class="check-label"><input name="favorite" type="checkbox" ${item.favorite ? 'checked' : ''}> 收藏</label>
    <label class="check-label"><input name="research" type="checkbox" ${item.research ? 'checked' : ''}> 值得继续研究</label></div>
    <label>跟踪日期<input name="follow_up" type="date" value="${esc(item.follow_up)}"></label>
    <label>笔记<textarea name="note" rows="3" maxlength="4000">${esc(item.note)}</textarea></label>
    <div class="dialog-actions"><button class="button button-primary" type="submit">保存标注</button></div></form>`;
  const states = ['草稿','已审核','已发布','未处理'];
  const draft = `<section class="detail-section"><h3>发布草稿</h3>${item.draft ? `<form id="draft-form" data-id="${esc(item.id)}">
    <label><span class="sr-only">草稿内容</span><textarea name="body" rows="6" maxlength="8000">${esc(item.draft)}</textarea></label>
    <div class="dialog-actions" style="margin-top:8px">${selectInput('state','状态',states.map(x=>[x,x]),item.publish_status)}
      <button type="button" class="button button-outline" data-action="copy-draft">复制文本</button>
      <button class="button button-primary" type="submit">保存草稿</button></div></form>` : `<div><button class="button button-outline" data-action="draft" data-id="${esc(item.id)}">生成草稿</button></div>`}</section>`;
  const heading = item.headline || item.title;
  const inBrief = item.brief ? `<p class="detail-brief">${esc(item.brief)}</p>` : '';
  const source = item.source_label || item.source || '来源待补';
  const links = item.links.map((row,index) => external(row.url,row.url === item.url ? evidenceLinkLabel(item,'打开原文') :
    `查看来源${item.links.length > 1 ? ` ${index+1}` : ''}`,'button button-outline')).join('');
  const sourceLink = !item.url ? external(item.source_url,'打开来源字段链接','button button-outline') : '';
  const related = item.event_sources?.length > 1 ? `<section class="detail-section"><h3>同一事件 · ${num(item.event_sources.length)} 条报道</h3>
    <div class="event-sources">${item.event_sources.map(row => `<div class="event-source"><div>
      ${row.id === item.id ? `<strong>${esc(row.source_label)}</strong>` : `<button class="news-title" type="button" data-news="${esc(row.id)}">${esc(row.source_label)}</button>`}
      <small class="subtle">${esc(row.event_day || '发生日未知')} · ${esc(row.headline)}</small>${provenance(row)}</div>
      <div class="pill-list">${row.primary_link ? '<span class="chip chip-green">一手链接</span>' : ''}
      ${external(row.url,evidenceLinkLabel(row,row.primary_link?'打开原文':'查看报道'),'record-link') || external(row.source_url,'查看来源','record-link')}</div></div>`).join('')}</div></section>` : '';
  detailDialog.innerHTML = `<div class="dialog-body record-dialog"><div class="dialog-header"><h2>${esc(heading)}</h2>
    <button type="button" class="icon-button" data-action="close-dialog" aria-label="关闭">×</button></div>
    <div class="news-meta"><span>${esc(item.event_day || '发生日未知')}</span><span>${esc(source)}</span>
      <span>${esc(item.topic_label || item.topic)}</span>${verificationBadge(item.verification)}</div>${inBrief}
    <section class="detail-section"><h3>来源证据</h3>${provenance(item)}<div class="pill-list">${links || sourceLink || '<p class="subtle">原文链接待补</p>'}
      ${item.evidence && (item.evidence.includes('摘要') || item.evidence === 'Google 新闻索引')
        ? `<span class="subtle">${esc(item.evidence)}</span>` : ''}</div>
      <div class="pill-list">${item.terms.map(t => `<button class="chip ${t.layer === 'skill' ? 'chip-skill' : ''}" data-term="${esc(t.id)}" title="${esc(t.category)}">${esc(t.name)} →</button>`).join('')}
      <button class="button button-subtle" data-action="news-term-editor" data-id="${esc(item.id)}">编辑术语关联</button></div></section>
    ${related}
    <details class="original-record"><summary>查看原始记录与摘要</summary><div class="original-content">
      <p class="reading">${esc(item.title)}</p>
      ${item.summary && item.summary !== item.title ? `<p class="reading">${esc(item.summary)}</p>` : ''}
      ${item.impact ? `<div><h3>行业影响</h3><p class="reading">${esc(item.impact)}</p></div>` : ''}
      ${item.insight ? `<div><h3>工作启发</h3><p class="reading">${esc(item.insight)}</p></div>` : ''}
      <div><h3>原始来源</h3><p class="reading">${esc(item.source || '来源待补')}</p></div>
      <small class="subtle">收录 ${esc(item.added_day || '未知')}${item.source_ref?.['导出行'] ? ` · ${esc(item.source_ref['工作表'])} 第 ${num(item.source_ref['导出行'])} 行` : ''}</small>
    </div></details>
    ${notes}${draft}</div>`;
}

async function openNews(id) {
  buildDetail(await api(`/api/news/${encodeURIComponent(id)}`));
  if (!detailDialog.open) detailDialog.showModal();
  detailDialog.scrollTop = 0;
}

async function submitQuestion(question) {
  if (!question.trim() || state.asking) return;
  state.messages.push({role:'user',text:question});
  state.asking = true;
  askView();
  try {
    const answer = await api('/api/ask',{question,context:state.context});
    state.context = answer.context;
    state.messages.push({role:'assistant',...answer});
  } catch (error) {
    state.messages.push({role:'assistant',answer:error.message,mode:'检索失败'});
  } finally {
    state.asking = false;
    if (state.view === 'ask') {
      askView();
      document.querySelector('#question').focus({preventScroll:true});
      document.querySelector('#ask-form').scrollIntoView({block:'nearest'});
    }
  }
}

document.addEventListener('click', async event => {
  const button = event.target.closest('button');
  if (!button) return;
  const data = button.dataset;
  try {
    if (data.watch) await watchClick(button);
    else if (data.graphControl) activeGraph?.adjust(data.graphControl);
    else if (data.view) await go(data.view);
    else if (data.news) await openNews(data.news);
    else if (data.networkTerm) {
      if (state.term !== data.networkTerm) {
        state.term = data.networkTerm;
        await render();
      }
    }
    else if (data.term) {
      if (detailDialog.open) detailDialog.close();
      state.term = data.term;
      state.graphTrail = [];
      await go('graph');
    } else if (data.termNews) {
      state.filters = {term:data.termNews,termName:data.termName};
      state.offset = 0;
      searchBox.value = '';
      await go('overview');
    } else if (data.newsView) {
      state.eventView = data.newsView === 'events';
      state.offset = 0;
      await render();
    } else if (data.browseLanguage !== undefined || data.browseOrder) {
      if (data.browseLanguage !== undefined) state.browseLanguage = data.browseLanguage;
      if (data.browseOrder) state.browseOrder = data.browseOrder;
      state.offset = 0;
      state.reportOffsets = {events:0,backfill:0};
      await render();
    } else if (data.channel !== undefined) {
      state.filters = {...state.filters,channel:data.channel,tier:''};
      state.offset = 0;
      await render();
    } else if (data.topic) {
      state.filters = {topic:data.topic};
      state.offset = 0;
      searchBox.value = '';
      await go('overview');
    } else if (data.addedDay) {
      state.offset = 0;
      state.filters = {basis:'added',start:data.addedDay,end:data.addedDay};
      searchBox.value = '';
      await render();
    } else if (data.reportDay) {
      setReportDay(data.reportDay);
      await render();
    } else if (data.page) {
      if (data.page === 'terms') state.termOffset = Number(data.offset);
      else if (data.page.startsWith('report-')) state.reportOffsets[data.page.slice(7)] = Number(data.offset);
      else state.offset = Number(data.offset);
      await render();
    } else if (data.question) await submitQuestion(data.question);
    else if (data.action === 'manual') await openManual();
    else if (data.action === 'close-dialog') button.closest('dialog').close();
    else if (data.action === 'refresh') await render();
    else if (data.action === 'add-term' || data.action === 'edit-term') await openTermEditor(data.id);
    else if (data.action === 'news-term-editor' || data.action === 'search-link-term') {
      const q = data.action === 'search-link-term' ? termDialog.querySelector('[name="q"]').value.trim() : '';
      await openNewsTermEditor(data.id,q);
    } else if (data.action === 'unlink-term') await changeNewsTerm(data.id,data.linkId,false);
    else if (data.action === 'refresh-graph') {
      button.disabled = true;
      try {
        const update = await api('/api/graph/refresh',{});
        state.graphTrail = [];
        toast(`全库匹配完成，图谱有 ${num(update.links)} 条资讯关联。`);
        await render();
      } finally { button.disabled = false; }
    }
    else if (data.action === 'history') {
      state.filters = state.view === 'overview' && state.filters.origin === '飞书 Excel' ? {} : {origin:'飞书 Excel'};
      state.offset = 0;
      searchBox.value = '';
      await go('overview');
    }
    else if (data.action === 'toggle-graph-articles') {
      state.graphArticles = !state.graphArticles;
      await render();
    } else if (data.action === 'reset-graph-branch') {
      state.graphTrail = [];
      await render();
    }
    else if (data.action === 'clear-filters') {
      state.filters = {};
      state.offset = 0;
      searchBox.value = '';
      await render();
    } else if (data.action === 'collect' || data.action === 'retry-failed') {
      button.disabled = true;
      try {
        const result = await api('/api/collect',{days:Number(watchState.days), retry_failed:data.action === 'retry-failed'});
        toast(result.started ? '采集已启动。' : '已有采集任务正在运行。');
        window.scrollTo(0,0);
        await render();
      } finally { button.disabled = false; }
    } else if (data.action === 'draft') {
      const item = await api(`/api/draft/${encodeURIComponent(data.id)}`,{});
      buildDetail(item);
      toast('草稿已加入发布队列。');
      await render();
    } else if (data.action === 'copy-draft') {
      await navigator.clipboard.writeText(detailDialog.querySelector('[name="body"]').value);
      toast('草稿已复制。');
    }
  } catch (error) { if (data.watch) watchError(error); else termFormError(error); }
});

function termFormError(error) {
  const message = termDialog.open && termDialog.querySelector('[data-term-error]');
  if (message) {
    message.textContent = error.message;
    message.hidden = false;
  } else toast(error.message);
}

document.addEventListener('submit', async event => {
  const form = event.target;
  event.preventDefault();
  const fields = Object.fromEntries(new FormData(form));
  const submit = form.querySelector('button[type=submit]');
  if (submit) submit.disabled = true;
  try {
    if (form.id.startsWith('watch-')) {
      await watchSubmit(form, fields);
    } else if (form.id === 'graph-term-form') {
      const id = form.dataset.id;
      const path = id ? `/api/terms/${encodeURIComponent(id)}` : '/api/terms';
      const term = await api(path,{...fields,auto:form.elements.auto.checked});
      termDialog.close();
      state.term = term.id;
      state.graphTrail = [];
      state.termQuery = '';
      state.termLayer = '';
      state.termOffset = 0;
      await render();
      toast('术语与关联已保存。');
    } else if (form.id === 'graph-link-form') {
      await changeNewsTerm(form.dataset.id,fields.term,true);
    } else if (form.id === 'global-search') {
      const origin = state.view === 'overview' ? state.filters.origin : '';
      state.filters = {origin,q:String(fields.q || '').trim()};
      state.offset = 0;
      await go('overview');
    } else if (form.id === 'term-search-form') {
      state.termQuery = String(fields.q || '').trim();
      state.termLayer = fields.layer;
      state.term = '';
      state.graphTrail = [];
      state.termOffset = 0;
      await render();
    } else if (form.id === 'ask-form') {
      await submitQuestion(fields.question);
    } else if (form.id === 'report-form') {
      await api('/api/reports',{day:fields.day});
      setReportDay(fields.day);
      await render();
      toast('日报已生成。');
    } else if (form.id === 'manual-form') {
      const result = await api('/api/manual',fields);
      manualDialog.close();
      form.reset();
      toast(result.added ? '线索已收录，状态为待核实。' : '资料库已有这条线索。');
      await render();
      await openNews(result.id);
    } else if (form.id === 'annotation-form') {
      const data = {...fields, favorite:form.elements.favorite.checked, research:form.elements.research.checked};
      await api(`/api/annotation/${encodeURIComponent(form.dataset.id)}`,data);
      toast('本地标注已保存。');
      await render();
    } else if (form.id === 'draft-form') {
      await api(`/api/draft/${encodeURIComponent(form.dataset.id)}`,fields);
      toast('草稿已保存。');
      await render();
    } else if (form.id === 'schedule-form') {
      await api('/api/schedule',{time:fields.time,enabled:form.elements.enabled.checked});
      toast('采集计划已保存。');
    }
  } catch (error) { termFormError(error); }
  finally { if (submit) submit.disabled = false; }
});

document.addEventListener('change', event => {
  const form = event.target.closest('form');
  if (event.target.id === 'collect-days') {
    watchState.days = event.target.value;
  } else if (form?.id === 'watch-channel-form' && ['type','topic','site'].includes(event.target.name)) {
    updateSourceFields(form);
  } else if (form?.id === 'manual-form' && event.target.name === 'bookmark') {
    applyManualBookmark(form);
  } else if (form?.id === 'filters') {
    state.filters = {...state.filters,...Object.fromEntries(new FormData(form))};
    state.offset = 0;
    render();
  } else if (form?.id === 'term-search-form') {
    form.requestSubmit();
  } else if (form?.id === 'report-form') {
    setReportDay(form.elements.day.value);
    render();
  } else if (form?.id === 'report-filters') {
    state.reportTopic = form.elements.topic.value;
    state.reportOffsets = {events:0,backfill:0};
    render();
  }
});

document.addEventListener('keydown', event => {
  if (event.key === '/' && !event.ctrlKey && !event.altKey && !event.metaKey &&
      !event.target.closest('input, textarea, select, dialog')) {
    event.preventDefault();
    searchBox.focus();
  }
});
window.addEventListener('hashchange', () => go(location.hash.slice(1)));
api('/api/status').then(({demo}) => {
  if (demo) {
    document.querySelector('#db-name').textContent = '离线示例库 · 1.1.0';
    const banner = document.createElement('div');
    banner.className = 'demo-banner';
    banner.textContent = '演示库 · 内置 2023–2025 年历史样例，独立于正式库。';
    document.querySelector('.topbar').after(banner);
  }
}).catch(() => {});
go(location.hash.slice(1) || 'overview');
