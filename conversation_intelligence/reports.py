"""Offline report preparation from saved labels and a bounded evidence sample."""

import json
from datetime import datetime, timezone
from itertools import zip_longest
from pathlib import Path

from .labels import VALUES

KINDS = ('prospects', 'opportunities', 'playbook')
DEFAULT_OUTCOMES = ('intent_interested', 'intent_followup', 'intent_declined', 'outcome_purchase')
EXPECTED_GROUPS = ('Pain points', 'Objections', 'Valued propositions', 'Buying signals', 'Sales behaviors')


def build_packet(store, rep=None, samples=12, outcomes=None, kind='all'):
    if type(samples) is not int or not 0 <= samples <= 30:
        raise ValueError('Samples must be between 0 and 30.')
    if kind not in (*KINDS, 'all'):
        raise ValueError('Unknown report kind.')
    # All counts and sampled text must refer to one SQLite read snapshot, even during classification.
    store.db.execute('SAVEPOINT report_snapshot')
    try:
        return _build_packet(store, rep, samples, outcomes, kind)
    finally:
        store.db.execute('RELEASE report_snapshot')


def _build_packet(store, rep, samples, outcomes, kind):
    labels, profile = store.labels(), store.profile()
    ids = {label['id'] for label in labels}
    requested = list(dict.fromkeys(DEFAULT_OUTCOMES if outcomes is None else outcomes))
    if not 1 <= len(requested) <= 6 or any(not isinstance(value, str) for value in requested):
        raise ValueError('Select between 1 and 6 outcome labels.')
    if outcomes is not None and set(requested) - ids:
        raise ValueError('Unknown outcome label. Run conversations labels to see configured IDs.')
    signals = [value for value in requested if value in ids]
    scope_sql = ' AND c.rep=?' if rep is not None else ''
    scope_params = [rep] if rep is not None else []
    statuses = store.db.execute('''SELECT COALESCE(r.status,'pending') status,COUNT(*) n
        FROM label_calls c LEFT JOIN label_results r
        ON r.call_id=c.id AND r.input_hash=c.input_hash AND r.profile=?
        WHERE 1=1''' + scope_sql + ' GROUP BY 1', [profile, *scope_params]).fetchall()
    scope = {value: 0 for value in ('completed', 'pending', 'failed', 'running')}
    scope.update({row['status']: row['n'] for row in statuses})
    scope['total'] = sum(scope.values())
    scope['rep'] = rep
    if rep is not None and not scope['total']:
        raise ValueError('No calls match that exact representative name.')
    cte = '''WITH eligible AS (
        SELECT c.id,c.external_id,c.rep,c.date,c.input_hash FROM label_calls c
        JOIN label_results r ON r.call_id=c.id AND r.input_hash=c.input_hash
        WHERE r.profile=? AND r.status='completed' ''' + scope_sql + '''),
        answers AS (SELECT a.* FROM label_answers a JOIN eligible c
        ON c.id=a.call_id AND c.input_hash=a.input_hash WHERE a.profile=?) '''
    params = [profile, *scope_params, profile]
    counts = {(row['label_id'], row['value']): row['n'] for row in store.db.execute(
        cte + 'SELECT label_id,value,COUNT(*) n FROM answers GROUP BY label_id,value', params)}
    summaries = [{**label, 'counts': {value: counts.get((label['id'], value), 0) for value in VALUES},
                  'denominator': scope['completed']} for label in labels]
    representatives = [dict(row) for row in store.db.execute(
        cte + 'SELECT rep,COUNT(*) calls FROM eligible GROUP BY rep ORDER BY calls DESC,rep', params)]
    comparisons = []
    if signals:
        marks = ','.join('?' for _ in signals)
        rows = store.db.execute(cte + '''SELECT a.label_id,b.label_id signal,a.value,b.value signal_value,COUNT(*) n
            FROM answers a JOIN answers b ON a.call_id=b.call_id AND a.input_hash=b.input_hash
            WHERE b.label_id IN (''' + marks + ''') AND a.label_id!=b.label_id
            GROUP BY a.label_id,b.label_id,a.value,b.value''', params + signals)
        matrices = {}
        for row in rows:
            matrix = matrices.setdefault((row['label_id'], row['signal']), {a: {b: 0 for b in VALUES} for a in VALUES})
            matrix[row['value']][row['signal_value']] = row['n']
        for (label, signal), matrix in sorted(matrices.items()):
            denominator = sum(matrix['present'].values())
            absent_denominator = sum(matrix['absent'].values())
            comparisons.append({'id': label + '__' + signal, 'label_id': label, 'signal_id': signal,
                'joint_counts': matrix,
                'signal_present_given_label_present': {'numerator': matrix['present']['present'], 'denominator': denominator},
                'signal_present_given_label_explicitly_absent': {'numerator': matrix['absent']['present'], 'denominator': absent_denominator},
                'exploratory': denominator < 20 or absent_denominator < 20})
    # Interleave label groups so a bounded sample includes sales behaviors as well as pains.
    grouped = {}
    for label in labels:
        grouped.setdefault(label['group'], []).append(label)
    order = list(grouped)
    if kind in ('opportunities', 'playbook'):
        order.sort(key=lambda group: group != 'Sales behaviors')
    ordered = [label for group in zip_longest(*(grouped[name] for name in order)) for label in group if label]
    signal_labels = [label for signal in signals for label in labels if label['id'] == signal]
    ordered = signal_labels + [label for label in ordered if label['id'] not in signals]
    evidence, seen = [], set()
    used_calls = set()
    # Reserve room for counterexamples and ambiguity when available; then fill spare slots.
    phases = [('present', max(0, samples - 2)), ('absent', max(0, samples - 1)), ('uncertain', samples), ('present', samples)]
    if samples <= 2:
        phases = [('present', samples), ('absent', samples), ('uncertain', samples)]
    for value, cap in phases:
        for label in ordered:
            if len(evidence) >= cap:
                break
            candidates = store.db.execute(cte + '''SELECT c.*,a.chunk,a.confidence FROM answers a
                JOIN eligible c ON c.id=a.call_id WHERE a.label_id=? AND a.value=?
                ORDER BY a.confidence DESC,c.id LIMIT 30''', params + [label['id'], value]).fetchall()
            candidates = sorted(candidates, key=lambda row: row['id'] in used_calls)
            for row in candidates:
                pair = (row['id'], row['chunk'])
                if pair in seen:
                    continue
                start = row['chunk'] * 5700
                excerpt = store.db.execute('SELECT substr(transcript,?,6000),length(transcript) FROM label_calls WHERE id=?', (start + 1, row['id'])).fetchone()
                if not excerpt[0]:
                    continue
                chunk_labels = [dict(a) for a in store.db.execute(
                    cte + 'SELECT label_id,value,confidence FROM answers WHERE call_id=? AND chunk=? ORDER BY label_id', params + [row['id'], row['chunk']])]
                evidence.append({'id': f'E{len(evidence) + 1:02}', 'call_id': row['external_id'], 'internal_call_id': row['id'],
                    'rep': row['rep'], 'date': row['date'], 'input_hash': row['input_hash'],
                    'chunk': row['chunk'], 'character_start': start, 'character_end': start + len(excerpt[0]),
                    'full_call_characters': excerpt[1], 'truncated_call': start > 0 or len(excerpt[0]) < excerpt[1],
                    'selected_for': {'label_id': label['id'], 'value': value},
                    'labels_assigned_to_chunk': chunk_labels, 'text': excerpt[0]})
                seen.add(pair)
                used_calls.add(row['id'])
                break
    covered = {answer['label_id'] for entry in evidence for answer in entry['labels_assigned_to_chunk'] if answer['value'] == 'present'}
    missing = [group for group in EXPECTED_GROUPS if group not in grouped]
    warnings = [
        'Counts measure calls, not unique prospects or deals. No CRM outcomes or lead-quality controls are joined.',
        'Labels describe mentions anywhere in a call, not its final state. Co-occurrence does not establish cause or sequence.',
        'Evidence is a purposive sample of classifier-selected chunks, not verified quotes or a representative sample.',
        'Speaker identifiers and representative metadata do not by themselves establish voice-to-person attribution.',
        'Reports make no API requests. Narrative generation requires an agent to read the supplied prompts and packet.'
    ]
    if not scope['completed']:
        warnings.append('No completed classifications: factual findings and transferable skill claims are not available yet.')
    if missing:
        warnings.append('Not measured by a matching group in this label set: ' + ', '.join(missing) + '. Custom group names require manual interpretation.')
    if len(representatives) != 1 or (representatives and representatives[0]['rep'] in ('', 'Unassigned')):
        warnings.append('No single identified representative is established. Use a team playbook or rerun with --rep EXACT_NAME.')
    return {'schema_version': 1, 'created_at': datetime.now(timezone.utc).isoformat(), 'profile': profile,
        'scope': scope, 'representatives': representatives, 'labels': summaries, 'comparisons': comparisons,
        'outcome_labels': signals, 'missing_default_outcome_labels': [v for v in requested if v not in ids],
        'missing_groups': missing, 'evidence': evidence,
        'sampling': {'max_excerpts': samples, 'max_characters_per_excerpt': 6000,
            'method': 'Outcome signals first, then group-interleaved labels; reserve slots for absence/uncertainty when available; fill spare slots with present examples. High confidence first, favor different calls; at most 30 candidates per label/state.',
            'present_labels_without_sample': [row['id'] for row in summaries if row['counts']['present'] and row['id'] not in covered]},
        'warnings': warnings}


def _cell(value):
    return ''.join(char if char.isprintable() else ' ' for char in str(value)).replace('|', '\\|').replace('<', '&lt;').replace('>', '&gt;')


def summary_markdown(packet):
    scope = packet['scope']
    lines = ['# Sales analysis: computed facts', '',
        'This is a statistics summary, not an LLM-written research report. Use the report prompts for interpretation.', '',
        f"Snapshot: {packet['created_at']}. Scope: {_cell(scope['rep'] or 'all representatives')}.",
        f"{scope['completed']} classified / {scope['total']} imported calls; {scope['pending']} pending, {scope['failed']} failed, {scope['running']} running.",
        f"{len(packet['evidence'])} sampled excerpts. Counts are calls, not unique prospects.", '']
    if not scope['completed']:
        lines += ['**Not enough data yet. Classify calls before drawing conclusions.**', '']
    for group in dict.fromkeys(row['group'] for row in packet['labels']):
        lines += ['## ' + _cell(group), '', '| Label | Present / classified | Explicitly absent | Not discussed | Uncertain | Reference |',
                  '| --- | --- | --- | --- | --- | --- |']
        for row in sorted((row for row in packet['labels'] if row['group'] == group), key=lambda row: -row['counts']['present']):
            n = row['counts']
            lines.append(f"| {_cell(row['name'])} | {n['present']}/{row['denominator']} | {n['absent']} | {n['not_discussed']} | {n['uncertain']} | [label:{row['id']}] |")
        lines.append('')
    lines += ['## Limits and next steps', ''] + ['- ' + warning for warning in packet['warnings']]
    lines += ['', 'Read START_HERE.md to produce the prospect report, coaching opportunities, and transferable playbook.', '']
    return '\n'.join(lines)


def write_report(store, kind='all', output=None, rep=None, samples=12, context=None, outcomes=None):
    context_text = ''
    if context:
        context_path = Path(context).expanduser()
        if context_path.stat().st_size > 48000:
            raise ValueError('Business context must be at most 12,000 characters.')
        context_text = context_path.read_text(encoding='utf-8')
        if len(context_text) > 12000:
            raise ValueError('Business context must be at most 12,000 characters.')
    packet = build_packet(store, rep, samples, outcomes, kind)
    packet['business_context'] = context_text
    output = Path(output).expanduser() if output else Path('private/reports') / datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
    if output.exists():
        raise ValueError('Output directory already exists. Choose a new directory to preserve previous reports.')
    prompts = Path(__file__).with_name('prompts')
    system = (prompts / 'system.md').read_text()
    kinds = KINDS if kind == 'all' else (kind,)
    files = {'data.json': json.dumps(packet, ensure_ascii=False, indent=2) + '\n', 'summary.md': summary_markdown(packet)}
    for task in kinds:
        files[task + '.prompt.md'] = system + '\n\n' + (prompts / (task + '.md')).read_text() + '\n\nRead data.json in this directory as the sole evidence packet. Write the requested output files in this directory; preserve the input files.\n'
    files['START_HERE.md'] = '''# Generate the sales reports

This folder is private: data.json includes sampled transcript excerpts and representative names. Keep it out of public repositories. Preparing this folder makes no API requests.

1. Review summary.md for computed counts and coverage. If there are no classified calls, classify first and generate a new report pack.
2. In your chosen coding agent, ask: "Read the .prompt.md files and data.json in this directory. Follow each report task, write the requested Markdown reports here, and keep evidence citations. Do not fetch the original transcript collection or send data to other services."
3. Review every proposed skill rule against its cited excerpt before training another salesperson or agent. The prompts request prospects.md, opportunities.md, playbook.md, and sales-agent.md when all three tasks are selected.
4. For management and the sales team, create executive editions of the finished documents: run `conversations executive prepare .` here, follow `executive/START_HERE.md`, then `conversations executive render executive`. Install PDF support with `pip install '.[pdf]'` from the repository. Share only the exported PDFs.

The local command prepares evidence and prompts; it does not automatically invoke a narrative model. If you use a hosted agent, the excerpts you give that agent are shared with its provider. No new provider is configured by this tool.

To focus on one salesperson, regenerate using --rep with their exact metadata name. To adapt the business context, copy examples/report-context.md into your private workspace and pass --context. Missing labels require new classification; changing prompts alone cannot recover information never measured.
'''
    output.mkdir(parents=True, mode=0o700)
    for name, text in files.items():
        path = output / name
        with path.open('x', encoding='utf-8') as stream:
            stream.write(text)
        path.chmod(0o600)
    return output.resolve(), packet
