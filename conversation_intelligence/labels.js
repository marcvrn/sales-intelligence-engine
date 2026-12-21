const $ = selector => document.querySelector(selector);
let state = null, page = 0, view = 'calls', queryVersion = 0, editLabels = [], uploading = false;
const resultNames = {present: 'Present', absent: 'Explicitly absent', not_discussed: 'Not discussed', uncertain: 'Uncertain'};

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}
function button(text, action, className) {
  const element = node('button', text, className);
  element.onclick = () => Promise.resolve().then(action).catch(showError);
  return element;
}
function showError(error) { $('#notice').textContent = error.message; }
async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const value = await response.json();
  if (!response.ok) throw Error(value.error || 'Request failed.');
  return value;
}
function labelById(id) { return state?.labels.find(label => label.id === id); }
function badge(answer) {
  const label = labelById(answer.label_id);
  if (!label) return null;
  const style = answer.value === 'uncertain' ? 'uncertain' : label.group === 'Objections' ? 'objections' : label.group === 'Buying signals' ? 'buying' : label.group === 'Requests' ? 'requests' : '';
  const element = node('span', label.name + (answer.value === 'uncertain' ? ' ?' : ''), 'badge ' + style);
  element.title = `${label.group} · ${resultNames[answer.value]} · Jev confidence ${Math.round(answer.confidence * 100)}%`;
  return element;
}
function formatDate(value) {
  if (!value) return '';
  const date = new Date(/^\d+(\.\d+)?$/.test(value) ? Number(value) * 1000 : value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString();
}

async function refresh() {
  const previous = state;
  state = await api('/api/status');
  const stats = $('#stats');
  stats.replaceChildren();
  for (const [key, title] of [['total', 'Calls'], ['completed', 'Classified'], ['pending', 'Pending'], ['failed', 'Failed']]) {
    const card = node('div', undefined, 'stat');
    card.append(node('strong', state.stats[key].toLocaleString()), node('span', title));
    stats.append(card);
  }
  $('#classify').textContent = state.stats.pending ? `Classify ${state.stats.pending.toLocaleString()} calls` : 'All calls classified';
  $('#classify').disabled = state.job.running || !state.stats.pending || uploading;
  $('#retry').hidden = !state.stats.failed;
  $('#retry').disabled = state.job.running;
  $('#stop').hidden = !state.job.running;
  $('#progress').textContent = state.job.running ? `${state.job.completed + state.job.failed} / ${state.job.total} · ${state.job.message}` : state.job.message;
  $('#key-state').textContent = state.has_key ? 'A key is saved. Enter another key only to replace it.' : 'No key saved. Get one from the TypeSafe console.';
  if (!state.has_key) $('#notice').textContent = 'Add your Jev API key in Settings & labels, then click Classify.';
  if (!previous || JSON.stringify(previous.labels) !== JSON.stringify(state.labels)) {
    const selected = $('#label-filter').value;
    $('#label-filter').replaceChildren(node('option', 'All labels'));
    $('#label-filter').firstChild.value = '';
    for (const label of state.labels) {
      const option = node('option', label.group + ' · ' + label.name);
      option.value = label.id;
      $('#label-filter').append(option);
    }
    $('#label-filter').value = state.labels.some(label => label.id === selected) ? selected : '';
    const group = $('#insight-group').value;
    $('#insight-group').replaceChildren();
    for (const name of new Set(state.labels.map(label => label.group))) $('#insight-group').append(node('option', name));
    if ([...$('#insight-group').options].some(option => option.value === group)) $('#insight-group').value = group;
  }
  if (!previous || JSON.stringify(previous.stats) !== JSON.stringify(state.stats) || JSON.stringify(previous.labels) !== JSON.stringify(state.labels)) await render();
}

async function render() {
  if (view === 'insights') return renderInsights();
  const version = ++queryVersion;
  const query = new URLSearchParams({q: $('#search').value, label: $('#label-filter').value, value: $('#value-filter').value, status: $('#status-filter').value, page});
  const data = await api('/api/calls?' + query);
  if (version !== queryVersion || view !== 'calls') return;
  $('#value-filter').disabled = !$('#label-filter').value;
  const body = $('#calls-body');
  body.replaceChildren();
  for (const call of data.items) {
    const row = node('tr');
    const title = node('td');
    title.append(button(call.title, () => openCall(call.id), 'call-link'), node('span', [call.rep === 'Unassigned' ? '' : call.rep, formatDate(call.date)].filter(Boolean).join(' · '), 'call-meta'));
    const labels = node('td');
    for (const answer of call.labels) { const chip = badge(answer); if (chip) labels.append(chip); }
    if (!call.labels.length) labels.append(node('span', call.status === 'completed' ? 'No matching labels' : '—', 'muted'));
    const status = node('td');
    status.append(node('span', call.status === 'completed' ? 'Classified' : call.status, 'state ' + call.status));
    if (call.error) { status.title = call.error; title.append(node('span', call.error, 'call-meta')); }
    row.append(title, labels, status);
    body.append(row);
  }
  if (!data.items.length) { const row = node('tr'), cell = node('td', 'No calls match. Add transcripts or change your filters.', 'empty'); cell.colSpan = 3; row.append(cell); body.append(row); }
  $('#call-count').textContent = `${data.total.toLocaleString()} matching calls${data.total ? ` · Page ${page + 1} of ${Math.ceil(data.total / 40)}` : ''}`;
  $('#previous').disabled = page === 0;
  $('#next').disabled = (page + 1) * 40 >= data.total;
}

async function openCall(id) {
  const call = await api('/api/call?id=' + encodeURIComponent(id));
  $('#detail-title').textContent = call.title;
  $('#detail-meta').textContent = [call.rep, formatDate(call.date)].filter(Boolean).join(' · ');
  $('#detail-transcript').textContent = call.transcript;
  $('#detail-labels').replaceChildren();
  for (const answer of call.labels) {
    const label = labelById(answer.label_id);
    if (!label) continue;
    const item = node('div', undefined, 'detail-label');
    item.append(node('strong', label.name), node('small', `${resultNames[answer.value]} · Jev confidence ${Math.round(answer.confidence * 100)}%`));
    item.title = label.definition;
    $('#detail-labels').append(item);
  }
  if (!call.labels.length) $('#detail-labels').append(node('p', 'Not classified with the current labels yet.', 'muted'));
  $('#call-dialog').showModal();
}

async function renderInsights() {
  const data = await api('/api/insights');
  if (view !== 'insights') return;
  const group = $('#insight-group').value;
  $('#insight-denominator').textContent = `${data.stats.completed.toLocaleString()} classified calls out of ${data.stats.total.toLocaleString()}. Click a label to see its calls.`;
  $('#insight-bars').replaceChildren();
  if (!data.stats.completed) { $('#insight-bars').append(node('p', 'Classify your calls to see the patterns here.', 'empty')); return; }
  const labels = data.labels.filter(label => label.group === group).sort((a, b) => b.present - a.present);
  for (const label of labels) {
    const percentage = Math.round(label.present / data.stats.completed * 100);
    const row = button('', async () => {
      $('#label-filter').value = label.id;
      $('#value-filter').value = 'present';
      $('#status-filter').value = '';
      $('#search').value = '';
      await switchView('calls');
    }, 'insight-row');
    const heading = node('div', undefined, 'bar-heading');
    heading.append(node('strong', label.name), node('span', `${label.present.toLocaleString()} calls · ${percentage}%`));
    const track = node('div', undefined, 'bar-track'), fill = node('div', undefined, 'bar-fill');
    fill.style.width = percentage + '%'; track.append(fill);
    row.append(heading, track, node('p', `${label.uncertain} uncertain · ${label.not_discussed} not discussed · ${label.absent} explicitly absent`, 'muted small'));
    $('#insight-bars').append(row);
  }
}

async function switchView(next) {
  view = next; page = 0; queryVersion++;
  $('#calls-view').hidden = next !== 'calls'; $('#insights-view').hidden = next !== 'insights';
  $('#calls-tab').classList.toggle('selected', next === 'calls'); $('#insights-tab').classList.toggle('selected', next === 'insights');
  await render();
}

function openSettings() {
  editLabels = structuredClone(state.labels);
  $('#api-key').value = '';
  $('#settings-message').textContent = '';
  renderEditor(); $('#settings').showModal();
}
function renderEditor() {
  $('#label-editor').replaceChildren();
  editLabels.forEach((label, index) => {
    const card = node('div', undefined, 'label-edit'), fields = node('div', undefined, 'label-fields');
    for (const field of ['group', 'name']) {
      const input = node('input'); input.value = label[field]; input.placeholder = field === 'group' ? 'Category' : 'Label name'; input.setAttribute('aria-label', input.placeholder);
      input.maxLength = field === 'group' ? 60 : 80;
      input.oninput = () => { label[field] = input.value; }; fields.append(input);
    }
    fields.append(button('Remove', () => { editLabels.splice(index, 1); renderEditor(); }, 'remove'));
    const definition = node('textarea'); definition.value = label.definition; definition.placeholder = 'Describe exactly when this label should apply.'; definition.setAttribute('aria-label', 'Label definition'); definition.maxLength = 400;
    definition.oninput = () => { label.definition = definition.value; };
    card.append(fields, definition); $('#label-editor').append(card);
  });
}

async function uploadFiles(files) {
  if (uploading) return;
  uploading = true;
  const structured = new Set(files.filter(item => /\.(json|jsonl)$/i.test(item.name)).map(item => item.name.replace(/\.[^.]+$/, '').toLowerCase()));
  const supported = files.filter(item => /\.(txt|json|jsonl|vtt|srt)$/i.test(item.name) && (!/\.(txt|vtt|srt)$/i.test(item.name) || !structured.has(item.name.replace(/\.[^.]+$/, '').toLowerCase())));
  let added = 0, unchanged = 0, invalid = 0, failed = 0;
  $('#notice').textContent = '';
  try {
    for (let index = 0; index < supported.length; index++) {
      const item = supported[index];
      $('#upload-status').textContent = `Importing ${index + 1} / ${supported.length}: ${item.name}`;
      try {
        if (item.file.size > 20000000) throw Error('File exceeds 20 MB.');
        const result = await api('/api/upload', {name: item.name, text: await item.file.text()});
        added += result.added_or_updated; unchanged += result.unchanged; invalid += result.invalid;
      } catch (error) { failed++; $('#notice').textContent = `${item.name}: ${error.message}`; }
    }
    $('#upload-status').textContent = `${added} added or updated · ${unchanged} unchanged · ${invalid} invalid records · ${failed} failed files${files.length > supported.length ? ` · ${files.length - supported.length} unsupported files skipped` : ''}`;
  } finally { uploading = false; await refresh(); await render(); }
}
async function droppedEntry(entry, prefix = '') {
  if (entry.isFile) {
    const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
    return [{file, name: prefix + file.name}];
  }
  const reader = entry.createReader(); let files = [];
  while (true) {
    const entries = await new Promise((resolve, reject) => reader.readEntries(resolve, reject));
    if (!entries.length) return files;
    for (const child of entries) files.push(...await droppedEntry(child, prefix + entry.name + '/'));
  }
}

$('#settings-button').onclick = openSettings;
document.querySelectorAll('[data-close]').forEach(element => element.onclick = () => $('#' + element.dataset.close).close());
$('#key-form').onsubmit = async event => {
  event.preventDefault();
  try { await api('/api/key', {key: $('#api-key').value}); $('#api-key').value = ''; $('#notice').textContent = ''; $('#settings-message').textContent = 'Key saved. You can classify calls now.'; await refresh(); }
  catch (error) { $('#settings-message').textContent = error.message; }
};
$('#add-label').onclick = () => { if (editLabels.length < 24) { editLabels.push({id: 'custom_' + crypto.randomUUID().replaceAll('-', ''), group: 'Pain points', name: '', definition: ''}); renderEditor(); } };
$('#save-labels').onclick = async () => {
  try { await api('/api/labels', {labels: editLabels}); $('#settings-message').textContent = 'Labels saved. Classify pending calls to apply them.'; $('#notice').textContent = ''; await refresh(); }
  catch (error) { $('#settings-message').textContent = error.message; }
};
async function startClassification(retry) {
  if (!state.has_key) return openSettings();
  $('#notice').textContent = '';
  await api('/api/classify', {retry}); await refresh();
}
$('#classify').onclick = () => startClassification(false).catch(showError);
$('#retry').onclick = () => startClassification(true).catch(showError);
$('#stop').onclick = () => api('/api/stop', {}).then(refresh).catch(showError);
$('#calls-tab').onclick = () => switchView('calls').catch(showError);
$('#insights-tab').onclick = () => switchView('insights').catch(showError);
$('#insight-group').onchange = () => renderInsights().catch(showError);
$('#previous').onclick = () => { page--; render().catch(showError); };
$('#next').onclick = () => { page++; render().catch(showError); };
for (const id of ['label-filter', 'value-filter', 'status-filter']) $('#' + id).onchange = () => { page = 0; render().catch(showError); };
let searchTimer;
$('#search').oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { page = 0; render().catch(showError); }, 250); };
$('#files-button').onclick = () => $('#files').click(); $('#folder-button').onclick = () => $('#folder').click();
for (const id of ['files', 'folder']) $('#' + id).onchange = event => uploadFiles([...event.target.files].map(file => ({file, name: file.webkitRelativePath || file.name}))).catch(showError);
$('#dropzone').ondragover = event => { event.preventDefault(); $('#dropzone').classList.add('drag'); };
$('#dropzone').ondragleave = () => $('#dropzone').classList.remove('drag');
$('#dropzone').ondrop = async event => {
  event.preventDefault(); $('#dropzone').classList.remove('drag');
  try {
    const items = [...event.dataTransfer.items].filter(item => item.kind === 'file');
    const entries = items.map(item => item.webkitGetAsEntry?.());
    const fallback = [...event.dataTransfer.files].map(file => ({file, name: file.name}));
    let files = [];
    if (entries.length && entries.every(Boolean)) { for (const entry of entries) files.push(...await droppedEntry(entry)); }
    else files = fallback;
    await uploadFiles(files);
  } catch (error) { showError(error); }
};
$('#dropzone').onkeydown = event => { if (event.target === $('#dropzone') && ['Enter', ' '].includes(event.key)) { event.preventDefault(); $('#files').click(); } };
async function poll() { try { await refresh(); } catch (error) { showError(error); } finally { setTimeout(poll, 2500); } }
poll();
