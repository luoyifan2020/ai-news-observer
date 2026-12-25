"use strict";

function provenance(row) {
  const fields = [
    ['来源', [row.tier, ...(row.channel_names || [])].filter(Boolean).join(' · ')],
    ['命中词', row.matched_words?.join('、')],
    ['编号', row.identifier],
    ['版本', row.version_history?.length > 1 ? row.version_history.join(' → ') : row.version]
  ];
  return '<div class="evidence-facts">' + fields.filter(([,v]) => v).map(([label,v]) =>
    `<div><strong>${label}</strong><span>${esc(v)}</span></div>`).join('') + '</div>';
}

function outcome(c) {
  if (c.status) return c.status;
  if (c.error) return '失败';
  if (c.added) return '新增';
  if (c.duplicates) return '已去重';
  return c.filtered ? '全部过滤' : '成功零条';
}

function channelRows(result) {
  return (result.channels || []).map(c => {
    const counts = [c.pages ? `读取 ${num(c.pages)} 页` : '', `命中 ${num(c.hits)}`, `新增 ${num(c.added)}`,
      `去重 ${num(c.duplicates)}`, `过滤 ${num(c.filtered)}`].filter(Boolean).join(' · ');
    return `<div class="run-entry run-channel"><div>
      <strong>${esc(c.name)}</strong> <span class="chip ${c.error || c.limited ? 'chip-warn' : 'chip-green'}">${esc(outcome(c))}</span>
      <p class="subtle">${counts}</p>
      ${c.error ? `<p class="error">${esc(c.error)}</p>` : ''}
      ${c.note || c.limited ? `<p class="limit-note">${esc(c.note || '本轮已达上限，可能还有更多。')}</p>` : ''}
    </div></div>`;
  }).join('');
}

function latestRun(data) {
  const run = data.runs?.[0];
  if (!run) return '';
  const result = run.result || {}, channels = result.channels || [];
  const failed = channels.filter(c => c.error);
  const limited = channels.filter(c => c.limited).length;
  const label = run.kind === '重试' ? '最近重试' : '最近采集';
  const when = esc(run.started_at.replace('T',' ').slice(0,16));
  if (run.status === '运行中') return `<section class="panel run-summary" role="status">
    <strong>正在读取信源…</strong> 开始于 ${when}。程序会自动刷新，请保持启动窗口打开。</section>`;
  if (!channels.length) return `<section class="panel run-summary"><strong>${label} · ${when}</strong>
    <p class="error">${esc(result.error || '本轮未完成，可重新采集。')}</p></section>`;
  const statuses = ['成功零条','全部过滤','已去重'].map(name =>
    `<span>${name} <b>${channels.filter(c => outcome(c) === name).length}</b></span>`).join('');
  const retry = failed.some(c => data.active.includes(c.id)) && result.start && result.end && !data.bundles?.first;
  return `<section class="panel run-summary" aria-label="最近采集状态">
    <div class="section-heading"><h2>${label} · 新增 ${num(result.added)} 条</h2>
    <div class="watch-actions">
      ${retry ? '<button class="button button-outline" data-action="retry-failed">只重试失败通道</button>' : ''}
      <button class="button button-subtle" data-view="reports">查看日报 →</button>
    </div></div>
    <div class="run-counts"><span>成功 <b>${channels.length - failed.length}/${channels.length}</b></span>
      <span class="${failed.length ? 'error' : ''}">失败 <b>${failed.length}</b></span>
      <span class="${limited ? 'limit-note' : ''}">${result.limited == null ? '旧版上限未知' : '可能未取全 <b>'+limited+'</b>'}</span>${statuses}</div>
    ${limited ? '<p class="limit-note">部分通道达到上限或读取中断，可能还有更多。可缩短时间范围或细化领域检索词。</p>' : ''}
    ${result.report_error ? `<p class="error">日报生成失败 · ${esc(result.report_error)}</p>` : ''}
    <details><summary>${esc(result.start)} 至 ${esc(result.end)} · 通道明细</summary>
      <p class="subtle">${when} 启动 · 以上数字按通道统计。“成功零条”指本期未返回有效条目，过滤和去重另列。失败含部分失败。</p>
      ${channelRows(result)}</details>
  </section>`;
}

// Preserve any in-progress edits while a background job is running.
function followRun(version) {
  state.polling = setTimeout(async () => {
    if (version !== state.version) return;
    try {
      const data = await api('/api/status');
      if (version !== state.version) return;
      if (data.runs[0]?.status === '运行中') return followRun(version);
      if (screen.querySelector('form:focus-within, [data-sub-dirty="true"]') || document.querySelector('dialog[open]')) {
        toast('采集结束，保存编辑后刷新即可查看。');
        return;
      }
      await render();
    } catch (e) {
      if (version === state.version) toast('服务暂时不可用，请确认程序仍在运行。');
    }
  }, 1700);
}
