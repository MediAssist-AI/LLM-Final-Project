'use strict';

// Advice is read-only. Only today's daily form supplies values and a write version.
async function openQuickCheck(record) {
  if (locked || !state || !groups.advice.includes(record?.kind)) return;
  const {kind} = record, context = state, day = today(), url = `${base}/${enc(context.pid)}`;
  const keys = {
    plan: ['fbg', 'sleep', 'pbg', 'weight', 'sbp', 'dbp', 'med_taken'],
    diet: ['staple', 'carbs', 'salt', 'water', 'high_fat_food'],
    exercise: ['steps', 'exercise']
  }[kind];
  const foot = /脚|足部|双足/.test(record.title + record.body);
  const phrases = {
    plan: [foot ? '已查足部' : '已测量血压', '已预约复诊', '已记录血糖'],
    diet: ['按时吃饭', '吃了蔬菜', '未喝含糖饮料'],
    exercise: foot ? ['已查足部', '未跑步', '已预约评估'] : ['已散步', '已做拉伸', '已记录步数']
  }[kind];
  const advice = adviceText(record);
  showDialog(`<form id="quick-check" class="structured" data-kind="${kind}" autocomplete="off">
    <header><h2 id="modal-title">${icon('daily')}今日打卡</h2><time>${day}</time>${control('close', '关闭', 'close')}</header>
    <div class="entry-scroll">
      <details class="qc-advice" open><summary>${icon(kind)}${esc(record.title)}</summary><div class="text" tabindex="0">${advice}</div></details>
      ${kind === 'exercise' && foot ? '<p class="caution">如果脚麻还未评估，先就医评估，暂不跑步或增加运动量。</p>' : ''}
      <div class="qc-inputs"><p class="thinking" role="status"><i class="spin"></i>正在读取今日记录…</p></div>
    </div>
    <div class="entry-actions"><p class="error" role="alert"></p><footer>
      <small role="status"></small><button type="button" class="qc-reload" hidden>重新读取</button>
      <button type="button" data-act="close">取消</button><button class="primary" type="submit" disabled>保存打卡</button>
    </footer></div>
  </form>`);
  const form = $('#quick-check'), get = selector => form.querySelector(selector);
  const active = () => context === state && modal.open && form.isConnected;
  const inputs = get('.qc-inputs'), save = get('[type="submit"]'), reload = get('.qc-reload');
  const status = get('footer small'), error = get('.error');
  reload.onclick = () => {
    if (!locked && (!inputs.querySelector('fieldset') || confirm('重新读取将放弃本次未保存的填写，继续吗？'))) openQuickCheck(record);
  };
  let schema;
  try {
    schema = await request(`${url}/forms?kind=daily&date=${enc(day)}`);
  } catch (e) {
    if (!active()) return;
    inputs.replaceChildren();
    error.textContent = e.message;
    reload.hidden = false;
    return;
  }
  if (!active()) return;
  const current = schema.record;
  // The daily endpoint replaces the whole payload and accepts observations only for medical.
  if (current && (!current.id || !current.updated || !current.payload?.fields || current.payload.observations?.length)) {
    inputs.replaceChildren();
    error.textContent = '今日记录缺少版本或含有非日常数据，无法安全补填。请先核对原记录。';
    return;
  }
  const saved = current?.payload.fields || {};
  // sections excludes hidden / inactive items; the write below still preserves them.
  const catalog = Object.fromEntries(schema.sections.flatMap(s => s.fields).map(s => [s.key, s]));
  const fields = keys.filter(key => catalog[key]).map(key => fieldHTML(catalog[key], saved[key]));
  const note = catalog.note, previous = saved.note || '';
  if (!fields.length && !note) {
    inputs.innerHTML = '<p class="muted">暂无可填项目。可在「患者档案 → 今日打卡 → 自定义」中显示备注或相关项目。</p>';
    return;
  }
  const recorded = new Set(previous.split(/[；;\n]/).map(item => item.trim()));
  inputs.innerHTML = `<fieldset class="entry-section" data-origin="common">
    <legend>今天的实际情况</legend>
    <p class="muted">${kind === 'plan' ? '按实际情况填写' : '填写今天的累计值'}，${current ? '留空保留原记录' : '只填知道的项目'}。</p>
    ${kind === 'exercise' && catalog.exercise ? '<div class="tap-row"><button type="button" class="qc-rest" aria-pressed="false">今日未运动</button><small>运动时长记为 0，不改步数</small></div>' : ''}
    <div class="fields-grid">${fields.join('')}</div>
    ${note ? `<div class="qc-note">
      <div class="field-label"><label for="qc-extra">追加备注</label><small></small></div>
      ${previous ? `<p class="text">已记：${esc(previous)}</p>` : ''}
      <div class="tap-row" role="group" aria-label="点选实际情况，追加到备注">${phrases.map(text =>
        `<button type="button" data-phrase aria-pressed="false" ${recorded.has(text) ? 'disabled' : ''}>${text}</button>`).join('')}</div>
      <textarea id="qc-extra" rows="2" placeholder="其他实际情况（选填）"></textarea>
    </div>` : ''}
  </fieldset>`;
  const controls = [...inputs.querySelectorAll('[data-field]')];
  const rest = get('.qc-rest'), duration = get('[name="exercise"]');
  let beforeRest = '';
  for (const el of controls) {
    const key = el.dataset.field;
    if (key in saved) el.querySelector('.field-label').insertAdjacentHTML('beforeend',
      `<small>已记 ${esc(fieldValue(catalog[key], saved[key]))}</small>`);
  }

  function collect() {
    const changes = {};
    for (const el of controls) {
      const key = el.dataset.field, spec = catalog[key], value = fieldInput(el, spec);
      if (value !== undefined && value !== saved[key]) changes[key] = value;
      if (spec.critical) el.querySelector('.caution').hidden = !(value < spec.critical.low || value >= spec.critical.high);
    }
    if (rest) rest.setAttribute('aria-pressed', String(duration.valueAsNumber === 0));
    let tooLong = false;
    if (note) {
      const additions = [...inputs.querySelectorAll('[data-phrase][aria-pressed="true"]')].map(b => b.textContent);
      const extra = get('#qc-extra').value.trim();
      if (extra && extra !== previous && !recorded.has(extra) && !additions.includes(extra)) additions.push(extra);
      const text = [previous, ...additions].filter(Boolean).join('；');
      if (text !== previous) changes.note = text;
      const count = Array.from(text).length;
      get('.qc-note small').textContent = `${count} / ${note.limit}`;
      tooLong = count > note.limit;
    }
    const count = Object.keys(changes).length;
    status.textContent = count ? `待保存 ${count} 项` : '尚无新增或修改';
    error.textContent = tooLong ? '备注超出字数限制，请缩短本次补充或取消点选。已有备注不会被替换。' : '';
    save.disabled = !count || tooLong;
    return changes;
  }
  inputs.oninput = collect;
  inputs.onclick = event => {
    const button = event.target.closest('button');
    if (!button || locked) return;
    if (button === rest) {
      if (duration.valueAsNumber === 0) duration.value = beforeRest;
      else { beforeRest = duration.value; duration.value = '0'; }
    } else if (button.hasAttribute('data-phrase')) {
      button.setAttribute('aria-pressed', String(button.getAttribute('aria-pressed') !== 'true'));
    } else if (!handleFieldClick(event, catalog)) return;
    collect();
  };
  form.onsubmit = event => {
    event.preventDefault();
    if (!active() || locked) return;
    const changes = collect();
    if (save.disabled) return;
    if (day !== today()) {
      error.textContent = '日期已改变，请重新读取今天的记录。';
      reload.hidden = false;
      return;
    }
    const data = {kind: 'daily', date: day, fields: {...saved, ...changes}};
    if (current) data.updated = current.updated;
    write(save, async () => {
      get('fieldset').disabled = true;
      try {
        const path = `${url}/records`;
        await request(current ? `${path}/${enc(current.id)}` : path, current ? 'PUT' : 'POST', data);
      } catch (e) {
        if (!active()) return;
        get('fieldset').disabled = false;
        reload.hidden = false;
        error.textContent = e.message;
        return;
      }
      if (!active()) return;
      modal.close();
      await refreshRecords(current?.id);
      if (context === state) notify('打卡已保存，可在「患者档案 → 日常记录」查看');
    });
  };
  collect();
}
