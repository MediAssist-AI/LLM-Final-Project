'use strict';

const $ = selector => document.querySelector(selector);
const pages = {profile: '患者档案', advice: 'AI 建议', memory: '会话记忆'};
const groups = {profile: ['basic', 'medical', 'daily'], advice: ['plan', 'diet', 'exercise']};
const kinds = {
  basic: ['基础档案', '选择已确诊疾病，定制日常打卡项'], medical: ['诊疗记录', '录入就诊信息或识别报告'],
  daily: ['日常记录', '记录血糖、睡眠或活动'], plan: ['慢病管理计划', '如随访安排和健康目标'],
  diet: ['饮食建议', '如膳食搭配和进餐时间'], exercise: ['运动建议', '如运动类型、时长和频率']
};
const suggestions = ['请结合病史和最近一次门诊，用我能听懂的话分析我的情况。哪些有记录，哪些还不清楚？先不提建议。', '请结合我的档案给我一套有依据的健康建议。', '这次的糖化血红蛋白，跟上次比怎么样？'];
const modal = $('#modal');
const pending = new Map();
const base = '/api/profiles';
const enc = encodeURIComponent;
const keyFor = (pid, sid) => `${base}/${enc(pid)}/sessions/${enc(sid)}`;
const esc = text => String(text ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const icon = name => `<svg class="icon" aria-hidden="true"><use href="#${name}"/></svg>`;
const avatar = name => `<span class="avatar">${esc(Array.from(name)[0])}</span>`;
const control = (act, label, symbol, id = '') => `<button type="button" class="mini" data-act="${act}" data-id="${esc(id)}" aria-label="${label}" title="${label}">${icon(symbol)}</button>`;
const heading = title => `<header><h2 id="modal-title">${title}</h2>${control('close', '关闭', 'close')}</header>`;
const matches = (...texts) => texts.join(' ').toLowerCase().includes($('#query').value.trim().toLowerCase());
const stamp = value => {
  const date = new Date(value);
  return Number.isNaN(+date) ? '' : date.toLocaleString('zh-CN', {month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false});
};
const today = () => {
  const now = new Date();
  return new Date(+now - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
};

let state, timer, locked = false;
async function request(path, method = 'GET', body) {
  const options = {method, cache: 'no-store'};
  if (method !== 'GET') {
    options.headers = {'Content-Type': 'application/json', 'X-MediAssist': '1'};
    if (body !== undefined) options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) throw new Error(typeof data?.detail === 'string' ? data.detail : `请求失败（${response.status}），请重试。`);
  return data;
}
function notify(text) {
  const toast = $('#toast');
  toast.textContent = text;
  toast.hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => { toast.hidden = true; }, 4300);
}
function showDialog(html) {
  modal.innerHTML = html;
  if (!modal.open) modal.showModal();
}
function failure(error) {
  const target = modal.open ? $('#modal .error') : $('#directory .error');
  if (target && (modal.open || !$('#entry').hidden)) target.textContent = error.message;
  else notify(error.message);
}
// Short writes are serialized. A long chat request is instead scoped to its own session.
async function write(button, action) {
  if (locked) return;
  locked = true;
  button.disabled = true;
  try { await action(); }
  catch (error) { failure(error); }
  finally { locked = false; button.disabled = false; }
}
modal.addEventListener('cancel', event => { if (locked) event.preventDefault(); });
modal.addEventListener('close', () => { if (!modal.open) modal.replaceChildren(); });

async function directory() {
  const switching = $('#entry').hidden;
  if (switching) showDialog(heading('切换患者') + '<div id="picker">正在读取患者列表…</div>');
  const root = $(switching ? '#picker' : '#directory');
  try {
    const {profiles, model} = await request(base);
    if (!root.isConnected) return;
    $('#model').textContent = model;
    $('#model').title = model;
    const list = profiles.map(p => `<button data-act="select" data-id="${esc(p.id)}">${avatar(p.name)}<strong>${esc(p.name)}</strong>${p.id === state?.pid ? '当前' : icon('arrow')}</button>`).join('');
    root.innerHTML = `${switching ? '' : `<h2>${list ? '选择患者' : '新建患者'}</h2>`}
      ${list ? `<div class="choices">${list}</div>` : ''}
      <section class="quick-start">
        <button type="button" class="primary" data-act="intake">${icon('image')}用病历截图建档</button>
        <small>一张门诊病历，整理基础档案和本次就诊</small>
        <button type="button" data-act="intake-sample">使用示例门诊病历 ${icon('arrow')}</button>
      </section>
      <form id="create-profile">
        <label for="alias">或手动新建 · 昵称</label>
        <input id="alias" name="name" maxlength="36" placeholder="例如：小禾" autocomplete="off" required>
        <button class="outline" type="submit">${icon('plus')}新建并进入</button>
      </form><p class="error" role="alert"></p>`;
  } catch (error) {
    root.innerHTML = `<p class="error">${esc(error.message)}</p><button class="primary" data-act="directory">重新加载</button>`;
  }
}
function setPane(name) {
  $('#desk').dataset.pane = name;
  $('#desk').classList.remove('expanded');
}
async function enter(pid) {
  const profile = await request(`${base}/${enc(pid)}`);
  modal.close();
  $('#entry').hidden = true;
  $('#desk').hidden = false;
  $('#toast').hidden = true;
  state = {pid, profile, page: 'profile', revision: 0};
  $('#patient').innerHTML = `${avatar(profile.name)}<span><small>当前患者</small><strong>${esc(profile.name)}</strong></span>${icon('change')}`;
  $('#mobile-name').textContent = profile.name;
  setPane('records');
  selectPage('profile');
  openSession(profile.sessions[0].id);
}
function selectPage(page) {
  state.page = page;
  $('#query').value = '';
  $('#query').placeholder = page === 'memory' ? '搜索会话或摘要' : '搜索标题、内容或日期';
  $('#tabs').innerHTML = Object.entries(pages).map(([key, title]) => `<button data-act="page" data-id="${key}" aria-current="${key === page}">${icon(key)}${title}</button>`).join('');
  $('#add').hidden = page === 'memory';
  $('#add').innerHTML = page === 'profile' ? icon('daily') + '今日打卡' : icon('plus') + '新增记录';
  $('#sheet').scrollTop = 0;
  renderContent();
}
function renderSessions() {
  $('#sessions').innerHTML = state.profile.sessions.map(s => `<button data-act="session" data-id="${esc(s.id)}" aria-current="${s.id === state.chat.sid}" title="${esc(s.title)}">
    ${icon('chat')}<span>${esc(s.title || '新会话')}</span>${pending.has(keyFor(state.pid, s.id)) ? '<i class="spin"></i>' : ''}</button>`).join('');
}
// Never commit a response to a different patient, session, or newer read.
async function refresh(context) {
  if (state !== context) return;
  const revision = ++context.revision;
  try {
    const profile = await request(`${base}/${enc(context.pid)}`);
    if (state !== context || revision !== context.revision) return;
    state.profile = profile;
    const sid = state.chat.sid;
    const next = profile.sessions.find(s => s.id === sid) || profile.sessions[0];
    if (next.id !== state.chat.sid) openSession(next.id);
    else renderSessions();
    renderContent();
  } catch (error) {
    if (state === context && revision === context.revision) {
      $('#content').innerHTML = `<p class="error">资料未同步：${esc(error.message)}</p><button class="outline" data-act="refresh">重试</button>`;
    }
  }
}
function openSession(sid) {
  state.chat = {sid, url: keyFor(state.pid, sid), revision: 0};
  $('#question').value = '';
  clearImage();
  renderSessions();
  readChat(state.chat);
}
async function readChat(chat) {
  const revision = ++chat.revision;
  if (!chat.messages) $('#messages').innerHTML = '<p class="muted">正在读取会话…</p>';
  updateComposer();
  try {
    const data = await request(chat.url);
    if (state.chat !== chat || revision !== chat.revision) return;
    const added = chat.messages && data.messages.length > chat.messages.length;
    chat.messages = data.messages;
    renderChat();
    if (added) $('#messages .assistant:last-child')?.scrollIntoView({block: 'start'});
  } catch (error) {
    if (state.chat !== chat || revision !== chat.revision) return;
    chat.messages = null;
    $('#messages').innerHTML = `<p class="error">${esc(error.message)}</p><button class="outline" data-act="retry">重新加载</button>`;
    updateComposer();
  }
}

function comparisonHTML(pairs) {
  if (!pairs?.length) return '';
  return `<div class="comparisons"><h4>同指标比较</h4>${pairs.map(({old, new: latest, delta, unit}) => {
    const point = row => `<button type="button" data-act="locate" data-id="${esc(row.id)}" title="查看${esc(row.name)}原记录">
      <small>${row.sampled ? '采集' : '记录'} ${esc(row.date)}</small><b>${esc(row.value)} ${esc(unit)}</b></button>`;
    const diff = delta === 0 ? '持平' : `${delta < 0 ? '下降' : '上升'} ${Math.abs(delta)} ${unit === '%' ? '个百分点' : esc(unit)}`;
    return `<div><strong>${esc(latest.name)}</strong><span>${diff}</span></div><div>${point(old)}${icon('arrow')}${point(latest)}</div>`;
  }).join('')}</div>`;
}
function renderContent() {
  const {page, profile} = state;
  const empty = '<p class="muted no-result">没有匹配的内容，试试其他关键词。</p>';
  if (page === 'memory') {
    const memories = profile.sessions.filter(s => matches(s.title, s.memory)).map(s => `<article class="memory">
      <header>${icon('memory')}<h3>${esc(s.title || '新会话')}</h3><time>${stamp(s.updated)}</time></header>
      <p class="text">${esc(s.memory || '尚未生成压缩摘要。')}</p>
      <footer><button data-act="session" data-id="${esc(s.id)}">打开会话${icon('arrow')}</button>${control('delete-session', '删除会话及记忆', 'delete', s.id)}</footer>
    </article>`).join('');
    $('#content').innerHTML = `<p class="muted">按会话查看压缩摘要。删除会话会同时清除对应记忆。</p>${memories || empty}`;
    return;
  }
  $('#content').innerHTML = groups[page].map(kind => {
    const [label, hint] = kinds[kind];
    const records = profile.records.filter(r => r.kind === kind && matches(r.title, r.body, r.date, label)).sort((a,b) => b.date.localeCompare(a.date));
    if (!records.length && $('#query').value.trim()) return '';
    const rows = records.map(r => `<article class="row" data-record="${esc(r.id)}">
      <header><h4>${esc(r.title)}</h4><time>${esc(r.date)}</time>${control('edit', '编辑记录', 'edit', r.id)}${control('delete-record', '删除记录', 'delete', r.id)}</header>
      ${r.payload ? recordDetails(r, profile.catalog, profile.groups?.[kind]) : `<div class="text">${page === 'advice' ? adviceText(r) : esc(r.body)}</div>`}
      ${page === 'advice' ? `<button class="outline check-action" data-act="quick-check" data-id="${esc(r.id)}">${icon('daily')}去打卡</button>` : ''}</article>`);
    const fold = page === 'profile' && rows.length > 1 && !$('#query').value.trim();
    const list = fold ? `${rows[0]}<details class="older"><summary>其余 ${rows.length - 1} 条${label}</summary>${rows.slice(1).join('')}</details>` : rows.join('');
    return `<section class="group" data-kind="${kind}"><header><i>${icon(kind)}</i><h3>${label}</h3>${control('new-record', '新增' + label, 'plus', kind)}</header>
      ${kind === 'medical' && !$('#query').value.trim() ? comparisonHTML(profile.comparisons) : ''}
      ${list || `<button class="placeholder" data-act="new-record" data-id="${kind}">暂无记录，${hint}${icon('arrow')}</button>`}</section>`;
  }).join('') || empty;
}
function refreshRecords(id) {
  const {chat} = state;
  // A manual save can invalidate either a proposed edit or a competing singleton creation.
  const affected = chat.messages?.some(m => m.proposals?.some(p => p.status === 'pending' && (!p.before || p.before.id === id)));
  return Promise.all([refresh(state), affected && readChat(chat)]);
}
function recordForm(record, kind) {
  if (state.page === 'profile' && (!record || record.payload)) return openRecordForm(record, record?.kind || kind || 'daily');
  // Existing free-text notes and advice stay in the original editor.
  const options = groups[state.page].map(key => `<option value="${key}" ${key === (record?.kind || kind) ? 'selected' : ''}>${kinds[key][0]}</option>`).join('');
  showDialog(`${heading(record ? '编辑记录' : '新增记录')}<form id="record-form">
    <div class="pair"><label>类别<select name="kind">${options}</select></label><label>日期<input type="date" name="date" value="${esc(record?.date || today())}" required></label></div>
    <label>标题<input name="title" maxlength="100" value="${esc(record?.title)}" required autofocus></label>
    <label>内容<textarea name="body" maxlength="4000" rows="6" required>${esc(record?.body)}</textarea></label>
    ${actions('保存记录')}</form>`);
  $('#record-form').onsubmit = event => {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.target));
    body.title = body.title.trim();
    body.body = body.body.trim();
    if (!body.title || !body.body) return failure(new Error('标题和内容不能为空。'));
    const path = `${base}/${enc(state.pid)}/records`;
    if (record) body.updated = record.updated;
    write(event.submitter, async () => {
      await request(record ? `${path}/${enc(record.id)}` : path, record ? 'PUT' : 'POST', body);
      modal.close();
      $('#query').value = '';
      await refreshRecords(record?.id);
      notify('记录已保存');
    });
  };
}
function actions(label, danger = false) {
  return `<p class="error" role="alert"></p><footer><button type="button" data-act="close">取消</button><button type="submit" class="primary ${danger ? 'danger' : ''}">${label}</button></footer>`;
}
function confirmRemoval(item, session) {
  const url = session ? keyFor(state.pid, item.id) : `${base}/${enc(state.pid)}/records/${enc(item.id)}?updated=${enc(item.updated)}`;
  if (session && pending.has(url)) return notify('该会话仍在生成回复，请稍后再删除。');
  showDialog(`${heading(session ? '删除会话及记忆？' : '删除记录？')}<form id="remove-form">
    <p>确定删除「${esc(item.title || '新会话')}」${session ? '及其全部消息和压缩摘要' : ''}？此操作无法撤销。</p>${actions('确认删除', true)}</form>`);
  $('#remove-form').onsubmit = event => {
    event.preventDefault();
    write(event.submitter, async () => {
      await request(url, 'DELETE');
      modal.close();
      await refreshRecords(session ? null : item.id);
      notify('已删除');
    });
  };
}

function proposalActions(p) {
  return p.status === 'pending' ? `<footer><button class="outline" data-act="reject" data-id="${esc(p.id)}">拒绝</button><button class="primary" data-act="approve" data-id="${esc(p.id)}">同意写入</button></footer>` : '';
}
function proposalCard(p, sources) {
  const status = {pending: '待确认', approved: '已同意', rejected: '已拒绝', stale: '已失效，请重新生成'};
  if (!p.before && groups.advice.includes(p.after.kind)) {
    const {kind, title, body, date} = p.after;
    return `<section class="proposal advice-card" data-proposal="${esc(p.id)}">
      <header>${icon(kind)}<strong>${kinds[kind][0]}</strong><time>${esc(date)}</time><small>${status[p.status] || ''}</small></header>
      <h4>${esc(title)}</h4><div class="text">${assistantText({text: body, sources})}</div>${proposalActions(p)}</section>`;
  }
  const fields = [['kind', '类别'], ['date', '日期'], ['title', '标题']];
  if (!p.after.payload) fields.push(['body', '内容']);
  const format = (key, value) => key === 'body' && groups.advice.includes(p.after.kind)
    ? assistantText({text: value, sources}) : esc(key === 'kind' ? kinds[value]?.[0] || value : value);
  const diff = fields.map(([key, label]) => {
    const changed = p.before && p.before[key] !== p.after[key];
    return `<dt>${label}</dt><dd>${changed ? `<del>${format(key, p.before[key])}</del>` : ''}<span class="${changed || !p.before ? 'added' : ''}">${format(key, p.after[key])}</span></dd>`;
  }).join('');
  return `<section class="proposal" data-proposal="${esc(p.id)}"><header><strong>建议${p.action === 'create' ? '新增' : '修改'}记录</strong><small>${status[p.status] || ''}</small></header>
    <dl>${diff}</dl>${proposalFields(p, state.profile.catalog)}${proposalActions(p)}</section>`;
}
function sourceCard(source, index) {
  const title = esc(source.title || '医学文献');
  let link = title;
  try {
    const url = new URL(source.url);
    if (['https:', 'http:'].includes(url.protocol)) link = `<a href="${esc(url.href)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">${title} ↗</a>`;
  } catch { /* Local references may not have a URL. */ }
  return `<section tabindex="-1"><strong>[${index + 1}] ${link}</strong>${source.page != null ? ` · 第 ${esc(source.page)} 页` : ''}<p class="muted">${esc(source.organization)} · ${esc(source.id)}</p><p class="text">原文：${esc(source.text)}</p></section>`;
}
function adviceText(record) {
  return assistantText({text: record.body, sources: record.sources}, record.id);
}
function assistantText(m, recordId) {
  const text = esc(m.text).replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  return text.replace(/\[?(doc\d+-p\d+-c\d+)\]?/gi, (raw, id) => {
    const index = m.sources?.findIndex(source => source.id === id.toLowerCase()) ?? -1;
    if (index < 0) return raw;
    const action = recordId ? `data-act="passage" data-record="${esc(recordId)}"` : 'data-act="cite"';
    return `<button type="button" ${action} class="cite" data-id="${index}" title="${esc(m.sources[index].title)}" aria-label="查看原文 ${index + 1}">${index + 1}</button>`;
  });
}
function messageHTML(m) {
  const assistant = m.role === 'assistant';
  return `<article class="message ${assistant ? 'assistant' : 'user'}">
    <header>${assistant ? icon('mark') + '知衡' : '我'}<time>${stamp(m.created)}</time></header>
    <div class="bubble">${m.has_image ? `<small>${icon('image')}报告图片</small>` : ''}<div class="text">${assistant ? assistantText(m) : esc(m.text)}</div></div>
    ${m.tools?.length ? `<details><summary>${icon('tool')}工具调用 · ${m.tools.length}</summary>${m.tools.map(t => `<section><strong>${esc(t.name)}</strong><p class="text">${esc(typeof t.detail === 'string' ? t.detail : JSON.stringify(t.detail, null, 2))}</p></section>`).join('')}</details>` : ''}
    ${(m.proposals || []).map(p => proposalCard(p, m.sources)).join('')}
    ${m.sources?.length ? `<details class="evidence"><summary>${icon('book')}医学原文出处 · ${m.sources.length}</summary><button class="back-to-cite" type="button" data-act="back-to-cite" hidden>↑ 返回引用处</button>${m.sources.map(sourceCard).join('')}</details>` : ''}
  </article>`;
}
function renderChat() {
  const {messages, url} = state.chat;
  const sending = pending.get(url);
  const log = $('#messages');
  const welcome = `<section class="welcome"><svg viewBox="0 0 380 270" aria-hidden="true"><use href="#botany"/></svg>
    <h3>今天想了解什么？</h3><p>可以从一个问题开始，也可以让我协助整理档案。写入前会请你确认。</p>
    ${suggestions.map((s, i) => `<button data-act="prompt" data-id="${i}">${s}${icon('arrow')}</button>`).join('')}</section>`;
  log.innerHTML = messages.length || sending ? messages.map(messageHTML).join('') : welcome;
  if (sending) log.insertAdjacentHTML('beforeend', messageHTML({text: sending.text, has_image: !!sending.image}) + '<div role="status" class="thinking"><i class="spin"></i>正在生成回复…</div>');
  log.scrollTop = messages.length || sending ? log.scrollHeight : 0;
  updateComposer();
}
async function decide(button, id, approve) {
  const chat = state.chat;
  const position = button.closest('.proposal').getBoundingClientRect().top;
  await write(button, async () => {
    try {
      await request(`${chat.url}/proposals/${enc(id)}`, 'POST', {approve});
      notify(approve ? '已同意写入' : '已拒绝');
    } finally {
      await Promise.all([refresh(state), readChat(chat)]);
      const card = $(`[data-proposal="${CSS.escape(id)}"]`);
      if (card) $('#messages').scrollTop += card.getBoundingClientRect().top - position;
    }
  });
}
function updateComposer() {
  const chat = state.chat;
  const busy = pending.has(chat.url) || !chat.messages;
  $('#question').disabled = busy;
  $('#send').disabled = busy || !!chat.reader || (!chat.image && !$('#question').value.trim());
  $('[data-act="file"]').disabled = busy || !!chat.reader;
  $('#send').innerHTML = pending.has(chat.url) ? '<i class="spin"></i>' : icon('up');
}
function clearImage() {
  const chat = state.chat;
  chat.reader?.abort();
  chat.reader = null;
  chat.image = null;
  $('#file').value = '';
  $('#attachment').hidden = true;
  $('#attachment').replaceChildren();
  updateComposer();
}
$('#file').addEventListener('change', event => {
  const file = event.target.files[0];
  if (!file) return;
  clearImage();
  if (!['image/jpeg', 'image/png'].includes(file.type) || !file.size || file.size > 4 * 1024 * 1024) return notify('请选择不超过 4 MB 的 PNG 或 JPEG 报告。');
  const chat = state.chat;
  const reader = chat.reader = new FileReader();
  updateComposer();
  reader.onload = () => {
    if (state.chat !== chat || chat.reader !== reader) return;
    chat.reader = null;
    chat.image = reader.result;
    $('#attachment').innerHTML = `<img alt="报告预览"><span>${esc(file.name)}</span>${control('clear-image', '移除图片', 'close')}`;
    $('#attachment img').src = chat.image;
    $('#attachment').hidden = false;
    updateComposer();
  };
  reader.onerror = () => {
    if (state.chat === chat && chat.reader === reader) { clearImage(); notify('未能读取图片，请重新选择。'); }
  };
  reader.readAsDataURL(file);
});
$('#chat-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (locked || $('#send').disabled) return;
  const {pid, page, chat} = state;
  const text = $('#question').value.trim();
  const payload = {text, page, filter: $('#query').value};
  if (chat.image) payload.image = chat.image;
  pending.set(chat.url, payload);
  $('#question').value = '';
  clearImage();
  renderChat();
  renderSessions();
  try {
    await request(`${chat.url}/chat`, 'POST', payload);
  } catch (error) {
    if (state.chat.url === chat.url) {
      $('#question').value = text;
      notify(error.message + (payload.image ? ' 如需重试，请重新选择图片。' : ''));
    }
  } finally {
    pending.delete(chat.url);
    if (state.pid === pid) {
      renderSessions();
      refresh(state);
      if (state.chat.url === chat.url) readChat(state.chat);
    }
  }
});
$('#question').addEventListener('input', updateComposer);
$('#question').addEventListener('keydown', event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    $('#chat-form').requestSubmit();
  }
});
$('#query').addEventListener('input', renderContent);
document.addEventListener('submit', event => {
  if (event.target.id !== 'create-profile') return;
  event.preventDefault();
  const name = event.target.elements.name.value.trim();
  if (!name) return failure(new Error('请填写昵称。'));
  write(event.submitter, async () => {
    const patient = await request(base, 'POST', {name});
    await enter(patient.id);
  });
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !modal.open) $('#desk').classList.remove('expanded');
});
document.addEventListener('click', event => {
  const button = event.target.closest('button[data-act]');
  if (!button || locked) return;
  const {act, id} = button.dataset;
  const record = () => state.profile.records.find(r => r.id === id);
  switch (act) {
    case 'switch': case 'directory': directory(); break;
    case 'intake': case 'intake-sample': openIntake(act === 'intake-sample'); break;
    case 'select': write(button, () => enter(id)); break;
    case 'menu': $('#desk').classList.add('expanded'); break;
    case 'hide-menu': $('#desk').classList.remove('expanded'); break;
    case 'close': modal.close(); break;
    case 'records': case 'chat': setPane(act); break;
    case 'page': selectPage(id); break;
    case 'new-record': recordForm(null, id); break;
    case 'edit': recordForm(record()); break;
    case 'delete-record': confirmRemoval(record(), false); break;
    case 'delete-session': confirmRemoval(state.profile.sessions.find(s => s.id === id), true); break;
    case 'session':
      if (id !== state.chat.sid) openSession(id);
      setPane('chat');
      break;
    case 'new-session':
      write(button, async () => {
        const data = await request(`${base}/${enc(state.pid)}/sessions`, 'POST', {});
        openSession(data.id);
        setPane('chat');
        await refresh(state);
      });
      break;
    case 'refresh': refresh(state); break;
    case 'retry': readChat(state.chat); break;
    case 'quick-check': openQuickCheck(record()); break;
    case 'locate': {
      const row = $(`article[data-record="${CSS.escape(id)}"]`);
      if (!row) break;
      const older = row.closest('.older');
      if (older) older.open = true;
      row.querySelector('.lab-results').open = true;
      row.tabIndex = -1;
      row.focus();
      row.scrollIntoView({block: 'center'});
      break;
    }
    case 'passage': {
      const source = state.profile.records.find(r => r.id === button.dataset.record)?.sources?.[Number(id)];
      if (!source) return notify('该建议已更新，请重新打开。');
      const dialog = $('#passage');
      dialog.innerHTML = `<header><h2 id="passage-heading">医学原文出处</h2>${control('close-passage', '关闭原文', 'close')}</header>${sourceCard(source, Number(id))}`;
      dialog.showModal();
      dialog.scrollTop = 0;
      break;
    }
    case 'close-passage': $('#passage').close(); break;
    case 'back-to-cite': {
      const message = button.closest('.assistant');
      const origin = message.querySelector('.cite[data-origin]');
      button.closest('.evidence').open = false;
      if (origin) {
        origin.focus();
        origin.scrollIntoView({block: 'center'});
      }
      break;
    }
    case 'cite': {
      const evidence = button.closest('.assistant').querySelector('.evidence');
      button.closest('.assistant').querySelector('.cite[data-origin]')?.removeAttribute('data-origin');
      button.dataset.origin = 'yes';
      evidence.querySelector('.back-to-cite').hidden = false;
      evidence.open = true;
      const passage = evidence.querySelectorAll('section')[Number(id)];
      passage.focus();
      passage.scrollIntoView({block: 'start'});
      break;
    }
    case 'approve': case 'reject': decide(button, id, act === 'approve'); break;
    case 'prompt':
      $('#question').value = suggestions[id];
      updateComposer();
      $('#question').focus();
      break;
    case 'file': $('#file').click(); break;
    case 'clear-image': clearImage(); break;
  }
});

directory();
