"use strict";

const subscriptionPresets = [
  {name:'模型与产品', detail:'厂商官方发布', topics:['companies'], ids:['openai','deepmind','nvidia','qwen','deepseek']},
  {name:'科研与制药', detail:'论文、机构与监管', topics:['science','drug'], tiers:['一手发布','论文预印本','监管原文']},
  {name:'医疗与生物科技', detail:'临床、药企与媒体', topics:['health','biotech']},
  {name:'全部方向', detail:'启用所有领域与信源'},
];

function quickSubscriptions({profile}) {
  const choices = (rows, key) => rows.map(row => `<label class="sub-choice">
    <input type="checkbox" name="${key}" value="${esc(row.id)}" ${row.enabled ? 'checked' : ''}>${esc(row.name)}</label>`).join('');
  const sources = profile.channels.filter(c => c.type !== 'bookmark');
  const presets = subscriptionPresets.map((p,i) => `<button type="button" class="sub-preset" data-preset="${i}">
    <strong>${p.name}</strong><small>${p.detail}</small></button>`).join('');
  return `<form id="watch-quick-form" class="panel pad">
    <div class="section-heading"><h2>想跟进哪些动态？</h2>
      <div class="watch-actions">
        <button type="button" class="button button-outline" data-watch="export">导出订阅</button>
        <button type="button" class="button button-outline" data-watch="import">导入订阅</button>
        <input type="file" accept=".json,application/json" hidden id="subscriptions-file">
      </div></div>
    <div class="sub-presets">${presets}</div>
    <p class="subtle">方案会重新勾选领域和信源，保留下面的筛选词。保存后生效。</p>
    <fieldset><legend>关注领域</legend><div class="watch-actions">${choices(profile.topics,'topic') || '请先在「关注领域」添加领域。'}</div></fieldset>
    <fieldset><legend>采集信源</legend>
      <div class="watch-actions">${choices(sources,'channel')}</div>
      <p class="subtle" data-empty hidden>没有匹配的信源，请调整领域、关键词或添加信源。</p>
    </fieldset>
    <div class="sub-filters">
      <label>至少包含一个词<input name="include" value="${esc(profile.filters.include.join('，'))}" placeholder="例如 Agent，智能体"></label>
      <label>排除任意一个词<input name="exclude" value="${esc(profile.filters.exclude.join('，'))}" placeholder="例如 招聘，活动报名"></label>
    </div>
    <p class="subtle">用逗号分隔，每栏最多 30 个。检查所有通道返回的标题和摘要，排除词优先。留空不限，不改变已有资讯。</p>
    <div class="sub-footer"><output aria-live="polite"></output><div class="watch-actions">
      <button type="reset" class="button button-outline">撤销修改</button>
      <button type="submit" class="button button-primary">保存订阅</button></div></div>
    </form>`;
}

function bindSubscriptions(profile) {
  const form = document.querySelector('#watch-quick-form');
  const topics = [...form.querySelectorAll('[name=topic]')];
  const channels = [...form.querySelectorAll('[name=channel]')];
  const sources = new Map(profile.channels.map(c => [c.id,c]));
  const collect = screen.querySelector('[data-action=collect]');
  const wasDisabled = collect.disabled;
  function preview() {
    const enabled = new Set(topics.filter(t => t.checked).map(t => t.value));
    const domains = profile.topics.filter(t => enabled.has(t.id));
    let count = 0;
    for (const box of channels) {
      const c = sources.get(box.value);
      const eligible = domains.some(t => (!c.topic || t.id === c.topic) && ((['feed','site'].includes(c.type) && !c.match) || t.keywords.length));
      box.closest('label').hidden = !eligible;
      if (eligible && box.checked) count++;
    }
    const dirty = [...topics,...channels].some(b => b.checked !== b.defaultChecked) ||
      ['include','exclude'].some(k => form.elements[k].value !== form.elements[k].defaultValue);
    form.querySelector('[data-empty]').hidden = channels.some(box => !box.closest('label').hidden);
    form.querySelector('output').textContent = `${enabled.size} 个领域 · ${count} 个通道${dirty ? ' · 尚未保存' : ''}${count ? '' : ' · 暂停采集'}`;
    screen.querySelector('.titlebar p').textContent = dirty
      ? `${count} 个通道 · ${enabled.size} 个领域 · 保存后生效`
      : `${count} 个通道已就绪 · ${enabled.size} 个领域已启用`;
    collect.disabled = wasDisabled || dirty;
    form.querySelector('[data-watch=export]').disabled = dirty;
    form.querySelector('[data-watch=import]').disabled = dirty;
    form.querySelector('[type=reset]').disabled = !dirty;
  }
  form.addEventListener('input', preview);
  form.addEventListener('reset', () => requestAnimationFrame(preview));
  form.addEventListener('click', event => {
    const button = event.target.closest('[data-preset]');
    if (!button) return;
    const preset = subscriptionPresets[button.dataset.preset];
    for (const box of topics) box.checked = !preset.topics || preset.topics.includes(box.value);
    for (const box of channels) {
      const c = sources.get(box.value);
      box.checked = (!preset.topics || !c.topic || preset.topics.includes(c.topic)) &&
        (!preset.tiers || preset.tiers.includes(c.tier)) && (!preset.ids || preset.ids.includes(c.id));
    }
    preview();
  });
  form.querySelector('#subscriptions-file').addEventListener('change', importSubscriptions);
  preview();
}

function saveSubscriptions(form) {
  const values = new FormData(form);
  const topics = new Set(values.getAll('topic'));
  const channels = new Set(values.getAll('channel'));
  return saveWatch(profile => {
    for (const t of profile.topics) t.enabled = topics.has(t.id);
    for (const c of profile.channels) {
      if (c.type !== 'bookmark') c.enabled = channels.has(c.id);
    }
    profile.filters = {include:watchWords(values.get('include')), exclude:watchWords(values.get('exclude'))};
  });
}

function exportSubscriptions({topics, channels, filters}) {
  if (!confirm('导出领域、筛选词、信源及书签。文件含完整链接，分享前请检查私人地址和访问令牌。')) return;
  const json = JSON.stringify({format:'ai-news-observer/v1', topics, channels, filters}, null, 2);
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([json], {type:'application/json'}));
  link.download = 'ai-news-subscriptions.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

async function importSubscriptions(event) {
  const input = event.target;
  const file = input.files[0];
  input.value = '';
  if (!file) return;
  try {
    if (file.size > 1000000) throw new Error('订阅文件超过 1 MB。');
    const {format, topics, channels, filters} = JSON.parse(await file.text()) || {};
    if (format !== 'ai-news-observer/v1' || !Array.isArray(topics) || !Array.isArray(channels) ||
        !Array.isArray(filters?.include) || !Array.isArray(filters?.exclude) ||
        [...topics,...channels].some(r => typeof r?.enabled !== 'boolean') ||
        channels.some(c => typeof c.match !== 'boolean' || typeof c.ai !== 'boolean')) {
      throw new Error('请选择从「导出订阅」保存的 JSON 文件。');
    }
    if (!input.isConnected) return;
    const hosts = new Set(channels.filter(c => c.type === 'feed').map(c => new URL(c.url).hostname));
    const preview = `${topics.length} 个领域 · ${channels.length} 个信源及书签\nRSS 域名：${[...hosts].join('、') || '无'}`;
    if (!confirm(`${preview}\n将替换现有订阅及筛选词，保留资讯、机构观察和定时计划。下次采集会使用新配置。仅导入可信文件，建议先导出备份。继续？`)) return;
    await saveWatch(profile => Object.assign(profile, {topics,channels,filters}));
  } catch (err) {
    watchError(err instanceof SyntaxError ? new Error('无法读取 JSON，请检查文件格式。') : err);
  }
}
