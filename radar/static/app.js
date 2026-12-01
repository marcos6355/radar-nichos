'use strict';
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num = n => {
  if (n === null || n === undefined) return '—';
  const a = Math.abs(n);
  for (const [u, d] of [['B',1e9],['M',1e6],['K',1e3]]) if (a >= d) return (n / d).toFixed(1) + u;
  return String(Math.round(n));
};
const mmss = s => s == null ? '—' : `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
const yt = id => 'https://www.youtube.com/watch?v=' + encodeURIComponent(id);
const channelUrl = id => 'https://www.youtube.com/channel/' + encodeURIComponent(id) + '/videos';
const store = {
  get: k => { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} },
};

const view = Object.assign({ tab: 'tracking', sort: 'best_score', dir: 'desc', page: 0 }, store.get('radar-view') || {});
view.page = 0;
let state = null, data = { rows: [], total: 0, page_size: 50 }, running = false;
const selected = new Set(), open = new Set();

function toast(msg) {
  const t = $('#toast');
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.hidden = true, 4500);
}

async function api(path, body) {
  const opts = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Radar': '1' }, body: JSON.stringify(body) };
  let res, json;
  try { res = await fetch(path, opts); json = await res.json(); }
  catch (e) { toast('No hay respuesta del radar. ¿Está abierta la ventana de iniciar.bat?'); throw e; }
  if (!res.ok) { toast(json.error || 'Error'); throw new Error(json.error); }
  return json;
}

function options(el, list, first) {
  const keep = el.value;
  el.innerHTML = `<option value="">${esc(first)}</option>` +
    list.map(o => { const [v, l] = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(v)}">${esc(l)}</option>`; }).join('');
  el.value = [...el.options].some(o => o.value === keep) ? keep : '';
}

const RULE_LABELS = {
  track_max_age_days: 'Seguimiento: edad máx. del canal (días)', outlier_score: 'Outlier Score mínimo (x)',
  outlier_min_views: 'Outlier: visitas mínimas', track_min_views: 'Seguimiento: o vídeo con visitas ≥',
  discard_max_subs: 'Archivar si supera subs', discard_max_age_days: 'Archivar sin outliers con edad > (días)',
  radar_stale_days: 'Archivar tras días sin crecer', spike_views_gain: 'Pico: visitas en 24 h',
  spike_views_pct: 'Pico: y % del total', spike_subs_gain: 'Pico: subs en 24 h', spike_subs_pct: 'Pico: y % de subs',
  spike_video_vph: 'Pico: VPH de un vídeo',
};

function fillRules() {
  $('#rulesForm').innerHTML = Object.entries(state.rules).map(([k, v]) =>
    `<label>${esc(RULE_LABELS[k] || k)}<input type="number" min="0" step="any" name="${esc(k)}" value="${esc(v)}"></label>`).join('');
}

async function loadState() {
  const first = state === null;
  state = await api('/api/state');
  const f = $('#filters').elements;
  options(f.niche, state.niches, 'Todos');
  options(f.subniche, state.subniches.filter(s => !f.niche.value || s[0] === f.niche.value).map(s => s[1]), 'Todos');
  options(f.style, state.styles, 'Cualquiera');
  options(f.language, state.languages, 'Cualquiera');
  const tags = state.tags.map(t => [String(t.id), t.name]);
  options(f.tag, tags, 'Cualquiera');
  options($('#bulkTag'), tags, 'Etiqueta…');
  $('#tagList').innerHTML = state.tags.map(t => `<span class="badge">${esc(t.name)} <button data-deltag="${t.id}" title="Borrar etiqueta">×</button></span>`).join('') || '<small>Aún no hay etiquetas.</small>';
  $$('#tabs button').forEach(b => { b.classList.toggle('on', b.dataset.tab === view.tab); b.querySelector('span').textContent = `(${state.counts[b.dataset.tab] || 0})`; });
  $('#quota').textContent = `Cuota API hoy: ${state.quota.used.toLocaleString('es')} / ${state.quota.limit.toLocaleString('es')}`;
  $('#aiToggle').checked = state.ai.enabled;
  $('#aiToggle').disabled = !state.ai.available;
  $('#aiSearch').style.opacity = state.ai.enabled ? 1 : .45;
  $('#genBtn').disabled = !state.ai.enabled;
  $$('.aibtns button').forEach(b => b.disabled = !state.ai.enabled);
  $('#classifyBtn').textContent = `Clasificar pendientes con IA (${state.ai.pending})`;
  $('#oldBtn').textContent = `Revisar descartados antiguos (${state.old_pending})`;
  $('#oldBtn').hidden = !state.old_pending;
  if (first) fillRules();
  const j = state.job;
  $('#job').hidden = !j;
  if (j) {
    $('#jobLabel').textContent = j.label + (j.running ? '…' : j.status === 'done' ? ' — terminado' : j.status === 'error' ? ' — error' : ' — detenido');
    $('#jobStep').textContent = j.running ? j.step : '';
    $('#jobCancel').hidden = !j.running;
    $('#jobLog').textContent = j.lines.join('\n');
  }
  const was = running;
  running = !!(j && j.running);
  $('#refreshBtn').disabled = running;
  if (was && !running) { await loadState(); await loadRows(); }
}

function filterParams() {
  const p = new URLSearchParams(view);
  for (const el of $('#filters').elements) {
    if (!el.name) continue;
    if (el.type === 'checkbox') { if (el.checked) p.set(el.name, '1'); }
    else if (el.value !== '') p.set(el.name, el.value);
  }
  return p;
}

let rowsRequest = 0;
async function loadRows() {
  const mine = ++rowsRequest;
  const res = await api('/api/channels?' + filterParams());
  if (mine !== rowsRequest) return;
  data = res;
  if (!data.rows.length && view.page > 0) { view.page = 0; return loadRows(); }
  renderRows();
  store.set('radar-view', view);
}

const REASONS = { opportunity: 'oportunidad', spike: 'pico de crecimiento', giant: 'canal gigante', old: 'antiguo sin outliers',
  stale: 'sin crecimiento', deleted: 'eliminado', manual: 'a mano', shorts: 'solo Shorts' };

function videoCell(v) {
  if (!v) return '<span class="mute">sin vídeos guardados de más de 4 min</span>';
  return `<div class="vid">${v.thumbnail ? `<img src="${esc(v.thumbnail)}" loading="lazy" alt="">` : ''}<div>
    <a href="${yt(v.id)}" target="_blank" rel="noopener">${esc(v.title)}</a><div class="mute">${esc(v.published)}</div></div></div>`;
}

function videoCols(v) {
  if (!v) return '<td class="n">—</td>'.repeat(7);
  const ratio = x => x == null ? '—' : x.toFixed(1) + 'x';
  return `<td class="n">${mmss(v.duration)}</td><td class="n">${num(v.views)}</td>
    <td class="n ${v.outlier ? 'out' : ''}" title="vs suscriptores: ${ratio(v.score_subs)} · vs media: ${ratio(v.score_avg)}">${ratio(v.score)}</td>
    <td class="n ${v.vph_recent ? '' : 'mute'}">${num(v.vph)}</td>
    <td class="n">${num(v.gain_24h)}</td><td class="n">${num(v.gain_48h)}</td><td class="n">${num(v.gain_7d)}</td>`;
}

function renderRows() {
  $('#rows').innerHTML = data.rows.map(r => {
    const info = [r.subniche, r.content_style, r.estimated_rpm_tier && 'RPM ' + r.estimated_rpm_tier,
      r.is_faceless && 'faceless: ' + r.is_faceless].filter(Boolean);
    const main = `<tr>
      <td><input type="checkbox" data-sel="${esc(r.id)}" ${selected.has(r.id) ? 'checked' : ''}></td>
      <td><a href="${channelUrl(r.id)}" target="_blank" rel="noopener"><b>${esc(r.title)}</b></a>${r.status_locked ? ' 📌' : ''}
        <div class="mute">${esc(r.handle)}${r.status_reason ? ' · ' + esc(REASONS[r.status_reason] || r.status_reason) : ''}</div>
        ${r.tags.map(t => `<span class="badge">${esc(t.name)}</span>`).join('')}</td>
      <td>${esc(r.niche)}<div class="mute">${info.map(esc).join(' · ')}</div></td>
      <td class="n">${r.age_days == null ? '—' : r.age_days + ' d'}<div class="mute">${r.age_months == null ? '' : r.age_months + ' meses'}</div></td>
      <td class="n">${num(r.subscribers)}</td><td class="n">${num(r.subs_gain)}</td><td class="n">${num(r.avg_views)}</td>
      <td>${videoCell(r.videos[0])}${r.video_total > 1 ? `<button data-more="${esc(r.id)}" class="mute">${open.has(r.id) ? '▲ ocultar' : '▼ ' + (r.video_total - 1) + (r.video_total === 2 ? ' vídeo más' : ' vídeos más')}</button>` : ''}</td>
      ${videoCols(r.videos[0])}
      <td><div class="act">
        <button data-act="tracking" data-id="${esc(r.id)}" title="Fijar en seguimiento">Fijar</button>
        <button data-act="discarded" data-id="${esc(r.id)}">Descartar</button>
        ${r.status_locked ? `<button data-act="auto" data-id="${esc(r.id)}">Auto</button>` : ''}
        <button data-edit="${esc(r.id)}">Editar</button>
        <button data-similar="${esc(r.id)}">Buscar similares</button>
      </div></td></tr>`;
    const extra = open.has(r.id) ? r.videos.slice(1).map(v =>
      `<tr class="extra"><td colspan="7"></td><td>${videoCell(v)}</td>${videoCols(v)}<td></td></tr>`).join('') : '';
    return main + extra;
  }).join('') || '<tr><td colspan="16" class="mute">No hay canales con estos filtros.</td></tr>';
  $('#count').textContent = `${data.total} canales`;
  $('#selCount').textContent = `${selected.size} seleccionados`;
  $('#selAll').checked = data.rows.length > 0 && data.rows.every(r => selected.has(r.id));
  const pages = Math.max(1, Math.ceil(data.total / data.page_size));
  $('#pageInfo').textContent = `Página ${view.page + 1} de ${pages}`;
  $('#prev').disabled = view.page <= 0;
  $('#next').disabled = view.page >= pages - 1;
  $$('th[data-sort]').forEach(th => {
    th.classList.remove('sorted', 'asc', 'desc');
    if (th.dataset.sort === view.sort) th.classList.add('sorted', view.dir === 'asc' ? 'asc' : 'desc');
  });
}

async function reload() { await loadState(); await loadRows(); }

function dialog(title, bodyHtml, buttons) {
  $('#dlgTitle').textContent = title;
  $('#dlgBody').innerHTML = bodyHtml;
  $('#dlgMenu').innerHTML = '';
  for (const [label, fn, primary] of [...buttons, ['Cerrar']]) {
    const b = document.createElement('button');
    b.type = 'button'; b.textContent = label;
    if (primary) b.className = 'primary';
    b.onclick = async () => { if (!fn || await fn() !== false) $('#dialog').close(); };
    $('#dlgMenu').append(b);
  }
  if (!$('#dialog').open) $('#dialog').showModal();
}

async function launchSearch(text) {
  const keywords = text.split('\n').map(s => s.trim()).filter(Boolean);
  await api('/api/search', { keywords });
  toast('Búsqueda en marcha');
  await loadState();
}

function editDialog(r) {
  const sel = (name, opts, value) => `<select name="${name}"><option value="">(automático)</option>${opts.map(o => `<option ${o === value ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
  const locked = JSON.parse(r.locked_fields || '[]');
  dialog('Editar: ' + r.title, `
    <label>Nicho<input name="niche" value="${esc(r.niche)}"></label>
    <label>Subnicho<input name="subniche" value="${esc(r.subniche)}"></label>
    <label>Faceless${sel('is_faceless', ['Sí', 'No'], r.is_faceless)}</label>
    <label>Estilo${sel('content_style', state.styles_all, r.content_style)}</label>
    <label>RPM estimado${sel('estimated_rpm_tier', ['Bajo', 'Medio', 'Alto'], r.estimated_rpm_tier)}</label>
    <small>Lo que cambies queda bloqueado para la IA. Deja un campo vacío para desbloquearlo.${locked.length ? ' Bloqueados: ' + esc(locked.join(', ')) : ''}</small>`,
    [['Guardar', async () => {
      const fields = {};
      $$('#dlgBody [name]').forEach(el => { if (el.value !== String(r[el.name] ?? '')) fields[el.name] = el.value; });
      if (Object.keys(fields).length) { await api('/api/channels/edit', { id: r.id, fields }); await reload(); }
    }, true]]);
}

function similarDialog(r) {
  const run = async mode => {
    $('#dlgBody').innerHTML = '<p>Preparando búsquedas…</p>';
    try {
      const { keywords } = await api('/api/similar', { id: r.id, mode });
      dialog('Similares a ' + r.title, `<p><small>Deja solo las que quieras buscar (una por línea).</small></p><textarea id="simText" rows="12">${esc(keywords.join('\n'))}</textarea>`,
        [['Buscar', () => launchSearch($('#simText').value), true]]);
    } catch (e) { similarDialog(r); }
    return false;
  };
  const buttons = [['Manual (palabras de sus títulos)', () => run('manual'), true]];
  if (state.ai.enabled) buttons.push(['Con IA', () => run('ai')]);
  dialog('Buscar similares: ' + r.title, '<p>¿Cómo generamos las búsquedas?</p>', buttons);
}

const setStatus = async (ids, status) => { await api('/api/channels/status', { ids, status }); selected.clear(); await reload(); };

document.addEventListener('click', async e => {
  const b = e.target.closest('button, th, input[type=checkbox]');
  if (!b) return;
  const d = b.dataset;
  if (d.tab) { view.tab = d.tab; view.page = 0; selected.clear(); await reload(); }
  else if (b.tagName === 'TH' && d.sort) {
    view.dir = view.sort === d.sort && view.dir === 'desc' ? 'asc' : 'desc';
    view.sort = d.sort; view.page = 0; await loadRows();
  }
  else if (d.sel) { b.checked ? selected.add(d.sel) : selected.delete(d.sel); $('#selCount').textContent = `${selected.size} seleccionados`; }
  else if (b.id === 'selAll') { data.rows.forEach(r => b.checked ? selected.add(r.id) : selected.delete(r.id)); renderRows(); }
  else if (d.more) { open.has(d.more) ? open.delete(d.more) : open.add(d.more); renderRows(); }
  else if (d.act) await setStatus([d.id], d.act);
  else if (d.status) { if (selected.size) await setStatus([...selected], d.status); else toast('Marca algún canal primero'); }
  else if (d.edit) editDialog(data.rows.find(r => r.id === d.edit));
  else if (d.similar) similarDialog(data.rows.find(r => r.id === d.similar));
  else if (d.deltag) { if (confirm('¿Borrar esta etiqueta de todos los canales?')) { await api('/api/tags/delete', { id: d.deltag }); await reload(); } }
  else if (d.set) {
    const [name, value] = d.set.split('=');
    const el = $('#filters').elements[name];
    el.value = el.value === value ? '' : value;
    if (name === 'week_views') $$('[data-set^="week_views"]').forEach(x => x.classList.toggle('on', x.dataset.set === 'week_views=' + el.value));
    view.page = 0; await loadRows();
  }
});

$('#clearFilters').onclick = () => {
  $('#filters').reset(); $('#filters').elements.week_views.value = '';
  $$('.quick button').forEach(x => x.classList.remove('on'));
  view.page = 0; loadRows();
};
$('#filters').addEventListener('submit', e => e.preventDefault());
let typing;
$('#filters').addEventListener('input', e => {
  clearTimeout(typing);
  const name = e.target.name;
  typing = setTimeout(async () => {
    view.page = 0;
    if (name === 'niche') { $('#filters').elements.subniche.value = ''; await loadState(); }
    await loadRows();
  }, 350);
});
$('#prev').onclick = () => { view.page--; loadRows(); };
$('#next').onclick = () => { view.page++; loadRows(); };
$('#refreshBtn').onclick = async () => { await api('/api/refresh', {}); await loadState(); };
$('#jobCancel').onclick = async () => { await api('/api/job/cancel', {}); toast('Deteniendo…'); };
$('#searchBtn').onclick = () => launchSearch($('#keywords').value);
$('#genBtn').onclick = async () => {
  $('#genBtn').disabled = true;
  try { $('#keywords').value = (await api('/api/ai/keywords', { topic: $('#topic').value, language: $('#lang').value })).keywords.join('\n'); }
  finally { $('#genBtn').disabled = false; }
};
$('#aiToggle').onchange = async e => { try { await api('/api/ai', { enabled: e.target.checked }); } finally { await loadState(); } };
$('#classifyBtn').onclick = async () => { await api('/api/classify', {}); await loadState(); };
$('#reclassifyBtn').onclick = async () => { if (confirm('¿Volver a clasificar con IA todos los canales activos? Lo editado a mano no se toca.')) { await api('/api/classify', { force: true }); await loadState(); } };
$('#rulesSave').onclick = async () => {
  const body = Object.fromEntries($$('#rulesForm input').map(i => [i.name, i.value]));
  const r = await api('/api/rules', body);
  toast('Reglas aplicadas: ' + (Object.entries(r.changed).map(([k, v]) => `${v} → ${k}`).join(', ') || 'sin cambios'));
  await reload();
};
$('#rulesReset').onclick = async () => { await api('/api/rules', { reset: true }); await loadState(); fillRules(); await loadRows(); };
$('#oldBtn').onclick = async () => { await api('/api/recheck-old', {}); await loadState(); };
$('#tagAdd').onclick = async () => { await api('/api/tags', { name: $('#tagName').value }); $('#tagName').value = ''; await loadState(); };
async function bulkTag(remove) {
  if (!selected.size || !$('#bulkTag').value) return toast('Marca canales y elige una etiqueta');
  await api('/api/channels/tags', { ids: [...selected], tag: $('#bulkTag').value, remove });
  await reload();
}
$('#bulkTagAdd').onclick = () => bulkTag(false);
$('#bulkTagRemove').onclick = () => bulkTag(true);

(async () => {
  await loadState();
  await loadRows();
  await api('/api/auto-refresh', {});
  await loadState();
  setInterval(() => { if (running) loadState().catch(() => {}); }, 2500);
})();
