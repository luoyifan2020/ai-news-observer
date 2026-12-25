"use strict";

const subscriptionPresets = [
  {name:'模型与产品', detail:'厂商官方发布', topics:['companies'], ids:['openai','deepmind','nvidia','qwen','deepseek']},
  {name:'科研与制药', detail:'论文、机构与监管', topics:['science','drug'], tiers:['一手发布','论文预印本','监管原文']},
  {name:'医疗与生物科技', detail:'临床、药企与媒体', topics:['health','biotech']},
  {name:'全部方向', detail:'启用所有领域与信源'},
];

function bundlePicker({items, first, applied}) {
  const current = items.find(b => b.id === applied?.id);
  return `<section id="bundle-picker" class="panel bundle-picker" aria-labelledby="bundle-title">
    <div class="section-heading">
      <h2 id="bundle-title">想追什么？</h2>
      ${current ? `<div class="watch-actions"><span class="bundle-active">最近应用 · ${esc(current.name)}</span>
        <button type="button" class="button button-subtle" data-bundle-undo>撤回上次应用</button></div>`
        : '<span class="subtle">8 组内置模板 · 可自由组合</span>'}
    </div>
    <div class="bundle-grid" role="group" aria-label="选择关注方向">
      ${items.map(b => `<button type="button" data-bundle="${esc(b.id)}" aria-pressed="${b.id === (current?.id || '01')}">
        <strong>${esc(b.name)}</strong><small>${esc(b.hint)}</small></button>`).join('')}
    </div>
    <div class="bundle-split">
      <div>
        <h3>用来做什么？</h3>
        <div class="segments" role="group" aria-label="用途">
          <button type="button" data-purpose="brief">每日速览</button>
          <button type="button" data-purpose="full">专题跟踪</button>
        </div>
        <div class="bundle-proposal" aria-live="polite"></div>
      </div>
      <div class="bundle-example"></div>
    </div>
    <div class="bundle-footer">
      ${first ? '' : `<div class="segments" role="group" aria-label="应用方式">
        <button type="button" data-mode="merge">合并</button>
        <button type="button" data-mode="replace">替换</button>
      </div>`}
      <div class="bundle-changes" aria-live="polite"></div>
      <button type="button" class="button button-subtle" data-bundle-cancel hidden>取消预览</button>
      <button type="button" class="button button-primary" data-bundle-apply disabled>应用模板</button>
    </div>
    <p class="bundle-warning" role="status" hidden>请先保存或撤销下方的手动修改，再使用模板。</p>
  </section>`;
}

function bindBundles(profile, bundles, collect) {
  const picker = screen.querySelector('#bundle-picker');
  const {first, applied, items} = bundles;
  const choice = {id:applied?.id || '01', purpose:applied?.purpose || 'brief',
    mode:first ? 'replace' : 'merge', revision:profile.revision};
  const proposal = picker.querySelector('.bundle-proposal');
  const changes = picker.querySelector('.bundle-changes');
  const apply = picker.querySelector('[data-bundle-apply]');
  const undo = picker.querySelector('[data-bundle-undo]');
  const cancel = picker.querySelector('[data-bundle-cancel]');
  const initialChoice = {...choice};
  const initiallyDisabled = collect.disabled || first;
  const label = collect.textContent;
  let request = 0, busy = false, pending = false, dirty = false, valid = false, picked = false;

  function lock(value = dirty) {
    dirty = value;
    picker.querySelector('.bundle-warning').hidden = !dirty;
    for (const b of picker.querySelectorAll('button')) b.disabled = dirty || busy;
    apply.disabled = dirty || busy || pending || !valid;
    const needsApply = picked && !dirty && (pending || valid);
    picker.dataset.subDirty = String(needsApply);
    cancel.hidden = first || !picked;
    collect.disabled = initiallyDisabled || dirty || busy || needsApply;
    collect.textContent = needsApply && !initiallyDisabled ? '请先应用订阅' : label;
    const retry = screen.querySelector('[data-action=retry-failed]');
    if (retry) retry.disabled = dirty || busy || needsApply;
  }

  async function preview() {
    const ticket = ++request;
    const item = items.find(b => b.id === choice.id);
    const sample = item.example;
    for (const b of picker.querySelectorAll('[data-bundle], [data-purpose], [data-mode]')) {
      const selected = b.dataset.bundle === choice.id || b.dataset.purpose === choice.purpose || b.dataset.mode === choice.mode;
      b.setAttribute('aria-pressed', selected);
    }
    picker.querySelector('.bundle-example').innerHTML = `
      <div><strong>历史样例</strong><span>${esc(sample.day)} · ${esc(sample.source)}</span></div>
      ${external(sample.url, sample.title)}<p>${esc(sample.reason)}</p>`;
    pending = true;
    lock();
    changes.textContent = '预览中…';
    proposal.textContent = '';
    try {
      const result = await api('/api/bundle', {...choice, action:'preview'});
      if (ticket !== request || !picker.isConnected) return;
      const {selected, before, after, added, paused} = result;
      proposal.innerHTML = `<strong>${choice.purpose === 'brief' ? '精选' : '本组共'} ${selected.length} 个通道</strong>
        <p>${selected.map(esc).join('、')}</p>`;
      const list = (label, rows) => rows.length ? `<p>${label} · ${rows.map(esc).join('、')}</p>` : '';
      const desc = first ? '应用模板后，可在下方自定义筛选词。'
        : '保留筛选词、书签和已收录的资讯。';
      const info = first ? `将启用 ${after} 个通道` : `${before} → ${after} 个通道 · 新开 ${added.length} · 暂停 ${paused.length}`;
      changes.innerHTML = !first && (added.length || paused.length)
        ? `<details><summary>${info}</summary>${list('新开', added)}${list('暂停', paused)}</details>`
        : `<strong>${info}</strong>`;
      changes.innerHTML += `<small>${desc}</small>`;
      valid = first || Boolean(added.length || paused.length);
      apply.textContent = !valid ? '已启用' : first ? '应用模板' : choice.mode === 'replace' ? '替换订阅' : '合并订阅';
    } catch (err) {
      if (ticket !== request || !picker.isConnected) return;
      valid = false;
      changes.textContent = err.message;
    } finally {
      if (ticket === request) { pending = false; lock(); }
    }
  }

  async function commit(action) {
    if (watchState.saving || dirty || busy) return;
    watchState.saving = busy = true;
    lock();
    try {
      await api('/api/bundle', {...choice, action});
      toast(action === 'undo' ? '已恢复上次应用前的订阅。' : '订阅已保存，点击「开始采集」获取资讯。');
      if (state.view === 'sources') await render();
    } catch (err) { watchError(err); }
    finally { watchState.saving = busy = false; lock(); }
  }
  picker.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button || button.disabled) return;
    if (button === apply) return commit('apply');
    if (button === undo) return commit('undo');
    if (button === cancel) {
      picked = false;
      Object.assign(choice, initialChoice);
      return preview();
    }
    picked = true;
    if (button.dataset.bundle) choice.id = button.dataset.bundle;
    if (button.dataset.purpose) choice.purpose = button.dataset.purpose;
    if (button.dataset.mode) choice.mode = button.dataset.mode;
    preview();
  });
  preview();
  return lock;
}

function quickSubscriptions({profile, bundles}) {
  const choices = (rows, key) => rows.map(row => `<label class="sub-choice">
    <input type="checkbox" name="${key}" value="${esc(row.id)}" ${row.enabled ? 'checked' : ''}>${esc(row.name)}</label>`).join('');
  const sources = profile.channels.filter(c => c.type !== 'bookmark');
  const presets = subscriptionPresets.map((p,i) => `<button type="button" class="sub-preset" data-preset="${i}">
    <strong>${p.name}</strong><small>${p.detail}</small></button>`).join('');
  return `${bundlePicker(bundles)}
    <details class="panel bundle-manual"><summary>自定义信源与筛选词 · 导入或导出订阅</summary>
    <form id="watch-quick-form" class="pad">
    <div class="section-heading"><h2>手动调整订阅</h2>
      <div class="watch-actions">
        <button type="button" class="button button-outline" data-watch="export">导出订阅</button>
        <button type="button" class="button button-outline" data-watch="import">导入订阅</button>
        <input type="file" accept=".json,application/json" hidden id="subscriptions-file">
      </div></div>
    <div class="sub-presets">${presets}</div>
    <p class="subtle">以上快捷选项会重新勾选领域和信源。手动保存后，上一次模板的撤回入口会关闭。</p>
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
    </form></details>`;
}

function bindSubscriptions(profile) {
  const form = document.querySelector('#watch-quick-form');
  const bundles = watchState.data.bundles;
  const collect = screen.querySelector('[data-action=collect]');
  const lockPicker = bindBundles(profile, bundles, collect);
  const topics = [...form.querySelectorAll('[name=topic]')];
  const channels = [...form.querySelectorAll('[name=channel]')];
  const sources = new Map(profile.channels.map(c => [c.id,c]));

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
      : bundles.first ? '选择方向和用途，应用模板后开始采集。'
      : `${count} 个通道已就绪 · ${enabled.size} 个领域已启用`;
    form.dataset.subDirty = String(dirty);
    lockPicker(dirty);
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
