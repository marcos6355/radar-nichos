'use strict';
const $ = s => document.querySelector(s);
const $$ = s => [...document.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num = n => {
  if (n === null || n === undefined) return '—';
  const a = Math.abs(n);
  for (const [u, d] of [['B',1e9],['M',1e6],['K',1e3]]) if (a >= d) return (n / d).toFixed(a / d >= 100 ? 0 : 1).replace('.0', '') + u;
  return String(Math.round(n));
};
const mult = x => x == null ? '—' : (x >= 100 ? Math.round(x) : x.toFixed(1)) + 'x';
const mmss = s => s == null ? '—' : `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
const yt = id => 'https://www.youtube.com/watch?v=' + encodeURIComponent(id);
const channelUrl = id => 'https://www.youtube.com/channel/' + encodeURIComponent(id) + '/videos';
const age = d => d == null ? '—' : d < 60 ? d + ' días' : Math.round(d / 30.44) + ' meses';
const store = {
  get: k => { try { return JSON.parse(localStorage.getItem(k)); } catch (e) { return null; } },
  set: (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} },
};

const PAGES = {
  inicio: ['Inicio', 'Lo más interesante de lo que ha encontrado el radar'],
  nichos: ['Nichos', 'Ordenados de más a menos oportunidad para un canal nuevo'],
  videos: ['Vídeos outlier', 'Vídeos que rinden muy por encima de lo normal en su canal'],
  canales: ['Canales', 'Todo lo que el radar tiene guardado'],
  buscar: ['Buscar', 'Descubre canales nuevos'],
  ajustes: ['Ajustes', 'Reglas, etiquetas e IA'],
};
const usd = n => n == null ? '—' : '$' + num(n);
const rpmText = r => r ? `$${r.low}–${r.high}` : '—';
const rpmBadge = r => r ? `<span class="rpm ${r.tier.toLowerCase()}" title="Dólares por cada 1.000 visitas. Orientativo, ${r.source === 'nicho' ? 'típico de su nicho' : r.source === 'ia' ? 'estimado por la IA' : 'puesto por ti'}.">${rpmText(r)}</span>` : '';
const earnText = v => v.earn_low == null ? '—' : `${usd(v.earn_low)}–${usd(v.earn_high)}`;
const VIDEO_SORTS = [['score', 'Mayor outlier'], ['earn', 'Más ingresos estimados'], ['views', 'Más visitas'], ['vph', 'Más visitas por hora'], ['gain_24h', 'Más ganadas en 24 h'], ['published', 'Más recientes']];
const CHANNEL_SORTS = [['best_score', 'Mayor outlier'], ['best_earn', 'Más ingresos estimados'], ['rpm_high', 'Mayor RPM estimado'], ['best_views', 'Más visitas'], ['best_vph', 'Más visitas por hora'], ['gain_24h', 'Más ganadas en 24 h'], ['subscribers', 'Más suscriptores'], ['subs_gain', 'Más subs ganados'], ['age_days', 'Antigüedad'], ['avg_views', 'Media por vídeo'], ['title', 'Nombre']];
const REASONS = { opportunity: 'Oportunidad', spike: 'Pico de crecimiento', giant: 'Canal gigante', old: 'Antiguo sin outliers',
  stale: 'Sin crecimiento', deleted: 'Eliminado', manual: 'Puesto a mano', shorts: 'Solo Shorts' };
const RULE_LABELS = {
  track_max_age_days: 'Seguimiento: edad máx. del canal (días)', outlier_score: 'Outlier Score mínimo (x)',
  outlier_min_views: 'Outlier: visitas mínimas', track_min_views: 'Seguimiento: o vídeo con visitas ≥',
  discard_max_subs: 'Archivar si supera subs', discard_max_age_days: 'Archivar sin outliers con edad > (días)',
  radar_stale_days: 'Archivar tras días sin crecer', spike_views_gain: 'Pico: visitas en 24 h',
  spike_views_pct: 'Pico: y % del total', spike_subs_gain: 'Pico: subs en 24 h', spike_subs_pct: 'Pico: y % de subs',
  spike_video_vph: 'Pico: VPH de un vídeo',
};

const saved = store.get('radar-ui') || {};
const view = { page: 'inicio', tab: saved.tab || 'tracking', videoSort: saved.videoSort || 'score',
  channelSort: saved.channelSort || 'best_score', dir: 'desc', niche: saved.niche || '', pageNum: 0 };
let state = null, running = false, channelData = { rows: [], total: 0, page_size: 50 }, videoRows = [], request = 0;
const selected = new Set();
const channelsById = new Map();   // lo que se ha visto en pantalla, para la ficha del canal

function toast(msg) {
  const t = $('#toast');
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.hidden = true, 4500);
}

async function api(path, body) {
  const opts = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Radar': '1' }, body: JSON.stringify(body) };
  let res, json;
  try { res = await fetch(path, opts); json = await res.json(); }
  catch (e) { toast('El radar no responde. Cierra su ventana negra y vuelve a abrir iniciar.bat.'); throw e; }
  if (!res.ok) { toast(json.error || 'Error'); throw new Error(json.error); }
  return json;
}

function options(el, list, first) {
  const keep = el.value;
  el.innerHTML = (first === null ? '' : `<option value="">${esc(first)}</option>`) +
    list.map(o => { const [v, l] = Array.isArray(o) ? o : [o, o]; return `<option value="${esc(v)}">${esc(l)}</option>`; }).join('');
  el.value = [...el.options].some(o => o.value === keep) ? keep : (el.options[0] ? el.options[0].value : '');
}

/* ---------- trozos de HTML ---------- */
const avatar = c => c.avatar ? `<img class="avatar" src="${esc(c.avatar)}" loading="lazy" alt="">`
  : `<span class="avatar">${esc((c.title || '?').trim().charAt(0).toUpperCase())}</span>`;
const thumb = v => `<a class="thumb" href="${yt(v.id)}" target="_blank" rel="noopener">${v.thumbnail ? `<img src="${esc(v.thumbnail)}" loading="lazy" alt="">` : ''}`;
const nicheTag = n => n ? `<button type="button" class="tag niche" data-niche="${esc(n)}">${esc(n)}</button>` : '';

function videoCard(v) {
  const c = v.channel;
  channelsById.set(c.id, { ...c, videos: [...(channelsById.get(c.id)?.videos || []).filter(x => x.id !== v.id), v] });
  return `<article class="video">
    ${thumb(v)}<span class="mult ${v.outlier ? '' : 'no'}" title="Veces por encima de lo normal">${mult(v.score)}</span><span class="dur">${mmss(v.duration)}</span></a>
    <div class="video-body">
      <a class="video-title" href="${yt(v.id)}" target="_blank" rel="noopener" title="${esc(v.title)}">${esc(v.title)}</a>
      <div class="metrics">
        <div><b>${num(v.views)}</b><small>visitas</small></div>
        <div><b class="${v.vph_recent ? '' : 'mute'}">${num(v.vph)}</b><small>por hora</small></div>
        <div><b>${num(c.subscribers)}</b><small>subs</small></div>
        ${v.gain_24h != null ? `<div><b class="good">+${num(v.gain_24h)}</b><small>en 24 h</small></div>` : ''}
      </div>
      <div class="mute" title="Visitas / 1.000 x RPM estimado. Orientativo.">Ingresos est. <span class="earn">${earnText(v)}</span> · RPM ${rpmBadge(c.rpm)}</div>
      <div>${nicheTag(c.niche)}</div>
      <div class="video-foot">${avatar(c)}<div class="who">
        <button type="button" data-open="${esc(c.id)}">${esc(c.title)}</button>
        <small>${age(c.age_days)} de antigüedad · ${esc(v.published)}</small></div></div>
    </div></article>`;
}

const scoreClass = s => s >= 70 ? 'high' : s >= 45 ? 'mid' : '';
const thumbs = n => `<div class="thumbs">${[0, 1, 2].map(i => n.top[i] ? `<img src="${esc(n.top[i].thumbnail)}" loading="lazy" alt="" title="${esc(n.top[i].title)}">` : '<span></span>').join('')}</div>`;
const empty = text => `<div class="empty">${text}</div>`;

/* ---------- estado general ---------- */
async function loadState() {
  const first = state === null;
  state = await api('/api/state');
  const f = $('#filters').elements;
  const nicheSel = $('#niche');
  nicheSel.innerHTML = '<option value="">Todos los nichos</option>' + state.niches.map(n => `<option value="${esc(n)}">${esc(n)}${state.niche_counts ? ` (${state.niche_counts[n]})` : ''}</option>`).join('');
  if (view.niche && !state.niches.includes(view.niche)) view.niche = '';
  nicheSel.value = view.niche;
  $('#nichePick').classList.toggle('active', !!view.niche);
  options(f.subniche, state.subniches.filter(s => !view.niche || s[0] === view.niche).map(s => s[1]), 'Todos');
  options(f.style, state.styles, 'Cualquiera');
  options(f.language, state.languages, 'Cualquiera');
  const tags = state.tags.map(t => [String(t.id), t.name]);
  options(f.tag, tags, 'Cualquiera');
  options($('#bulkTag'), tags, 'Etiqueta…');
  $('#tagList').innerHTML = state.tags.map(t => `<span class="tag">${esc(t.name)} <button class="btn small ghost" data-deltag="${t.id}" title="Borrar etiqueta">✕</button></span>`).join('') || '<small>Aún no hay etiquetas.</small>';
  $$('#tabs button').forEach(b => { b.classList.toggle('on', b.dataset.tab === view.tab); b.querySelector('span').textContent = state.counts[b.dataset.tab] || 0; });

  const used = state.quota.used, limit = state.quota.limit;
  $('#quotaText').textContent = `${used.toLocaleString('es')} / ${limit.toLocaleString('es')}`;
  $('#quotaBar').style.width = Math.min(100, 100 * used / limit) + '%';
  $('#lastRefresh').textContent = state.last_refresh ? 'Actualizado ' + new Date(state.last_refresh).toLocaleString('es', { dateStyle: 'short', timeStyle: 'short' }) : 'Sin actualizar todavía';
  $('#aiToggle').checked = state.ai.enabled;
  $('#aiToggle').disabled = !state.ai.available;
  $('#genBtn').disabled = !state.ai.enabled;
  $('#aiHint').hidden = state.ai.enabled;
  $$('.btn.ai').forEach(b => b.disabled = !state.ai.enabled);
  $('#classifyBtn').textContent = `Clasificar pendientes (${state.ai.pending})`;
  $('#oldBtn').textContent = `Revisar 100 de ${state.old_pending}`;
  $('#oldCard').hidden = !state.old_pending;
  if (first) fillRules();

  const j = state.job;
  $('#job').hidden = !j;
  if (j) {
    $('#job').classList.toggle('done', !j.running);
    $('#jobLabel').textContent = j.running ? j.label : j.status === 'done' ? '✓ Terminado: ' + (j.lines.at(-1) || '') : j.status === 'error' ? (j.lines.at(-1) || 'Error') : 'Detenido';
    $('#jobStep').textContent = j.running ? j.step : '';
    const m = /^(\d+)\/(\d+)/.exec(j.step || '');
    $('#jobBar').style.width = j.running && m ? (100 * m[1] / m[2]) + '%' : '0';
    $('#jobBar').parentElement.hidden = !j.running;
    $('#jobCancel').hidden = !j.running;
    $('#jobLog').textContent = j.lines.join('\n');
  }
  const was = running;
  running = !!(j && j.running);
  $('#refreshBtn').disabled = running;
  if (was && !running) { await loadState(); await loadPage(); }
}

function fillRules() {
  $('#rulesForm').innerHTML = Object.entries(state.rules).map(([k, v]) =>
    `<label>${esc(RULE_LABELS[k] || k)}<input type="number" min="0" step="any" name="${esc(k)}" value="${esc(v)}"></label>`).join('');
}

/* ---------- páginas ---------- */
function route() {
  const page = location.hash.slice(1);
  view.page = PAGES[page] ? page : 'inicio';
  view.pageNum = 0;
  selected.clear();
  const listing = view.page === 'videos' || view.page === 'canales';
  $$('#nav a').forEach(a => a.classList.toggle('on', a.hash === '#' + view.page));
  $$('.page').forEach(p => p.classList.toggle('on', p.id === 'page-' + (listing ? 'listing' : view.page)));
  [$('#title').textContent, $('#subtitle').textContent] = PAGES[view.page];
  $('#nichePick').hidden = !listing;
  $('#tabs').hidden = view.page !== 'canales';
  $('#videoView').hidden = view.page !== 'videos';
  $('#channelView').hidden = view.page !== 'canales';
  $('#bulk').hidden = true;
  if (listing) {
    options($('#sort'), view.page === 'videos' ? VIDEO_SORTS : CHANNEL_SORTS, null);
    $('#sort').value = view.page === 'videos' ? view.videoSort : view.channelSort;
  }
  window.scrollTo(0, 0);
  loadPage();
}

function filterParams() {
  const p = new URLSearchParams();
  if (view.niche) p.set('niche', view.niche);
  const f = $('#filters').elements;
  for (const el of f) {
    if (!el.name || el.name.startsWith('ui_')) continue;
    if (el.type === 'checkbox') { if (el.checked) p.set(el.name, '1'); }
    else if (el.value !== '') p.set(el.name, el.value);
  }
  // edad del canal: mínimo y máximo, en días o en meses
  const perUnit = f.ui_age_unit.value === 'm' ? 30.44 : 1;
  if (f.ui_age_min.value !== '') p.set('min_age_days', Math.round(f.ui_age_min.value * perUnit));
  if (f.ui_age_max.value !== '') p.set('max_age_days', Math.round(f.ui_age_max.value * perUnit));
  p.set('page', view.pageNum);
  return p;
}

async function loadPage() {
  const mine = ++request;
  store.set('radar-ui', { tab: view.tab, videoSort: view.videoSort, channelSort: view.channelSort, niche: view.niche });
  if (view.page === 'inicio') {
    const [o, n] = [await api('/api/overview'), await api('/api/niches')];
    if (mine === request) renderHome(o, n);
  } else if (view.page === 'nichos') {
    const n = await api('/api/niches');
    if (mine === request) renderNiches(n);
  } else if (view.page === 'videos') {
    const p = filterParams(); p.set('sort', view.videoSort);
    const res = await api('/api/videos?' + p);
    if (mine === request) renderVideos(res);
  } else if (view.page === 'canales') {
    const p = filterParams(); p.set('tab', view.tab); p.set('sort', view.channelSort); p.set('dir', view.dir);
    const res = await api('/api/channels?' + p);
    if (mine !== request) return;
    if (!res.rows.length && view.pageNum > 0) { view.pageNum = 0; return loadPage(); }
    channelData = res;
    renderChannels();
  }
}

function renderHome(o, all) {
  const ranked = all.niches.filter(n => n.ranked);
  $('#stats').innerHTML = [
    [state.counts.tracking || 0, 'canales en seguimiento', '#canales'],
    [o.week_outliers, 'outliers en los últimos 7 días', '#videos'],
    [ranked.length, 'nichos comparados', '#nichos'],
    [ranked[0] ? ranked[0].niche : '—', 'mejor nicho ahora', '#nichos'],
  ].map(([v, l, href], i) => `<a class="stat" href="${href}"><b ${i === 3 ? 'style="font-size:19px;padding:6px 0"' : ''}>${esc(v)}</b><span>${l}</span></a>`).join('');
  $('#homeNiches').innerHTML = o.niches.map(n => `<button class="niche-card" data-videos="${esc(n.niche)}">
    <div class="niche-title"><span>${esc(n.niche)}</span><span class="score ${scoreClass(n.score)}">${n.score}</span></div>
    ${thumbs(n)}
    <div class="niche-nums"><span><b>${n.success_pct}%</b> despegan</span><span><b>${num(n.median_views)}</b> visitas típicas</span><span><b>${n.channels}</b> canales</span></div>
  </button>`).join('') || empty('Todavía no hay datos. Ve a <a href="#buscar">Buscar</a> para descubrir canales.');
  $('#homeOutliers').innerHTML = o.top_outliers.map(videoCard).join('') || empty('Ningún outlier publicado esta semana.');
  $('#homeRising').innerHTML = o.rising.map(videoCard).join('') || empty('Sin vídeos recientes.');
}

function renderNiches(res) {
  const ranked = res.niches.filter(n => n.ranked), small = res.niches.filter(n => !n.ranked);
  $('#nicheList').innerHTML = ranked.map((n, i) => `<div class="niche-row">
      <span class="rank">${i + 1}</span>
      <div><div class="name">${esc(n.niche)}</div><small>${n.channels} canales · ${n.new_channels} nuevos${n.rpm ? ' · RPM ' + esc(n.rpm) : ''}${n.faceless_pct != null ? ' · ' + n.faceless_pct + '% faceless' : ''}</small>
        ${n.subniches.length ? `<div class="badges">${n.subniches.slice(0, 3).map(s => `<span class="tag">${esc(s)}</span>`).join('')}</div>` : ''}</div>
      <div class="meter" title="Puntuación de oportunidad"><span class="score ${scoreClass(n.score)}">${n.score}</span><div class="bar"><span style="width:${n.score}%"></span></div></div>
      <div class="num"><b>${n.success_pct}%</b><small>canales que despegan</small></div>
      <div class="num"><b>${num(n.median_views)}</b><small>visitas típicas</small></div>
      <div class="num"><b>${n.outlier_videos}</b><small>vídeos outlier</small></div>
      ${thumbs(n)}
      <div class="row-actions"><button class="btn small primary" data-videos="${esc(n.niche)}">Ver vídeos</button><button class="btn small" data-channels="${esc(n.niche)}">Ver canales</button></div>
    </div>`).join('') +
    (small.length ? `<div class="section-head"><h2>Con pocos canales todavía</h2><small>menos de ${res.min_channels}: no se puntúan</small></div>
      <div class="badges">${small.map(n => `<button class="tag niche" data-videos="${esc(n.niche)}">${esc(n.niche)} · ${n.channels}</button>`).join('')}</div>` : '') ||
    empty('Todavía no hay nichos que comparar.');
}

function renderVideos(res) {
  if (view.pageNum === 0) videoRows = [];
  videoRows = videoRows.concat(res.rows);
  const html = res.rows.map(videoCard).join('');
  if (view.pageNum === 0) $('#videoGrid').innerHTML = html || empty('Ningún vídeo cumple estos filtros. Prueba a quitar alguno.');
  else $('#videoGrid').insertAdjacentHTML('beforeend', html);
  $('#count').textContent = `${res.total.toLocaleString('es')} vídeos${view.niche ? ' de ' + view.niche : ''} (en seguimiento y radar)`;
  $('#loadMore').hidden = videoRows.length >= res.total;
}

function renderChannels() {
  const gainKey = { '24h': 'gain_24h', '48h': 'gain_48h', '7d': 'gain_7d' }[$('#filters').elements.gain_window.value];
  $('#gainHead').textContent = '+' + $('#filters').elements.gain_window.selectedOptions[0].text;
  $('#gainHead').dataset.sort = gainKey;
  $('#rows').innerHTML = channelData.rows.map(r => {
    channelsById.set(r.id, r);
    const v = r.videos[0];
    return `<tr>
      <td class="check"><input type="checkbox" data-sel="${esc(r.id)}" ${selected.has(r.id) ? 'checked' : ''}></td>
      <td><div class="channel">${avatar(r)}<div><button class="name" data-open="${esc(r.id)}">${esc(r.title)}</button>${r.status_locked ? ' 📌' : ''}
        <div>${nicheTag(r.niche)} ${r.tags.map(t => `<span class="tag">${esc(t.name)}</span>`).join(' ')}</div></div></div></td>
      <td class="n">${age(r.age_days)}</td>
      <td class="n">${num(r.subscribers)}${r.subs_gain ? `<small class="good">+${num(r.subs_gain)}</small>` : ''}</td>
      <td class="n">${num(r.avg_views)}</td>
      <td class="n">${rpmBadge(r.rpm) || '—'}</td>
      <td>${v ? `<div class="mini">${thumb(v)}<span class="dur">${mmss(v.duration)}</span></a><a class="t" href="${yt(v.id)}" target="_blank" rel="noopener">${esc(v.title)}</a></div>` : '<small>sin vídeos de más de 4 min</small>'}</td>
      <td class="n">${v ? num(v.views) : '—'}</td>
      <td class="n earn">${v ? earnText(v) : '—'}</td>
      <td class="n ${v && v.outlier ? 'good' : ''}">${v ? mult(v.score) : '—'}</td>
      <td class="n ${v && v.vph_recent ? '' : 'mute'}">${v ? num(v.vph) : '—'}</td>
      <td class="n">${r[gainKey] == null ? '—' : '+' + num(r[gainKey])}</td>
      <td><button class="btn small" data-open="${esc(r.id)}">Abrir</button></td></tr>`;
  }).join('') || `<tr><td colspan="13">${empty('Ningún canal cumple estos filtros.')}</td></tr>`;
  $('#count').textContent = `${channelData.total.toLocaleString('es')} canales${view.niche ? ' de ' + view.niche : ''}`;
  const pages = Math.max(1, Math.ceil(channelData.total / channelData.page_size));
  $('#pageInfo').textContent = `Página ${view.pageNum + 1} de ${pages}`;
  $('#prev').disabled = view.pageNum <= 0;
  $('#next').disabled = view.pageNum >= pages - 1;
  $$('th[data-sort]').forEach(th => {
    th.classList.remove('sorted', 'asc', 'desc');
    if (th.dataset.sort === view.channelSort) th.classList.add('sorted', view.dir === 'asc' ? 'asc' : 'desc');
  });
  updateBulk();
}

function updateBulk() {
  $('#bulk').hidden = view.page !== 'canales' || !selected.size;
  $('#selCount').textContent = `${selected.size} seleccionados`;
  $('#selAll').checked = channelData.rows.length > 0 && channelData.rows.every(r => selected.has(r.id));
}

/* ---------- ficha del canal ---------- */
function openDialog(title, html) {
  $('#dlgTitle').textContent = title;
  $('#dlgBody').innerHTML = html;
  if (!$('#dialog').open) $('#dialog').showModal();
}

function channelDialog(id) {
  const c = channelsById.get(id);
  if (!c) return;
  const locked = JSON.parse(c.locked_fields || '[]');
  const sel = (name, opts, value) => `<select name="${name}"><option value="">(automático)</option>${opts.map(o => `<option ${o === value ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`;
  const mine = new Set(c.tags.map(t => t.id));
  openDialog(c.title, `
    <small>${esc(c.handle)} · ${age(c.age_days)} · ${num(c.subscribers)} subs · ${num(c.avg_views)} de media${c.rpm ? ' · RPM est. ' + rpmText(c.rpm) : ''}${c.status_reason ? ' · ' + esc(REASONS[c.status_reason] || c.status_reason) : ''}</small>
    <div class="dlg-actions">
      <a class="linkbtn" href="${channelUrl(c.id)}" target="_blank" rel="noopener">Abrir en YouTube</a>
      <button class="btn small" data-similar="${esc(c.id)}">Buscar similares</button>
      <button class="btn small" data-act="tracking" data-id="${esc(c.id)}">Fijar en seguimiento</button>
      <button class="btn small" data-act="discarded" data-id="${esc(c.id)}">Descartar</button>
      ${c.status_locked ? `<button class="btn small" data-act="auto" data-id="${esc(c.id)}">Volver a automático</button>` : ''}
    </div>
    <h4>Sus mejores vídeos</h4>
    ${[...c.videos].sort((a, b) => b.score - a.score).slice(0, 5).map(v => `<div class="dlg-video">${thumb(v)}</a><div><a href="${yt(v.id)}" target="_blank" rel="noopener">${esc(v.title)}</a>
      <br><small>${num(v.views)} visitas · ${mult(v.score)} · ${mmss(v.duration)} · ${esc(v.published)}</small></div></div>`).join('') || '<small>Sin vídeos que pasen los filtros.</small>'}
    <h4>Mis etiquetas</h4>
    <div class="badges">${state.tags.map(t => `<button class="btn small tag-toggle ${mine.has(t.id) ? 'on' : ''}" data-tagtoggle="${t.id}" data-id="${esc(c.id)}">${esc(t.name)}</button>`).join('') || '<small>Créalas en Ajustes.</small>'}</div>
    <h4>Clasificación</h4>
    <div class="more" id="editForm">
      <label>Nicho<input name="niche" value="${esc(c.niche)}"></label>
      <label>Subnicho<input name="subniche" value="${esc(c.subniche)}"></label>
      <label>Faceless${sel('is_faceless', ['Sí', 'No'], c.is_faceless)}</label>
      <label>Estilo${sel('content_style', state.styles_all, c.content_style)}</label>
      <label>RPM estimado${sel('estimated_rpm_tier', ['Bajo', 'Medio', 'Alto'], c.estimated_rpm_tier)}</label>
    </div>
    <small>Lo que cambies queda bloqueado para la IA; deja un campo vacío para desbloquearlo.${locked.length ? ' Bloqueados: ' + esc(locked.join(', ')) : ''}</small>
    <div class="dlg-actions"><button class="btn primary" data-save="${esc(c.id)}">Guardar cambios</button></div>`);
}

async function similarDialog(id, mode) {
  const c = channelsById.get(id);
  if (!mode) {
    openDialog('Buscar similares a ' + c.title, `<p>¿Cómo generamos las búsquedas?</p><div class="dlg-actions">
      <button class="btn primary" data-simmode="manual" data-id="${esc(id)}">Palabras de sus títulos</button>
      <button class="btn" data-simmode="ai" data-id="${esc(id)}" ${state.ai.enabled ? '' : 'disabled title="Activa el Modo IA"'}>Con IA</button></div>`);
    return;
  }
  openDialog('Buscar similares a ' + c.title, '<p>Preparando búsquedas…</p>');
  try {
    const { keywords } = await api('/api/similar', { id, mode });
    openDialog('Buscar similares a ' + c.title, `<p>Deja solo las que quieras buscar, una por línea.</p>
      <textarea id="simText" rows="12">${esc(keywords.join('\n'))}</textarea><div class="dlg-actions"><button class="btn primary" id="simGo">Buscar</button></div>`);
  } catch (e) { similarDialog(id); }
}

/* ---------- acciones ---------- */
async function launchSearch(text) {
  await api('/api/search', { keywords: text.split('\n').map(s => s.trim()).filter(Boolean) });
  toast('Búsqueda en marcha. Puedes seguir usando el radar.');
  await loadState();
}
async function reload() { await loadState(); view.pageNum = 0; await loadPage(); }
async function setStatus(ids, status) {
  await api('/api/channels/status', { ids, status });
  selected.clear();
  if ($('#dialog').open) $('#dialog').close();
  toast(status === 'auto' ? 'Vuelve a decidirse solo' : status === 'discarded' ? 'Archivado' : 'Fijado');
  await reload();
}
function showNiche(niche, page) {
  view.niche = niche;
  $('#niche').value = niche;
  $('#nichePick').classList.toggle('active', !!niche);
  if (location.hash === '#' + page) { view.pageNum = 0; loadPage(); } else location.hash = page;
}
function syncChips() {
  const v = $('#filters').elements.min_minutes.value;
  $$('#durationChips button').forEach(b => b.classList.toggle('on', b.dataset.min === v));
}

document.addEventListener('click', async e => {
  const b = e.target.closest('button, th, input[type=checkbox]');
  if (!b) return;
  const d = b.dataset;
  if (d.videos !== undefined) showNiche(d.videos, 'videos');
  else if (d.channels !== undefined) showNiche(d.channels, 'canales');
  else if (d.niche !== undefined) showNiche(d.niche, view.page === 'canales' ? 'canales' : 'videos');
  else if (d.tab) { view.tab = d.tab; view.pageNum = 0; selected.clear(); await loadState(); await loadPage(); }
  else if (b.tagName === 'TH' && d.sort) {
    view.dir = view.channelSort === d.sort && view.dir === 'desc' ? 'asc' : 'desc';
    view.channelSort = d.sort; view.pageNum = 0; $('#sort').value = d.sort; await loadPage();
  }
  else if (d.min !== undefined) { $('#filters').elements.min_minutes.value = d.min; syncChips(); view.pageNum = 0; await loadPage(); }
  else if (d.sel) { b.checked ? selected.add(d.sel) : selected.delete(d.sel); updateBulk(); }
  else if (b.id === 'selAll') { channelData.rows.forEach(r => b.checked ? selected.add(r.id) : selected.delete(r.id)); renderChannels(); }
  else if (d.open) channelDialog(d.open);
  else if (d.act) await setStatus([d.id], d.act);
  else if (d.status) await setStatus([...selected], d.status);
  else if (d.similar) similarDialog(d.similar);
  else if (d.simmode) similarDialog(d.id, d.simmode);
  else if (b.id === 'simGo') { const text = $('#simText').value; await launchSearch(text); $('#dialog').close(); }
  else if (d.tagtoggle) {
    const on = b.classList.contains('on'), tag = Number(d.tagtoggle), c = channelsById.get(d.id);
    await api('/api/channels/tags', { ids: [d.id], tag, remove: on });
    b.classList.toggle('on');
    c.tags = on ? c.tags.filter(t => t.id !== tag) : [...c.tags, state.tags.find(t => t.id === tag)];
    view.pageNum = 0; await loadPage();
  }
  else if (d.save) {
    const c = channelsById.get(d.save), fields = {};
    $$('#editForm [name]').forEach(el => { if (el.value !== String(c[el.name] ?? '')) fields[el.name] = el.value; });
    if (Object.keys(fields).length) { await api('/api/channels/edit', { id: d.save, fields }); toast('Guardado'); }
    $('#dialog').close(); await reload();
  }
  else if (d.deltag) { if (confirm('¿Borrar esta etiqueta de todos los canales?')) { await api('/api/tags/delete', { id: d.deltag }); await loadState(); } }
});

$('#dlgClose').onclick = () => $('#dialog').close();
$('#niche').onchange = e => showNiche(e.target.value, view.page);
$('#sort').onchange = e => {
  if (view.page === 'videos') view.videoSort = e.target.value;
  else { view.channelSort = e.target.value; view.dir = e.target.value === 'title' || e.target.value === 'age_days' ? 'asc' : 'desc'; }
  view.pageNum = 0; loadPage();
};
let typing;
$('#filters').addEventListener('input', e => {
  if (e.target.id === 'sort') return;
  clearTimeout(typing);
  typing = setTimeout(() => { syncChips(); view.pageNum = 0; loadPage(); }, 350);
});
$('#filters').addEventListener('submit', e => e.preventDefault());
$('#moreBtn').onclick = () => { $('#more').hidden = !$('#more').hidden; $('#moreBtn').textContent = $('#more').hidden ? 'Más filtros' : 'Menos filtros'; };
$('#clearBtn').onclick = () => {
  const keep = $('#sort').value;
  $('#filters').reset(); $('#sort').value = keep; syncChips(); showNiche('', view.page);
};
$('#loadMore').onclick = () => { view.pageNum++; loadPage(); };
$('#prev').onclick = () => { view.pageNum--; loadPage(); };
$('#next').onclick = () => { view.pageNum++; loadPage(); };
$('#bulkClear').onclick = () => { selected.clear(); renderChannels(); };
async function bulkTag(remove) {
  if (!$('#bulkTag').value) return toast('Elige una etiqueta (se crean en Ajustes)');
  await api('/api/channels/tags', { ids: [...selected], tag: $('#bulkTag').value, remove });
  await reload();
}
$('#bulkTagAdd').onclick = () => bulkTag(false);
$('#bulkTagRemove').onclick = () => bulkTag(true);
$('#refreshBtn').onclick = async () => { await api('/api/refresh', {}); await loadState(); };
$('#jobCancel').onclick = async () => { await api('/api/job/cancel', {}); toast('Deteniendo…'); };
$('#jobMore').onclick = () => $('#jobLog').hidden = !$('#jobLog').hidden;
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
  const r = await api('/api/rules', Object.fromEntries($$('#rulesForm input').map(i => [i.name, i.value])));
  toast('Reglas aplicadas: ' + (Object.entries(r.changed).map(([k, v]) => `${v} → ${k}`).join(', ') || 'sin cambios'));
  await loadState();
};
$('#rulesReset').onclick = async () => { await api('/api/rules', { reset: true }); await loadState(); fillRules(); toast('Reglas por defecto'); };
$('#oldBtn').onclick = async () => { await api('/api/recheck-old', {}); await loadState(); };
$('#tagAdd').onclick = async () => { await api('/api/tags', { name: $('#tagName').value }); $('#tagName').value = ''; await loadState(); };
window.addEventListener('hashchange', route);

(async () => {
  await loadState();
  syncChips();
  route();
  await api('/api/auto-refresh', {});
  await loadState();
  setInterval(() => { if (running) loadState().catch(() => {}); }, 2500);
})();
