'use strict';

// Formatting is shared by record cards, consent diffs, filled summaries and image review.
function fieldValue(spec, value) {
  const values = Array.isArray(value) ? value : [value];
  const text = values.map(v => spec?.options?.[v] ?? v).join('、') || '未选择';
  return text + (spec?.unit ? ` ${spec.unit}` : '');
}
function labRef(row) {
  const interval = row.ref_low != null || row.ref_high != null ? `${row.ref_low ?? ''}～${row.ref_high ?? ''}` : '';
  return [interval, row.ref_text].filter(Boolean).join(' · ');
}
function labValue(row) {
  return [`${row.value ?? '—'} ${row.unit || ''}`, row.flag, labRef(row) && `参考 ${labRef(row)}`, row.at, row.code && `编码 ${row.code}`].filter(Boolean).join(' · ');
}
function recordDetails({kind, payload}, catalog, sections = {}) {
  const fields = {...payload.fields};
  const labs = payload.observations || [];
  if (kind === 'basic' && fields.height && fields.weight) fields.bmi = (fields.weight / (fields.height / 100) ** 2).toFixed(1);
  const priority = {basic: ['conditions', 'gender', 'birth_date', 'height', 'weight', 'bmi'], medical: ['institution', 'department', 'diagnosis'], daily: ['fbg', 'pbg', 'sbp', 'dbp', 'heart_rate', 'weight', 'steps', 'sleep']};
  const keys = [...new Set([...priority[kind], ...Object.keys(fields)])].filter(key => key in fields);
  const item = key => `<div data-key="${esc(key)}"><dt>${esc(catalog[key]?.label || key)}</dt><dd>${esc(fieldValue(catalog[key], fields[key]))}</dd></div>`;
  const preview = keys.splice(0, kind === 'medical' ? 3 : 6);
  const groups = new Map();
  for (const key of keys) {
    const label = sections[key] || '历史项目';
    groups.set(label, (groups.get(label) || '') + item(key));
  }
  const more = [...groups].map(([name, items]) => `<h5>${esc(name)}</h5><dl class="values">${items}</dl>`).join('');
  const results = labs.map(row => `<tr><th scope="row">${esc(row.name)}<small>${esc(row.at)}</small></th><td>${esc(row.value)} ${esc(row.unit)} <b class="flag-${esc(row.flag)}">${esc(row.flag)}</b></td><td>${esc(labRef(row) || '—')}</td></tr>`).join('');
  return `<dl class="values">${preview.map(item).join('')}</dl>
    ${more ? `<details class="record-more"><summary>另 ${keys.length} 项</summary>${more}</details>` : ''}
    ${results ? `<details class="lab-results" ${labs.length <= 4 ? 'open' : ''}><summary>检查结果 · ${labs.length} 项</summary><table><thead><tr><th>项目 / 采集日期</th><th>结果</th><th>参考区间</th></tr></thead><tbody>${results}</tbody></table></details>` : ''}`;
}
function proposalFields({before, after}, catalog) {
  if (!after.payload) return '';
  const original = before?.payload?.fields || {}, next = after.payload.fields;
  let html = '';
  function change(label, oldValue, newValue) {
    if (oldValue === newValue) return;
    html += `<dt>${esc(label)}</dt><dd>${oldValue != null ? `<del>${esc(oldValue)}</del>` : ''}${newValue != null ? `<span class="added">${oldValue != null ? '→ ' : ''}${esc(newValue)}</span>` : '移除'}</dd>`;
  }
  for (const key of new Set([...Object.keys(original), ...Object.keys(next)])) {
    const format = values => key in values ? fieldValue(catalog[key], values[key]) : null;
    change(catalog[key]?.label || key, format(original), format(next));
  }
  const labs = payload => (payload?.observations || []).map(row => `${row.name}：${labValue(row)}`).join('\n') || null;
  change('检查结果', labs(before?.payload), labs(after.payload));
  return html ? `<dl class="field-diff">${html}</dl>` : '';
}

function fieldHTML(spec, value) {
  const {type, input, options, min, max, step, limit} = spec;
  const key = esc(spec.key), label = esc(spec.label);
  const name = `name="${key}" id="field-${key}"`;
  const tap = type === 'multi' || input === 'tap';
  let html, wide = false, hint = '';
  if (tap) {
    const selected = Array.isArray(value) ? value : [value];
    const choices = Object.entries(options);
    wide = type === 'multi' || choices.map(([, text]) => text).join('').length > 9;
    if (type === 'multi') hint = '<small>可多选</small>';
    html = `<div class="tap-row" role="group" aria-label="${label}">${choices.map(([code, text]) =>
      `<button type="button" value="${esc(code)}" aria-pressed="${selected.includes(code)}">${esc(text)}</button>`).join('')}</div>`;
  } else if (type === 'number') {
    const stepper = input === 'stepper';
    const adjust = (n, text, symbol) => stepper ? `<button type="button" data-step="${n}" aria-label="${text}${label}">${icon(symbol)}</button>` : '';
    const range = `${min}–${max}`;
    html = `<div class="numeric">${adjust(-1, '减少', 'minus')}<input ${name} type="number" inputmode="${step < 1 ? 'decimal' : 'numeric'}" value="${esc(value)}" min="${min}" max="${max}" step="${step}" placeholder="${range}" title="可填范围 ${range}，非正常值范围"><small>${esc(spec.unit)}</small>${adjust(1, '增加', 'plus')}</div>
      ${spec.critical ? '<small class="caution" hidden>请核对数值和单位</small>' : ''}`;
  } else if (type === 'enum') {
    html = `<select ${name}><option value="">请选择</option>${Object.entries(options).map(([code, text]) => `<option value="${esc(code)}" ${code === value ? 'selected' : ''}>${esc(text)}</option>`).join('')}</select>`;
  } else if (type === 'text') {
    wide = limit > 100 || spec.key === 'note';
    hint = `<small><span class="counter">${value?.length || 0}</span> / ${limit}</small>`;
    html = `<textarea ${name} rows="${wide ? 2 : 1}" maxlength="${limit}">${esc(value)}</textarea>`;
  } else {
    html = `<input ${name} type="${type}" value="${esc(value)}">`;
  }
  return `<div class="field${wide ? ' wide' : ''}" data-field="${key}"><div class="field-label">${tap ? `<span>${label}</span>` : `<label for="field-${key}">${label}</label>`}${hint}</div>${html}</div>`;
}
function fieldInput(el, spec) {
  const input = el.querySelector('input,textarea,select');
  if (!input) {
    const selected = [...el.querySelectorAll('[aria-pressed="true"]')].map(button => button.value);
    return spec.type === 'multi' && selected.length ? selected : selected[0];
  }
  if (!input.value.trim()) return undefined;
  return spec.type === 'number' ? input.valueAsNumber : input.value.trim();
}
function handleFieldClick(event, catalog) {
  const button = event.target.closest('button');
  if (!button) return false;
  if (button.hasAttribute('data-remove')) button.closest('.observation').remove();
  else if (button.hasAttribute('data-step')) {
    const number = button.parentElement.querySelector('input');
    number.stepUp(Number(button.dataset.step));
  } else if (button.hasAttribute('aria-pressed')) {
    const multi = catalog[button.closest('.field').dataset.field].type === 'multi';
    const pressed = button.getAttribute('aria-pressed') === 'true';
    for (const sibling of button.parentElement.children) {
      if (!multi || sibling.value === '无' || button.value === '无') sibling.setAttribute('aria-pressed', 'false');
    }
    button.setAttribute('aria-pressed', String(!pressed));
  } else return false;
  return true;
}
function observationHTML(row) {
  const entry = (key, title, type = 'text', limit, required = false) => `<label>${title}<input data-obs="${key}" type="${type}" value="${esc(row[key])}" ${type === 'number' ? 'step="any" inputmode="decimal"' : ''} ${limit ? `maxlength="${limit}"` : ''} ${required ? 'required' : ''}></label>`;
  return `<div class="observation">
    ${entry('name', '项目', 'text', 60, true)}${entry('value', '数值', 'number', null, true)}${entry('unit', '单位', 'text', 32, true)}
    <button type="button" class="mini" data-remove aria-label="移除检查项目">${icon('delete')}</button>
    <details ${row.flag || labRef(row) || row.at || row.code ? 'open' : ''}><summary>参考区间、标志与采集日期</summary><div class="fields-grid">
      ${entry('ref_low', '参考下限', 'number')}${entry('ref_high', '参考上限', 'number')}${entry('ref_text', '区间原文', 'text', 100)}
      <label>报告标志<select data-obs="flag"><option value="">未标注</option>${['H', 'L', 'N'].map(flag => `<option ${row.flag === flag ? 'selected' : ''}>${flag}</option>`).join('')}</select></label>
      ${entry('at', '采集日期', 'date')}${entry('code', '检查编码', 'text', 48)}
    </div></details>
  </div>`;
}
function readObservations(root) {
  return [...root.querySelectorAll('.observation')].map(row => {
    const values = {};
    for (const item of row.querySelectorAll('[data-obs]')) {
      if (item.value.trim()) values[item.dataset.obs] = item.type === 'number' ? item.valueAsNumber : item.value.trim();
    }
    return values;
  });
}

// One editor instance owns one patient's form. No late read or extraction can target a new dialog.
function openRecordForm(edit, firstKind) {
  const context = state, url = `${base}/${enc(context.pid)}`;
  const catalog = context.profile.catalog;
  let kind = firstKind, date = edit?.date || today(), schema, record, dirty = false, dateTouched = false;
  const options = groups.profile.map(key => `<option value="${key}" ${key === kind ? 'selected' : ''}>${kinds[key][0]}</option>`).join('');
  showDialog(`<form id="record-form" class="structured" autocomplete="off">
    <header><h2 id="modal-title"></h2><button type="button" id="open-prefs">${icon('tune')}自定义</button>${control('close', '关闭', 'close')}</header>
    <div class="entry-scroll"><div id="entry-main">
      <div class="entry-meta"><select aria-label="记录类别" name="kind" ${edit ? 'disabled' : ''}>${options}</select><input type="date" aria-label="记录日期" name="date" value="${date}" required></div>
      <div id="image-import"></div><div id="fields"></div>
    </div><div id="extra-panel" hidden></div></div>
    <div class="entry-actions"><p class="error" role="alert"></p><footer></footer></div>
  </form>`);
  const form = $('#record-form'), get = selector => form.querySelector(selector);
  const main = get('#entry-main'), panel = get('#extra-panel'), fields = get('#fields');
  const dateInput = get('[name="date"]'), kindInput = get('[name="kind"]');
  const active = () => modal.open && form.isConnected && context === state;
  const schemaFor = (k, day) => request(`${url}/forms?kind=${enc(k)}&date=${enc(day)}`);
  function error(message = '') { get('.error').textContent = message; }
  function mode(title = '', submit = '', id = '') {
    main.hidden = !!title;
    panel.hidden = !title;
    panel.replaceChildren();
    error();
    get('#modal-title').innerHTML = icon(kind) + esc(title || (kind === 'daily' ? '日常打卡' : kinds[kind][0]));
    get('#open-prefs').hidden = !!title || kind !== 'daily' || !schema;
    get('.entry-actions footer').innerHTML = title
      ? `<button type="button" id="return-entry">返回表单</button>${id ? `<button type="button" id="${id}" class="primary">${submit}</button>` : ''}`
      : `<small id="entry-note"></small><button type="button" data-act="close">取消</button><button class="primary" id="save-record" type="submit">保存记录</button>`;
    if (title) get('#return-entry').onclick = () => { mode(); updateFields(); };
    get('.entry-scroll').scrollTop = 0;
  }
  async function load(k, day, review) {
    if (dirty && !confirm('切换后将放弃尚未保存的内容，继续吗？')) {
      dateInput.value = date;
      kindInput.value = kind;
      return;
    }
    mode('读取表单');
    get('#return-entry').hidden = true;
    panel.innerHTML = '<p class="thinking"><i class="spin"></i>读取中…</p>';
    try {
      const result = await schemaFor(k, day);
      if (!active()) return;
      if (edit && k !== 'medical' && result.record?.id !== edit.id) throw new Error('此记录已变化，请关闭表单后刷新资料。');
      schema = result;
      record = k === 'medical' ? edit : result.record;
      kind = kindInput.value = k;
      date = dateInput.value = k === 'basic' ? record?.date || day : day;
      dateInput.disabled = !!edit && kind === 'daily';
      dirty = false;
      mode();
      renderImport();
      renderFields(record?.payload?.fields || schema.filled, record?.payload?.observations || []);
      if (review) review();
    } catch (e) {
      if (!active()) return;
      dateInput.value = date;
      kindInput.value = kind;
      panel.innerHTML = '<button class="outline" type="button">重新读取</button>';
      panel.querySelector('button').onclick = () => load(k, day, review);
      get('#return-entry').hidden = !schema;
      error(e.message);
    }
  }
  kindInput.onchange = () => load(kindInput.value, dateInput.value || today());
  dateInput.onchange = () => {
    if (!dateInput.value) return;
    if (kind === 'daily') load(kind, dateInput.value);
    else { date = dateInput.value; dirty = dateTouched = true; }
  };
  function readFields(includeInactive = false) {
    const values = {...record?.payload?.fields};
    for (const el of fields.querySelectorAll('[data-field]')) {
      const key = el.dataset.field, value = fieldInput(el, catalog[key]);
      if (key === 'conditions' && !value && key in values) values[key] = [];
      else if (value === undefined || (!includeInactive && el.hidden)) delete values[key];
      else values[key] = value;
    }
    return values;
  }
  function renderFields(values, observations = [], imported = []) {
    const saved = record?.payload?.fields || {};
    const known = new Map(schema.catalog.map(spec => [spec.key, spec]));
    const filled = new Set([...Object.keys(saved), ...imported]);
    const shown = new Set(schema.sections.flatMap(section => section.fields.map(spec => spec.key)));
    for (const key of Object.keys(values)) if (!shown.has(key)) filled.add(key);
    const summary = [...filled].map(key => `<span data-summary="${esc(key)}"></span>`).join('');
    const filledHTML = [...filled].map(key => known.has(key) ? fieldHTML(known.get(key), values[key])
      : `<div class="wide muted">历史项目 · ${esc(catalog[key]?.label || key)}：${esc(fieldValue(catalog[key], values[key]))}（保留）</div>`).join('');
    const sections = schema.sections.map(section => {
      const remaining = section.fields.filter(spec => !filled.has(spec.key));
      if (!remaining.length) return '';
      const grid = list => `<div class="fields-grid">${list.map(spec => fieldHTML(spec, values[spec.key])).join('')}</div>`;
      const more = remaining.filter(spec => spec.more);
      return `<fieldset class="entry-section" data-origin="${esc(section.origin)}"><legend>${esc(section.title)}</legend>
        ${grid(remaining.filter(spec => !spec.more))}
        ${more.length ? `<details class="more"><summary>更多 · ${more.length} 项</summary>${grid(more)}</details>` : ''}</fieldset>`;
    }).join('');
    fields.innerHTML = `${summary ? `<details class="filled" ${imported.length || (edit && kind !== 'daily') ? 'open' : ''}><summary><span>已填 ${filled.size} 项 · 修改</span><span class="filled-tags">${summary}</span></summary><div class="fields-grid">${filledHTML}</div></details>` : ''}
      ${kind === 'basic' ? '<p id="condition-note" class="muted">选择已确诊疾病，日常和诊疗表单会显示相应项目。</p>' : ''}
      ${kind === 'medical' ? `<fieldset class="entry-section"><legend>检查结果</legend><div id="observations">${observations.map(observationHTML).join('')}</div><button type="button" class="outline" id="add-observation">${icon('plus')}添加检查项目</button></fieldset>` : ''}
      ${sections || (kind === 'daily' ? '<p class="muted">当前没有待填项目，可在「自定义」中调整。</p>' : '')}`;
    if (kind === 'medical') get('#add-observation').onclick = () => {
      get('#observations').insertAdjacentHTML('beforeend', observationHTML({}));
      get('#observations').lastElementChild.querySelector('input').focus();
      dirty = true;
    };
    updateFields();
  }
  function updateFields() {
    const values = readFields(true), selected = values.conditions || [];
    const removed = [];
    for (const el of fields.querySelectorAll('[data-field]')) {
      const {key, condition, critical} = catalog[el.dataset.field];
      const value = values[key];
      el.hidden = !!condition && !selected.includes(condition);
      if (el.hidden && value != null) removed.push(catalog[key].label);
      if (critical) el.querySelector('.caution').hidden = !(value < critical.low || value >= critical.high);
    }
    for (const section of fields.querySelectorAll('[data-origin]')) section.hidden = !section.querySelector('.field:not([hidden])');
    if (kind === 'basic') {
      get('#condition-note').classList.toggle('caution', !!removed.length);
      get('#condition-note').textContent = removed.length ? `保存后将同时移除：${removed.join('、')}。重新选中对应病种可保留。` : '选择已确诊疾病，日常和诊疗表单会显示相应项目。';
    }
    const tags = fields.querySelectorAll('[data-summary]');
    if (tags.length) {
      let present = 0;
      for (const tag of tags) {
        const key = tag.dataset.summary, label = catalog[key]?.label || key;
        tag.hidden = !(key in values) || removed.includes(label);
        if (!tag.hidden) {
          tag.textContent = `${label}：${fieldValue(catalog[key], values[key])}`;
          present++;
        }
      }
      get('.filled summary > span').textContent = `已填 ${present} 项 · 修改`;
    }
    const count = Object.keys(values).length - removed.length + fields.querySelectorAll('.observation').length;
    get('#entry-note').textContent = count ? `已填 ${count} 项` : '按需填写即可';
  }
  fields.oninput = event => {
    dirty = true;
    const counter = event.target.closest('.field')?.querySelector('.counter');
    if (counter) counter.textContent = event.target.value.length;
    updateFields();
  };
  fields.onclick = event => {
    if (!handleFieldClick(event, catalog)) return;
    dirty = true;
    updateFields();
  };
  form.addEventListener('invalid', event => {
    const details = event.target.closest('details');
    if (details) details.open = true;
  }, true);
  form.onsubmit = event => {
    event.preventDefault();
    if (main.hidden || locked || !schema) return;
    const data = {kind, date, fields: readFields()};
    if (kind === 'medical') data.observations = readObservations(fields);
    if (record) data.updated = record.updated;
    write(get('#save-record'), async () => {
      const path = `${url}/records`;
      await request(record ? `${path}/${enc(record.id)}` : path, record ? 'PUT' : 'POST', data);
      modal.close();
      $('#query').value = '';
      await refreshRecords(record?.id);
      notify(kind === 'basic' ? '档案已保存，打卡项目已更新' : '记录已保存');
    });
  };

  get('#open-prefs').onclick = () => {
    mode('自定义日常打卡', '保存设置', 'save-prefs');
    const prefs = {more: Object.values(catalog).filter(spec => spec.more).map(spec => spec.key), ...schema.prefs};
    panel.innerHTML = `<p class="muted">仅调整当前患者。隐藏项目不会删除已保存的数据。</p>
      <div id="pref-list">${schema.catalog.map(spec => `<div class="pref-row" data-key="${esc(spec.key)}">
        <span>${esc(spec.label)}</span><select aria-label="${esc(spec.label)}显示位置"><option value="main">常用</option><option value="more" ${spec.more ? 'selected' : ''}>更多</option><option value="hidden" ${prefs.hidden?.includes(spec.key) ? 'selected' : ''}>隐藏</option></select>
        <button type="button" class="mini" data-move="up" aria-label="上移${esc(spec.label)}">${icon('up')}</button><button type="button" class="mini" data-move="down" aria-label="下移${esc(spec.label)}">${icon('up')}</button></div>`).join('')}</div>`;
    get('#pref-list').onclick = event => {
      const move = event.target.closest('button');
      if (!move) return;
      const row = move.parentElement;
      if (move.dataset.move === 'up') row.previousElementSibling?.before(row);
      else row.nextElementSibling?.after(row);
      move.focus();
    };
    get('#save-prefs').onclick = event => write(event.currentTarget, async () => {
      const prefsToSave = {order: [], hidden: [], more: []};
      for (const row of panel.querySelectorAll('.pref-row')) {
        const group = row.querySelector('select').value;
        prefsToSave.order.push(row.dataset.key);
        if (group !== 'main') prefsToSave[group].push(row.dataset.key);
      }
      // Keep preferences for modules that are temporarily inactive.
      const activeKeys = new Set(prefsToSave.order);
      for (const key of Object.keys(prefsToSave)) prefsToSave[key].push(...(prefs[key] || []).filter(item => !activeKeys.has(item)));
      const values = readFields();
      await request(`${url}/prefs`, 'PUT', prefsToSave);
      schema = await schemaFor(kind, date);
      mode();
      renderFields(values);
    });
  };

  function renderImport() {
    const examples = schema.examples || [];
    get('#image-import').innerHTML = `<div class="image-tools"><input id="report-image" type="file" accept="image/jpeg,image/png" hidden>
      <button id="upload-image" type="button">${icon('image')}导入${kind === 'medical' ? '报告' : ''}截图</button>
      ${examples.length ? `<select id="sample-choice" aria-label="示例" ${examples.length === 1 ? 'hidden' : ''}>${examples.map((item, index) => `<option value="${index}">${esc(item.label)}</option>`).join('')}</select><button type="button" id="sample-image">试用示例</button>` : ''}</div>
      <p class="muted">可直接粘贴截图。</p>`;
    get('#upload-image').onclick = () => get('#report-image').click();
    get('#report-image').onchange = event => {
      const file = event.target.files[0];
      if (file) preview(file);
      event.target.value = '';
    };
    if (examples.length) get('#sample-image').onclick = async () => {
      const item = examples[get('#sample-choice').value];
      mode('读取示例');
      try {
        const response = await fetch(item.url, {mode: 'same-origin'});
        if (!response.ok) throw new Error('无法读取示例图片。');
        const file = await response.blob();
        if (active() && main.hidden) preview(file, true);
      } catch (e) { if (active()) error(e.message); }
    };
  }
  // showModal may leave focus on the dialog itself when the asynchronously loaded
  // controls replace the loading view. Clipboard images must still reach the editor.
  function paste(event) {
    if (!active() || main.hidden || locked) return;
    const file = [...event.clipboardData.files].find(f => f.type.startsWith('image/'));
    if (!file) return;
    event.preventDefault();
    preview(file);
  }
  document.addEventListener('paste', paste);
  modal.addEventListener('close', () => document.removeEventListener('paste', paste), {once: true});
  function preview(file, sample = false) {
    if (!['image/jpeg', 'image/png'].includes(file.type) || !file.size || file.size > 4 * 1024 ** 2) return error('请选择不超过 4 MB 的 PNG 或 JPEG 图片。');
    mode('确认图片', '开始识别', 'start-extract');
    panel.innerHTML = '<img id="image-preview" alt="图片预览">';
    const reader = new FileReader(), img = get('#image-preview'), start = get('#start-extract');
    start.disabled = true;
    reader.onerror = () => { if (img.isConnected) error('图片读取失败，请重试。'); };
    reader.onload = () => {
      if (!active() || !img.isConnected) return;
      img.src = reader.result;
      start.disabled = false;
      if (sample) start.click();
    };
    reader.readAsDataURL(file);
    start.onclick = async () => {
      start.disabled = true;
      start.innerHTML = '<i class="spin"></i>识别中…';
      error();
      try {
        const result = await request(`${url}/records/extract`, 'POST', {kind, date, image: img.src});
        if (active() && img.isConnected) reviewExtract(result, img.src);
      } catch (e) {
        if (!active() || !img.isConnected) return;
        start.disabled = false;
        start.textContent = '重试识别';
        error(e.message);
      }
    };
  }
  function reviewExtract(result, image) {
    mode('核对识别结果', '填入表单', 'apply-extract');
    const original = readFields(true), labs = readObservations(fields);
    const entries = [];
    const incoming = {...result.fields};
    if (kind === 'medical' && (Object.keys(incoming).length || result.observations?.length)) incoming.source = '报告识别';
    for (const [key, value] of Object.entries(incoming)) {
      const spec = schema.catalog.find(item => item.key === key);
      if (!spec) continue;
      entries.push({key, value, name: spec.label, text: fieldValue(spec, value), old: original[key] != null ? fieldValue(spec, original[key]) : null});
    }
    for (const row of result.observations || []) {
      const index = labs.findIndex(old => old.name === row.name || (row.code && old.code === row.code));
      entries.push({index, value: row, name: row.name, text: labValue(row), old: index >= 0 ? labValue(labs[index]) : null});
    }
    const mismatch = result.date && result.date !== date;
    if (mismatch && kind !== 'daily') entries.unshift({key: 'date', value: result.date, name: '记录日期', text: result.date, old: record || dateTouched ? date : null});
    panel.innerHTML = `<div id="extract-review"><p>勾选要填入的项目。与已有内容冲突的项目默认保留原值。</p>
      <details><summary>对照原图</summary><img alt="识别原图"></details>
      ${(result.warnings || []).map(text => `<p class="caution">${esc(text)}</p>`).join('')}
      ${mismatch && kind === 'daily' ? `<div class="caution">图片日期 ${esc(result.date)} 与当前日期不同。${edit ? '' : '<button type="button" id="use-date">切换到图片日期</button>'}<label><input type="checkbox" id="keep-date">仍填入 ${esc(date)}</label></div>` : ''}
      ${entries.map(({name, old, text}, index) => {
        const conflict = old != null && old !== text;
        return `<label class="review-line ${conflict ? 'conflict' : ''}"><input type="checkbox" data-index="${index}" ${old == null ? 'checked' : ''} ${old === text ? 'disabled' : ''}><span>${esc(name)}</span><span>${conflict ? `<del>${esc(old)}</del> → ` : ''}${esc(text)}${old === text ? '（相同）' : ''}</span></label>`;
      }).join('') || '<p class="muted">未识别到适用内容，请换图或手动填写。</p>'}</div>`;
    panel.querySelector('img').src = image;
    if (get('#use-date')) get('#use-date').onclick = () => load(kind, result.date, () => reviewExtract(result, image));
    const apply = get('#apply-extract');
    apply.disabled = !entries.length;
    apply.onclick = () => {
      if (get('#keep-date') && !get('#keep-date').checked) return error('请先确认记录日期。');
      const selected = [...panel.querySelectorAll('[data-index]:checked')].map(input => entries[input.dataset.index]);
      if (!selected.length) return error('请至少选择一项。');
      const values = {...original}, updatedLabs = [...labs], imported = [];
      let nextDate = date;
      for (const item of selected) {
        if (item.key === 'date') nextDate = item.value;
        else if (item.key) { values[item.key] = item.value; imported.push(item.key); }
        else if (item.index >= 0) updatedLabs[item.index] = item.value;
        else updatedLabs.push(item.value);
      }
      for (const key of imported) {
        const condition = catalog[key].condition;
        if (condition && !values.conditions?.includes(condition)) return error(`请同时勾选「已确诊疾病」中的${catalog.conditions.options[condition]}，或取消「${catalog[key].label}」。`);
      }
      if (nextDate !== date) dateTouched = true;
      dateInput.value = date = nextDate;
      dirty = true;
      mode();
      renderFields(values, updatedLabs, imported);
      get('#entry-note').textContent = '已预填，尚未保存';
    };
  }
  load(kind, date);
}
