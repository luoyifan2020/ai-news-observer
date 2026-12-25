"use strict";

const watchDialog = document.querySelector('#watch-dialog');
const watchState = {tab: 'quick', days: '7', data: null, saving: false};
const watchModes = {feed:'RSS / Atom', site:'受支持的公开站点', bookmark:'网页书签', literature:'Europe PMC 检索', arxiv:'arXiv 检索', trials:'ClinicalTrials.gov 检索'};
const watchTabs = {quick:'快速订阅', channels:'采集信源', topics:'关注领域', media:'媒体观察', runs:'调度与记录'};

function watchOptions(entries, selected) {
  return entries.map(([value, name]) => `<option value="${esc(value)}" ${value === selected ? 'selected' : ''}>${esc(name)}</option>`).join('');
}

function sourceMode(source) {
  if (source.type === 'site') return watchState.data.sites[source.site]?.feed ? 'Google 新闻索引' : '公开网页';
  return watchModes[source.type || 'bookmark'];
}

async function sourcesView(version) {
  const [data, scan] = await Promise.all([api('/api/sources'), watchState.tab === 'media' ? api('/api/media-scan') : null]);
  if (version !== state.version) return;
  watchState.data = data;
  const first = data.bundles.first;
  const running = data.runs.some(run => run.status === '运行中');
  const tabs = Object.entries(watchTabs).map(([id, label]) =>
    `<button class="button ${id === watchState.tab ? 'is-selected' : ''}" data-watch="tab" data-tab="${id}" aria-pressed="${id === watchState.tab}">${label}</button>`).join('');
  const panels = {quick: quickSubscriptions, channels: watchChannels, topics: watchTopics, media: () => watchMedia(scan), runs: watchRuns};
  screen.innerHTML = heading('信源与采集', first ? '选择一个方向，预览后应用订阅。' : `${num(data.active.length)} 个通道已就绪 · ${num(data.profile.topics.filter(t => t.enabled).length)} 个领域已启用`,
    `<div class="watch-actions"><button class="button button-outline" data-view="help">帮助</button>
    <a class="button button-outline" href="/sample.html" target="_blank" rel="noopener">样例日报 ↗</a>
    <select id="collect-days" aria-label="手动采集范围" ${running ? 'disabled' : ''}>${watchOptions(['3','7','14','30'].map(days => [days, `近 ${days} 天`]), watchState.days)}</select>
    <button class="button button-primary" data-action="collect" ${first || running || !data.active.length ? 'disabled' : ''}>${running ? '采集进行中' : first ? '请先应用订阅' : '开始采集'}</button></div>`)
    + latestRun(data) + `<nav class="watch-tabs" aria-label="信源设置">${tabs}</nav>` + panels[watchState.tab](data);
  if (watchState.tab === 'quick') bindSubscriptions(data.profile);
  if (running) followRun(version);
}

function watchChannels(data) {
  const {channels, topics} = data.profile;
  const latest = new Map();
  for (const run of [...data.runs].reverse()) {
    for (const result of run.result?.channels || []) latest.set(result.id, result);
  }
  const rowFor = source => {
    const bookmark = source.type === 'bookmark';
    const active = data.active.includes(source.id);
    const topic = topics.find(t => t.id === source.topic);
    const status = bookmark ? '手动查阅' : active ? '采集已启用' : !source.enabled ? '已停用' :
      topic && !topic.enabled ? '关联领域已停用' : topics.some(t => t.enabled) ? '关联领域缺少关键词' : '请先启用关注领域';
    const result = active ? latest.get(source.id) : null;
    const runLabel = result ? (result.error ? '上次读取失败' : `上次命中 ${num(result.hits)} 条 · 新增 ${num(result.added)} 条`) : '';
    const toggle = bookmark ? '' : `<button class="button button-subtle" data-watch="toggle-channel" data-id="${esc(source.id)}">${source.enabled ? '停用' : '启用'}</button>`;
    return `<div class="watch-row">
      <div><div class="watch-row-title"><strong>${external(source.url,source.name) || esc(source.name)}</strong><span class="watch-status ${active ? 'watch-active' : ''}">${status}</span></div>
      <p class="subtle">${[source.category,sourceMode(source),source.tier, topic?.name || (bookmark ? '' : '按关键词分配领域')].filter(Boolean).map(esc).join(' · ')}</p>
      ${runLabel ? `<p class="${result.error ? 'error' : 'subtle'}">${esc(runLabel)}${result.error ? ' · 详见调度与记录' : ''}</p>` : ''}</div>
      <div class="watch-actions">${toggle}<button class="button button-outline" data-watch="edit-channel" data-id="${esc(source.id)}">编辑</button></div></div>`;
  };
  const automatic = channels.filter(source => source.type !== 'bookmark').map(rowFor).join('');
  const bookmarks = channels.filter(source => source.type === 'bookmark').map(rowFor).join('');
  const review = data.history_review;
  const directory = review?.total ? `<details class="panel pad watch-directory"><summary>查证入口 · ${num(data.sources.length)} 个</summary>
    <p class="subtle">历史信源 ${num(review.total)} 项，现有采集通道覆盖 ${num(review.covered)} 项，归档 ${num(review.archived)} 项。</p>
    <div class="watch-actions"><button class="button button-subtle" data-action="history">浏览已导入的历史资讯 →</button></div>
    <div class="source-list">${data.sources.map(row => `<div class="source-entry"><div><strong>${external(row.url,row.name) || esc(row.name)}</strong><p class="subtle">${esc(row.notes || row.coverage)}</p></div>
    ${row.url ? `<button class="button button-subtle" data-watch="import-bookmark" data-id="${esc(row.id)}">存为书签</button>` : ''}</div>`).join('')}</div></details>` : '';
  return `<section class="panel pad"><div class="section-heading"><h2>自动采集通道</h2><div class="watch-actions">
    <button class="button button-outline" data-watch="templates">信源模板</button><button class="button button-primary" data-watch="add-channel">添加信源</button></div></div>
    <div>${automatic || noResults('还没有自动采集通道','从信源模板选一个，或添加并测试 RSS 订阅。')}</div></section>` +
    (bookmarks ? `<details class="panel pad watch-directory"><summary>网页书签 · ${num(channels.filter(source => source.type === 'bookmark').length)} 个</summary>
      <p class="subtle watch-intro">打开网页即可查阅。找到公开订阅后，可在「编辑」中切换到 RSS / Atom 并测试。</p>
      <div>${bookmarks}</div></details>` : '') + directory;
}

function watchTopics(data) {
  return `<section class="panel pad"><div class="section-heading"><h2>我的关注领域</h2>
    <button class="button button-primary" data-watch="add-topic">添加领域</button></div>
    <p class="subtle watch-intro">关键词用于公开检索、RSS 分类和媒体观察。英文信源建议补上对应的英文表达。</p>
    ${data.profile.topics.map(t => `<div class="watch-row"><div><div class="watch-row-title"><strong>${esc(t.name)}</strong>
    <span class="watch-status ${t.enabled ? 'watch-active' : ''}">${t.enabled ? '已启用' : '已停用'}</span></div>
    <div class="watch-keywords">${t.keywords.map(word => `<span class="chip">${esc(word)}</span>`).join('') || '<span class="subtle">未设置关键词</span>'}</div></div>
    <div class="watch-actions"><button class="button button-subtle" data-watch="toggle-topic" data-id="${esc(t.id)}">${t.enabled ? '停用' : '启用'}</button>
    <button class="button button-outline" data-watch="edit-topic" data-id="${esc(t.id)}">编辑</button></div></div>`).join('') || noResults('还没有关注领域','添加一个领域并填写常见称呼和关键词。')}</section>`;
}

function watchComparison(rows, showOutlets) {
  if (!rows.length) return noResults('暂无匹配报道','采集媒体订阅，或添加含发生日期的媒体线索。');
  const high = Math.max(1, ...rows.map(row => Math.max(row.count, row.previous)));
  return `<div class="watch-comparison">${rows.map(row => `<div class="watch-compare-row">
    <strong>${esc(row.name)}</strong>
    <div class="watch-meter" aria-hidden="true"><span style="width:${100*row.count/high}%"></span></div>
    <span>本期 ${num(row.count)} · 前期 ${num(row.previous)}${showOutlets ? ` · ${num(row.outlets)} 家信源` : ''}</span></div>`).join('')}</div>`;
}

function watchMedia(scan) {
  return `<section class="panel pad"><div class="section-heading"><h2>媒体报道热度</h2><time class="subtle">${esc(scan.start)} 至 ${esc(scan.end)}</time></div>
    <p class="subtle watch-intro">本地库在本期有 ${num(scan.total)} 个去重媒体事件，来自 ${num(scan.outlets.length)} 家信源。以发生日期与上一段七天对比。</p>
    ${watchComparison(scan.topics, true)}
    ${scan.trends.length ? `<div class="detail-section"><h3>报道关键词</h3>${watchComparison(scan.trends, false)}</div>` : ''}
    ${scan.outlets.length ? `<details class="detail-section"><summary>本期覆盖信源</summary><p class="subtle">${scan.outlets.map(esc).join(' · ')}</p></details>` : ''}</section>
    <section class="panel pad watch-directory"><div class="section-heading"><h2>${scan.organization ? esc(scan.organization) + ' · 相关报道' : '机构观察'}</h2>
      <button class="button button-outline" data-watch="organization">配置观察对象</button></div>
    <p class="subtle watch-intro">「文中提及」命中机构名称或别名。「话题重合」命中你关注的方向，可打开证据判断关联。</p>
    ${scan.signals.map(signal => `<div class="watch-row"><div><button class="news-title" data-news="${esc(signal.news.id)}">${esc(signal.news.headline)}</button>
      <p class="subtle">${esc(signal.news.source_label)} · ${esc(signal.news.event_day)} · ${signal.matches.map(esc).join('、')}</p></div>
      <span class="watch-status ${signal.kind === '文中提及' ? 'watch-active' : ''}">${esc(signal.kind)}</span></div>`).join('') ||
      noResults(scan.organization ? '本期未找到匹配报道' : '选择想跟踪的机构','填写机构常用称呼和希望对照的业务方向。')}</section>`;
}

function watchRuns(data) {
  return `<div class="source-grid"><section class="panel pad"><h2>每日采集与日报</h2>
      <form id="schedule-form" class="schedule-form">
        <label><input type="checkbox" name="enabled" ${data.schedule.enabled ? 'checked' : ''}> 启用</label>
        <input type="time" name="time" required aria-label="执行时间（北京时间）" value="${esc(data.schedule.time)}">
        <button class="button button-outline" type="submit">保存计划</button></form>
      <p class="subtle"><small>按北京时间每天采集近 7 天。电脑需唤醒并联网，启动窗口可最小化，浏览器可以关闭。当天过了计划时间再启动会补跑。</small></p></section>
      <section class="panel pad"><div class="section-heading"><h2>最近采集</h2><button class="button button-subtle" data-action="refresh">刷新</button></div>
      <div class="run-list">${data.runs.map(runInfo).join('') || noResults('暂无采集记录')}</div></section></div>`;
}

function helpView() {
  screen.innerHTML = heading('使用帮助') + `<div class="help-grid">
    <section class="panel pad help-first"><h2>第一次使用</h2><ol>
      <li>在「快速订阅」选一个方向和用途，预览后应用模板。也可手动配置。</li>
      <li>想少看一些内容？在「排除任意一个词」填入招聘、活动报名等，点「保存订阅」。</li>
      <li>选采集范围，点「开始采集」。首屏可查看各通道状态，失败时可单独重试。点「每日报告」查看或导出。</li>
    </ol><div class="watch-actions">
      <button class="button button-primary" data-watch="tab" data-tab="quick">快速订阅</button>
      <button class="button button-outline" data-watch="tab" data-tab="channels">采集信源</button>
      <button class="button button-outline" data-watch="tab" data-tab="topics">关注领域</button>
      <button class="button button-outline" data-watch="tab" data-tab="runs">调度与记录</button>
    </div></section>
    <section class="panel pad"><h2>每天怎么用</h2><ul>
      <li>手动采集支持近 3、7、14 或 30 天。等采集完成后可以关闭启动窗口。下次从同一文件夹启动。</li>
      <li>需要每天自动更新时，在「调度与记录」勾选启用并保存北京时间。电脑需保持唤醒、联网，启动窗口可最小化，浏览器可关闭。</li>
      <li>当天过了计划时间再启动会补跑当天一轮。隔了几天可以手动选更长范围。每轮采集后会尝试生成当天日报。</li>
    </ul></section>
    <section class="panel pad"><h2>信源怎么选</h2><ul>
      <li>RSS / Atom 用「测试订阅」，受支持的公开站点用「测试读取」。有文章但零命中时，检查日期范围和领域关键词。读取失败时，展开「最近采集」查看原因。</li>
      <li>论文或试验检索需要关联已启用且有关键词的领域。微信公众号等可用「添加线索」录入链接、标题和发生日期。</li>
      <li>「媒体观察」比较本地库最近两段七天的报道，可配置机构名称和别名，查看相关条目。</li>
    </ul><div class="watch-actions"><button class="button button-outline" data-watch="tab" data-tab="media">媒体观察</button></div></section>
    <section class="panel pad"><h2>看资讯和查证据</h2><ul>
      <li>资讯总览和每日报告可按「中文标题」「外文原题」筛选，或选「按领域」。同一事件合并展示时，点标题可查看各渠道证据和保存笔记。</li>
      <li>「证据问答」默认从本地资料库取证。可以先问「最近一周 AI 制药有哪些进展？」，再追问「这些里有哪些一手资讯？」</li>
    </ul><div class="watch-actions"><button class="button button-outline" data-view="ask">证据问答</button></div></section>
    <section class="panel pad"><h2>知识图谱如何更新</h2><ul>
      <li>独立工具内置 28 个初始术语，含中英文名称或别名。采集和手动录入时会按名称和别名匹配。</li>
      <li>点节点可展开关系及关联资讯。新增或编辑术语后，可点「重新匹配资讯」更新全库。单篇资讯也可手动调整关联。</li>
    </ul><div class="watch-actions"><button class="button button-outline" data-view="graph">知识图谱</button></div></section>
    <section class="panel pad"><h2>数据和 token</h2><ul>
      <li>资讯、设置、收藏和笔记存在工具目录的 <code>data</code>。迁移或备份前先退出启动程序，再复制整个 <code>data</code> 目录。</li>
      <li>采集、日报、媒体观察和默认问答使用公开信源和本地处理，消耗 0 个模型 token。可选的 Ollama 问答使用本机算力。</li>
    </ul></section>
    <section class="panel pad"><h2>启动遇到问题</h2><ul>
      <li>免安装版请先完整解压再双击 AINewsObserver.exe。源码版提示找不到 Python 时，安装时勾选 <strong>Add Python to PATH</strong>，然后重新双击启动。</li>
      <li>浏览器没有弹出时，复制启动窗口显示的地址。若已有看板在运行，就直接打开现有地址。</li>
      <li>若端口 8765 被其他程序占用，在启动命令后加 <code>--port 8767</code>。</li>
    </ul><div class="watch-actions">${external('https://www.python.org/downloads/windows/','下载 Python')}</div></section>
  </div>`;
}

function watchForm(id, title, fields, remove = '') {
  watchDialog.innerHTML = `<form id="${id}" class="dialog-body">
    <div class="dialog-header"><h2 id="watch-dialog-title">${title}</h2>
    <button type="button" class="icon-button" data-action="close-dialog" aria-label="关闭">×</button></div>
    ${fields}<p class="error" data-watch-error role="alert" hidden></p>
    <div class="dialog-actions">${remove}<button type="submit" class="button button-primary">保存</button></div></form>`;
  if (!watchDialog.open) watchDialog.showModal();
}

function wordField(name, title, words, placeholder = '') {
  return `<label>${title}<textarea name="${name}" rows="3" maxlength="2500" placeholder="${esc(placeholder)}">${esc(words.join('\n'))}</textarea></label>`;
}

function openTopicEditor(row) {
  const topic = row || {name:'', keywords:[], enabled:true};
  watchForm('watch-topic-form', row ? '编辑关注领域' : '添加关注领域',
    `<label>领域名称<input name="name" required maxlength="80" value="${esc(topic.name)}" placeholder="例如 AI 制药"></label>
    ${wordField('keywords','关键词，每行一个',topic.keywords,'例如 drug discovery 或 药物发现')}
    <label class="check-label"><input type="checkbox" name="enabled" ${topic.enabled ? 'checked' : ''}> 启用领域</label>`,
    row ? `<button type="button" class="button watch-remove" data-watch="delete-topic" data-id="${esc(row.id)}">移除领域</button>` : '');
  watchDialog.querySelector('form').dataset.id = row?.id || '';
}

function updateSourceFields(form) {
  const kind = form.elements.type.value;
  const topic = form.elements.topic.value;
  const isApi = Boolean(watchState.data.types[kind]);
  const feed = kind === 'feed';
  const site = kind === 'site';
  form.querySelector('[data-watch-url]').hidden = isApi || site;
  form.elements.url.required = !isApi && !site;
  form.elements.url.disabled = isApi || site;
  form.elements.site.required = site;
  form.elements.site.disabled = !site;
  form.querySelector('[data-watch-site]').hidden = !site;
  form.querySelector('[data-watch-feed]').hidden = !feed && !site;
  form.querySelector('[data-watch="check-feed"]').textContent = site ? '测试读取' : '测试订阅';
  form.querySelector('[data-watch-check-row]').hidden = !(feed || site) || !topic;
  form.querySelector('[data-watch-ai-row]').hidden = !isApi;
  form.querySelector('[data-watch-enabled-row]').hidden = kind === 'bookmark';
  form.elements.topic.required = isApi;
}

function openChannelEditor(row, template) {
  const {profile, tiers, sites} = watchState.data;
  const source = row || template || {name:'',type:'feed',category:'',tier:'媒体转述',url:'',topic:'',enabled:true,match:true};
  const topics = [['','按所有已启用领域分类'], ...profile.topics.map(t => [t.id, t.name])];
  watchForm('watch-channel-form', row ? '编辑信源' : '添加信源',
    `<div class="form-pair">
      <label>信源名称<input name="name" required maxlength="100" value="${esc(source.name)}"></label>
      <label>采集方式<select name="type">${watchOptions(Object.entries(watchModes), source.type || 'bookmark')}</select></label></div>
    <div data-watch-url><label>订阅或网站地址<input type="url" name="url" maxlength="4096" value="${esc(source.url)}" placeholder="https://"></label></div>
    <label data-watch-site>公开站点<select name="site">${watchOptions([['','请选择站点'], ...Object.entries(sites).map(([id,entry]) =>
      [id, `${entry.name} · ${entry.feed ? '新闻索引' : '公开网页'}`])],source.site)}</select></label>
    <div class="watch-feed-test" data-watch-feed><button type="button" class="button button-outline" data-watch="check-feed">测试订阅</button>
      <div class="subtle" data-watch-preview aria-live="polite">读取标题和发布日期预览。</div></div>
    <div class="form-pair">
      <label>来源类别<input name="category" maxlength="40" value="${esc(source.category)}" placeholder="例如 港媒、药企"></label>
      <label>信源层级<select name="tier">${watchOptions(tiers.map(t => [t,t]),source.tier)}</select></label></div>
    <label>关联领域<select name="topic">${watchOptions(topics,source.topic)}</select></label>
    <label class="check-label" data-watch-check-row><input type="checkbox" name="match" ${source.match ? 'checked' : ''}> 只收录命中该领域关键词的文章</label>
    <label class="check-label" data-watch-ai-row><input type="checkbox" name="ai" ${source.ai ? 'checked' : ''}> 检索时同时要求含 AI 相关词</label>
    <label class="check-label" data-watch-enabled-row><input type="checkbox" name="enabled" ${source.enabled !== false ? 'checked' : ''}> 启用采集</label>`,
    row ? `<button type="button" class="button watch-remove" data-watch="delete-channel" data-id="${esc(row.id)}">移除信源</button>` : '');
  const form = watchDialog.querySelector('form');
  form.dataset.id = row?.id || template?.id || '';
  updateSourceFields(form);
}

function openTemplates() {
  const {profile, templates} = watchState.data;
  const options = templates.filter(t => !profile.channels.some(c => c.id === t.id || (c.type === (t.type || 'bookmark') && t.url && c.url === t.url && c.topic === (t.topic || ''))));
  watchDialog.innerHTML = `<div class="dialog-body"><div class="dialog-header"><h2 id="watch-dialog-title">信源模板</h2>
    <button type="button" class="icon-button" data-action="close-dialog" aria-label="关闭">×</button></div>
    <div>${options.map(t => `<div class="watch-row"><div><strong>${external(t.url,t.name) || esc(t.name)}</strong>
    <p class="subtle">${esc(t.category)} · ${sourceMode(t)}</p></div>
    <button class="button button-outline" data-watch="use-template" data-id="${esc(t.id)}">使用</button></div>`).join('') ||
    noResults('所有模板都已加入信源')}</div></div>`;
  if (!watchDialog.open) watchDialog.showModal();
}

function openOrganization() {
  const org = watchState.data.profile.organization;
  watchForm('watch-organization-form','配置观察对象',
    `<label>机构名称<input name="name" value="${esc(org.name)}" maxlength="80" placeholder="留空可关闭机构观察"></label>
    ${wordField('aliases','别名，每行一个',org.aliases,'例如公司简称、英文名')}
    ${wordField('keywords','关注方向，每行一个',org.keywords,'例如自主实验室、分子设计')}`);
}

function watchError(err) {
  const message = watchDialog.querySelector('[data-watch-error]');
  if (watchDialog.open && message) {
    message.textContent = err.message;
    message.hidden = false;
  } else toast(err.message);
}

async function saveWatch(mutate) {
  if (watchState.saving) return;
  const profile = structuredClone(watchState.data.profile);
  mutate(profile);
  watchState.saving = true;
  try {
    const saved = await api('/api/watch-profile', profile);
    watchState.data.profile = saved;
    if (watchDialog.open) watchDialog.close();
    toast('配置已保存。');
    if (state.view === 'sources') await render();
  } finally {
    watchState.saving = false;
  }
}

async function checkFeed(button) {
  const form = button.closest('form');
  const preview = form.querySelector('[data-watch-preview]');
  const field = form.elements.type.value === 'site' ? form.elements.site : form.elements.url;
  if (!field.reportValidity()) return;
  button.disabled = true;
  preview.textContent = '正在读取信源…';
  try {
    const feed = await api('/api/feed-check', {[field.name]:field.value});
    preview.innerHTML = `<strong>${esc(feed.title || '订阅')}</strong> · ${num(feed.count)} 条可读取` +
      (feed.items.length ? `<ul>${feed.items.map(item => `<li>${external(item.url,item.title)} · ${esc(item.event_day || '日期未知')}</li>`).join('')}</ul>` : '');
  } catch (err) {
    preview.textContent = err.message;
  } finally { button.disabled = false; }
}

async function watchClick(button) {
  const {watch:action, id, tab} = button.dataset;
  const {data} = watchState;
  const channel = data?.profile.channels.find(c => c.id === id);
  const topic = data?.profile.topics.find(t => t.id === id);
  if (action === 'import') return document.querySelector('#subscriptions-file').click();
  if (action === 'export') return exportSubscriptions(data.profile);
  if (action === 'tab') {
    watchState.tab = tab;
    await go('sources');
  } else if (action === 'add-channel' || action === 'edit-channel') openChannelEditor(channel);
  else if (action === 'add-topic' || action === 'edit-topic') openTopicEditor(topic);
  else if (action === 'organization') openOrganization();
  else if (action === 'templates') openTemplates();
  else if (action === 'use-template') {
    const template = data.templates.find(t => t.id === id);
    openChannelEditor(undefined, template);
  } else if (action === 'import-bookmark') {
    const row = data.sources.find(s => s.id === id);
    openChannelEditor(undefined, {type:'bookmark', name:row.name, url:row.url, category:row.source_type, tier:row.tier || '媒体转述'});
  } else if (action === 'check-feed') await checkFeed(button);
  else if (action === 'toggle-channel' || action === 'toggle-topic') {
    const key = action.endsWith('-channel') ? 'channels' : 'topics';
    await saveWatch(profile => {
      const target = profile[key].find(row => row.id === id);
      target.enabled = !target.enabled;
    });
  } else if (action === 'delete-channel' || action === 'delete-topic') {
    if (action === 'delete-topic' && data.profile.channels.some(c => c.topic === id)) {
      throw new Error('这个领域关联了信源。请先修改这些信源的关联领域，或移除它们。');
    }
    if (!window.confirm(`移除「${(action === 'delete-topic' ? topic : channel).name}」的配置？`)) return;
    await saveWatch(profile => {
      const key = action.endsWith('-channel') ? 'channels' : 'topics';
      profile[key] = profile[key].filter(row => row.id !== id);
    });
  }
}

function watchWords(value) {
  return value.split(/[\n，、,]+/).map(word => word.trim()).filter(Boolean);
}

async function watchSubmit(form, fields) {
  if (form.id === 'watch-quick-form') return saveSubscriptions(form);
  const id = form.dataset.id || crypto.randomUUID();
  const replace = (rows, value) => {
    const index = rows.findIndex(row => row.id === value.id);
    if (index < 0) rows.push(value);
    else rows[index] = value;
  };
  try {
    await saveWatch(profile => {
      if (form.id === 'watch-topic-form') {
        replace(profile.topics, {id, name:fields.name, enabled:form.elements.enabled.checked, keywords:watchWords(fields.keywords)});
      } else if (form.id === 'watch-organization-form') {
        profile.organization = {name:fields.name, aliases:watchWords(fields.aliases), keywords:watchWords(fields.keywords)};
      } else {
        replace(profile.channels, {id, ...fields, enabled:fields.type === 'bookmark' || form.elements.enabled.checked,
          match:form.elements.match.checked, ai:form.elements.ai.checked});
      }
    });
  } catch (error) { watchError(error); }
}

async function openManual() {
  const config = await api('/api/watch-profile');
  const form = manualDialog.querySelector('form');
  const names = [...new Set([...config.topics.filter(t => t.enabled).map(t => t.name), ...state.manualTopics])];
  form.elements.topic.innerHTML = watchOptions(names.map(name => [name, name]), form.elements.topic.value);
  const sources = config.channels.filter(c => c.type === 'bookmark');
  form.querySelector('[data-bookmark-field]').hidden = !sources.length;
  form.elements.bookmark.innerHTML = watchOptions([['','手动填写'], ...sources.map(c => [c.id,c.name])], '');
  for (const option of form.elements.bookmark.options) {
    const source = sources.find(c => c.id === option.value);
    if (source) {
      option.dataset.source = source.name;
      option.dataset.tier = source.tier;
      option.dataset.topic = config.topics.find(t => t.id === source.topic)?.name || '';
    }
  }
  manualDialog.showModal();
}

function applyManualBookmark(form) {
  const selection = form.elements.bookmark.selectedOptions[0]?.dataset;
  if (!selection?.source) return;
  form.elements.source.value = selection.source;
  form.elements.tier.value = selection.tier;
  if ([...form.elements.topic.options].some(o => o.value === selection.topic)) form.elements.topic.value = selection.topic;
}
