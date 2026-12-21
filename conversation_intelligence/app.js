const $ = selector => document.querySelector(selector);
let view = 'Conversations';
let page = 0;
let requestVersion = 0;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function error(error) { $('#summary').textContent = error.message; }
function button(text, action) {
  const node = el('button', text);
  node.onclick = () => Promise.resolve().then(action).catch(error);
  return node;
}

async function request(path, data) {
  const response = await fetch(path, data === undefined ? {} : {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)
  });
  const body = await response.json();
  if (!response.ok) throw Error(body.error || 'Request failed');
  return body;
}

function dateLabel(value) {
  if (!value) return 'Date unavailable';
  const date = new Date(typeof value === 'number' ? value * 1000 : value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString();
}

async function load() {
  const version = ++requestVersion;
  const search = encodeURIComponent($('#search').value);
  const data = await request(`/api/conversations?page=${page}&q=${search}`);
  if (version !== requestVersion) return;
  $('#heading').textContent = view;
  $('#summary').textContent = `${data.calls} calls · ${data.total} transcript assets · ${data.analyzed} analyzed · Findings require review`;
  document.querySelectorAll('[data-view]').forEach(node => node.classList.toggle('selected', node.dataset.view === view));
  const list = $('#list');
  list.replaceChildren();
  if (view !== 'Conversations') {
    const groups = await request(`/api/groups?view=${view}&q=${search}`);
    if (version !== requestVersion) return;
    for (const group of groups) list.append(button(`${group.label} · ${group.calls} calls`, () => showGroup(group)));
    if (!groups.length) list.append(el('p', 'No current findings for this view. Analyze calls or change your search.'));
    return;
  }
  for (const row of data.items) {
    const card = el('article');
    card.append(button(row.metadata.title, () => openDetail(row.id)), el('p', row.metadata.rep), el('small', dateLabel(row.metadata.date)), el('p', row.status, 'tag'));
    list.append(card);
  }
  const controls = el('div');
  if (page > 0) controls.append(button('Previous', () => { page--; return load(); }));
  if ((page + 1) * 30 < data.total) controls.append(button('Next', () => { page++; return load(); }));
  list.append(controls);
  if (!data.total) list.append(el('p', 'No conversations. Import transcripts or run the demo command.'));
}

function showGroup(group) {
  const detail = $('#detail');
  detail.replaceChildren(el('h2', group.label));
  for (const item of group.assets) {
    const card = el('article');
    card.append(button(item.title, () => openDetail(item.id)), el('p', dateLabel(item.date), 'muted'));
    if (!item.observations.length) card.append(el('p', 'No current eligible findings.'));
    for (const observation of item.observations) card.append(el('p', observation.claim), el('blockquote', observation.quote), el('small', `${observation.review} · role ${observation.attribution || 'unknown'}`));
    detail.append(card);
  }
}

async function openDetail(id) {
  const row = await request('/api/detail?id=' + encodeURIComponent(id));
  const detail = $('#detail');
  detail.replaceChildren(el('h2', row.metadata.title), el('p', `${dateLabel(row.metadata.date)} · ${row.asset}`, 'muted'));
  if (row.body.quality_flags.length) detail.append(el('p', 'Transcript quality flags: ' + row.body.quality_flags.join(', '), 'error'));
  if (row.run?.error) detail.append(el('p', row.run.error, 'error'));
  const roles = {...row.roles};
  const roleBox = el('article');
  roleBox.append(el('h3', 'Speaker roles'), el('p', 'Confirm voices before evaluating a salesperson. Changes require reanalysis.', 'muted'));
  const speakers = [...new Set(row.body.segments.map(segment => segment.speaker).filter(speaker => speaker && speaker !== 'UNKNOWN'))];
  for (const speaker of speakers) {
    const label = el('label', speaker + ' ');
    const select = el('select');
    for (const value of ['unknown', 'salesperson', 'prospect']) {
      const option = el('option', value);
      option.value = value;
      select.append(option);
    }
    select.value = roles[speaker] || 'unknown';
    select.onchange = () => { roles[speaker] = select.value; };
    label.append(select);
    roleBox.append(label);
  }
  if (speakers.length) roleBox.append(button('Save roles', async () => {
    await request('/api/roles', {conversation: row.id, roles});
    await load();
    await openDetail(row.id);
  }));
  else roleBox.append(el('p', 'Speaker attribution is unavailable. Content findings remain unattributed; salesperson coaching is disabled.'));
  detail.append(roleBox, el('h3', 'Findings'));
  if (row.run?.status !== 'completed') detail.append(el('p', 'No current completed analysis. Run the local analyze command. Previous results, if any, remain in analysis history.'));
  const findings = row.run?.status === 'completed' ? row.run.observations : [];
  if (row.run?.status === 'completed' && !findings.length) detail.append(el('p', 'Analysis completed with no supported findings. This is not a verified absence of customer needs.'));
  findings.forEach((finding, index) => {
    const card = el('article');
    card.append(el('span', `${finding.kind} / ${finding.category}`, 'tag'), el('p', finding.claim), el('blockquote', finding.quote));
    card.append(el('small', `${finding.review} · ${finding.basis} · ${finding.statement || 'inferred'} · role ${finding.attribution || 'unknown'}`));
    card.append(button('Show evidence', () => {
      document.querySelectorAll('.active').forEach(node => node.classList.remove('active'));
      const target = document.getElementById('segment-' + finding.segment_id);
      target?.scrollIntoView({behavior: 'smooth', block: 'center'});
      target?.classList.add('active');
    }));
    for (const decision of ['accepted', 'rejected', 'unreviewed']) card.append(button(decision, async () => {
      await request('/api/review', {run: row.run.id, index, decision});
      await load();
      await openDetail(row.id);
    }));
    detail.append(card);
  });
  const history = el('details');
  history.append(el('summary', 'Analysis history'));
  for (const run of row.history || []) {
    const card = el('article');
    card.append(el('p', `${dateLabel(run.created)} · ${run.status}${run.id === row.run?.id ? ' · selected' : ' · previous attempt'}`));
    if (run.error) card.append(el('p', run.error, 'error'));
    for (const finding of run.observations) card.append(el('p', finding.claim), el('blockquote', finding.quote), el('small', finding.review + ' · historical result'));
    history.append(card);
  }
  detail.append(history, el('h3', 'Transcript'));
  for (const segment of row.body.segments) {
    const card = el('article');
    card.id = 'segment-' + segment.id;
    card.append(el('small', `${segment.speaker} · ${segment.start == null ? 'untimed' : Math.round(segment.start) + 's'}`), el('p', segment.text));
    detail.append(card);
  }
}

document.querySelectorAll('[data-view]').forEach(node => {
  node.onclick = () => {
    view = node.dataset.view;
    page = 0;
    $('#detail').replaceChildren();
    load().catch(error);
  };
});
let timer;
$('#search').oninput = () => {
  clearTimeout(timer);
  timer = setTimeout(() => { page = 0; load().catch(error); }, 250);
};
load().catch(error);
