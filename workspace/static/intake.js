'use strict';

// No profile exists until the reviewed fields are submitted together.
function openIntake(sample = false, initialFile = null) {
  const alias = $($('#entry').hidden ? '#picker #alias' : '#directory #alias')?.value.trim() || `患者 · ${crypto.randomUUID().slice(0, 4)}`;
  showDialog(`<div id="intake" class="structured">${heading(icon('image') + '用病历截图建档')}
    <div class="entry-scroll">
      <p>截取一次就诊的完整病历，尽量包含就诊日期、既往史、诊断和检查结果。</p>
      <div class="image-tools"><input type="file" id="intake-file" accept="image/jpeg,image/png" hidden>
        <button class="outline" id="intake-upload">${icon('image')}选择截图</button>
        <button id="intake-sample">使用示例门诊病历</button></div>
      <p class="muted">也可按 Ctrl + V 粘贴截图 · PNG / JPEG，最大 4 MB</p>
      <img id="image-preview" alt="待识别的病历" hidden>
    </div>
    <div class="entry-actions"><p class="error" role="alert"></p><footer>
      <button data-act="close">取消</button><button class="primary" id="intake-start" disabled>开始识别</button>
    </footer></div></div>`);
  const panel = $('#intake'), img = $('#image-preview'), start = $('#intake-start');
  const active = () => modal.open && panel.isConnected;
  let busy = false, revision = 0;
  async function preview(file) {
    if (busy) return;
    const turn = ++revision;
    img.hidden = start.disabled = true;
    panel.querySelector('.error').textContent = '';
    try {
      if (!file) {
        const response = await fetch('/examples/outpatient.png');
        if (!response.ok) throw new Error('示例读取失败，请改用本地截图。');
        file = await response.blob();
      }
      if (!['image/jpeg', 'image/png'].includes(file.type) || !file.size || file.size > 4 * 1024 ** 2) {
        throw new Error('请选择不超过 4 MB 的 PNG 或 JPEG 图片。');
      }
      const reader = new FileReader();
      reader.onload = () => {
        if (!active() || turn !== revision) return;
        img.src = reader.result;
        img.hidden = start.disabled = false;
      };
      reader.onerror = () => { if (active() && turn === revision) failure(new Error('图片读取失败')); };
      reader.readAsDataURL(file);
    } catch (error) { if (active() && turn === revision) failure(error); }
  }
  $('#intake-upload').onclick = () => $('#intake-file').click();
  $('#intake-file').onchange = event => {
    const file = event.target.files[0];
    if (file) preview(file);
    event.target.value = '';
  };
  $('#intake-sample').onclick = () => preview();
  panel.onpaste = event => pasteIntake(event, preview);
  start.onclick = async () => {
    busy = true;
    for (const button of panel.querySelectorAll('.image-tools button, #intake-start')) button.disabled = true;
    panel.querySelector('.error').textContent = '';
    start.innerHTML = '<i class="spin"></i>识别中…';
    try {
      const result = await request('/api/intake/extract', 'POST', {image: img.src});
      if (active()) reviewIntake(result, img.src, alias);
    } catch (error) {
      if (!active()) return;
      busy = false;
      for (const button of panel.querySelectorAll('.image-tools button, #intake-start')) button.disabled = false;
      start.textContent = '重试识别';
      failure(error);
    }
  };
  if (sample || initialFile) preview(initialFile);
  $('#intake-upload').focus();
}

function pasteIntake(event, preview) {
  const file = [...event.clipboardData.files].find(f => f.type.startsWith('image/'));
  if (!file || locked) return;
  event.preventDefault();
  preview(file);
}
document.addEventListener('paste', event => {
  if (!modal.open && !$('#entry').hidden && $('#directory #create-profile')) {
    pasteIntake(event, file => openIntake(false, file));
  }
});

function reviewIntake({catalogs, fields, observations, warnings, date}, image, alias) {
  const catalog = Object.fromEntries([...catalogs.basic, ...catalogs.medical].map(s => [s.key, s]));
  const conditions = catalog.conditions;
  function lines(kind) {
    return catalogs[kind].filter(s => s.key !== 'conditions' && fields[s.key] != null).map(s => {
      const value = fields[s.key];
      return `<div class="intake-line" data-key="${esc(s.key)}">
        <label><input type="checkbox" checked>${esc(s.label)}</label>
        <button type="button" class="correct" title="点击修改">${esc(fieldValue(s, value))}${icon('edit')}</button>
        <div class="correction" hidden>${fieldHTML(s, value)}</div></div>`;
    }).join('');
  }
  const counts = Object.fromEntries(Object.entries(catalogs).map(([kind, specs]) =>
    [kind, specs.filter(s => fields[s.key] != null).length]));
  showDialog(`<div id="intake-review" class="structured">${heading(icon('profile') + '核对建档资料')}
    <nav class="intake-jump" aria-label="跳到识别结果">
      <button data-jump="basic">基础档案 · ${counts.basic} 项</button>
      <button data-jump="medical">本次就诊 · ${counts.medical} 项${observations.length ? ` + ${observations.length} 条检验` : ''} ${icon('arrow')}</button>
    </nav>
    <div class="intake-pages"><div class="original"><img alt="就诊病历原图" title="点击放大或缩小"></div>
      <div class="entry-scroll"><div class="entry-meta">
        <label>昵称<input id="intake-name" maxlength="36" value="${esc(alias)}" required></label>
        <label>就诊日期<input id="intake-date" type="date" value="${esc(date)}" required></label></div>
        <p class="muted">取消勾选即可跳过，点击数值可修改。未识别的项目可以稍后补填。</p>
        ${warnings.map(w => `<p class="caution">${esc(w)}</p>`).join('')}
        <fieldset class="entry-section" id="intake-basic"><legend>01　基础档案</legend>
          ${fieldHTML(conditions, fields.conditions || [])}
          <p class="muted">仅保留本人已确诊的病种，用于生成今日打卡。取消病种也会跳过对应病史。</p>
          ${lines('basic')}</fieldset>
        <fieldset class="entry-section" id="intake-medical"><legend>02　本次诊疗记录</legend>
          ${lines('medical')}${observations.map(row => `<details class="intake-lab"><summary>${esc(row.name)}　${esc(labValue(row))}</summary>${observationHTML(row)}</details>`).join('')}
          <p class="muted">就诊信息和检查结果将以「报告识别」归档。没有保留项目的分区不保存。</p></fieldset>
      </div></div>
    <div class="entry-actions"><p class="error" role="alert"></p><footer>
      <button id="intake-replace">换一张</button><button data-act="close">取消</button>
      <button id="intake-save" class="primary">确认建档并进入</button></footer></div></div>`);
  const panel = $('#intake-review'), original = panel.querySelector('.original img');
  original.src = image;
  for (const button of panel.querySelectorAll('[data-jump]')) {
    button.onclick = () => $(`#intake-${button.dataset.jump}`).scrollIntoView({block: 'start'});
  }
  original.onclick = () => original.classList.toggle('zoom');
  const selected = () => fieldInput(panel.querySelector('[data-field="conditions"]'), conditions) || [];
  function refresh() {
    const active = selected();
    for (const line of panel.querySelectorAll('.intake-line')) {
      const spec = catalog[line.dataset.key];
      line.hidden = !!spec.condition && !active.includes(spec.condition);
      const value = fieldInput(line.querySelector('.field'), spec);
      line.querySelector('.correct').firstChild.textContent = value == null ? '未填写' : fieldValue(spec, value);
    }
    for (const lab of panel.querySelectorAll('.intake-lab')) {
      const [row] = readObservations(lab);
      if (!row) lab.remove();
      else lab.querySelector('summary').textContent = `${row.name || '检查项目'}　${labValue(row)}`;
    }
  }
  refresh();
  panel.oninput = event => {
    const counter = event.target.closest('.field')?.querySelector('.counter');
    if (counter) counter.textContent = event.target.value.length;
    refresh();
  };
  panel.onclick = event => {
    if (handleFieldClick(event, catalog)) refresh();
    const button = event.target.closest('.correct');
    if (!button) return;
    const editor = button.nextElementSibling;
    editor.hidden = !editor.hidden;
    if (!editor.hidden) editor.querySelector('input,textarea,select,button').focus();
  };
  $('#intake-replace').onclick = () => { if (!locked) openIntake(); };
  $('#intake-save').onclick = event => write(event.currentTarget, async () => {
    const data = {confirm: true, name: $('#intake-name').value.trim(), date: $('#intake-date').value,
      basic: {}, medical: {}, observations: readObservations(panel)};
    if (selected().length) data.basic.conditions = selected();
    for (const kind of ['basic', 'medical']) {
      for (const line of panel.querySelectorAll(`#intake-${kind} .intake-line:not([hidden])`)) {
        if (!line.querySelector('input[type=checkbox]').checked) continue;
        const key = line.dataset.key;
        const value = fieldInput(line.querySelector('.field'), catalog[key]);
        if (value != null) data[kind][key] = value;
      }
    }
    const patient = await request('/api/intake', 'POST', data);
    modal.close();
    await enter(patient.id);
    notify('已建档，可在「今日打卡」查看对应项目');
  });
}
