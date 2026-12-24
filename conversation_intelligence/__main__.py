import argparse
import getpass
import json
import os
import sys
from pathlib import Path

from .core import encoded, worker_lock
from .labels import Classifier, LabelStore, MODEL, NoWork, VALUES


def clean(value):
    return ''.join(character if character.isprintable() else ' ' for character in str(value))


def table(headers, rows):
    rows = [[clean(value) for value in row] for row in rows]
    widths = [max(len(header), *(len(row[index]) for row in rows)) if rows else len(header) for index, header in enumerate(headers)]
    print('  '.join(header.ljust(widths[index]) for index, header in enumerate(headers)))
    print('  '.join('-' * width for width in widths))
    for row in rows:
        print('  '.join(value.ljust(widths[index]) for index, value in enumerate(row)))


def parser():
    result = argparse.ArgumentParser(description='Import call transcripts, label them with Jev, and query the saved results.')
    result.add_argument('--db', default=os.environ.get('CONVERSATIONS_DB') or str(Path.home() / '.local-conversations' / 'workspace.db'), help='SQLite workspace (or set CONVERSATIONS_DB)')
    commands = result.add_subparsers(dest='command', required=True)
    commands.add_parser('key', help='Save your Jev API key with a hidden terminal prompt')
    imp = commands.add_parser('import', help='Import a transcript file or folder; unchanged calls are skipped')
    imp.add_argument('path')
    imp.add_argument('--json', action='store_true')
    run = commands.add_parser('classify', help='Classify pending calls with Jev; completed calls are cached')
    run.add_argument('--limit', type=int, help='Attempt at most this many calls')
    run.add_argument('--retry', action='store_true', help='Process failed calls instead of pending calls')
    run.add_argument('--call-id', help='Process one external or internal call ID')
    run.add_argument('--json', action='store_true')
    labels = commands.add_parser('labels', help='List labels, or load edited definitions')
    label_source = labels.add_mutually_exclusive_group()
    label_source.add_argument('--load', metavar='JSON_FILE')
    label_source.add_argument('--preset', choices=['starter', 'sales'], help='Load a built-in label set; changed definitions require classification again')
    labels.add_argument('--json', action='store_true')
    stats = commands.add_parser('stats', help='Show imported, classified, pending, and failed counts')
    stats.add_argument('--json', action='store_true')
    calls = commands.add_parser('calls', help='List calls; filter by label, status, or text')
    calls.add_argument('--label', default='', help='Label ID from conversations labels')
    calls.add_argument('--value', choices=VALUES, default='present')
    calls.add_argument('--status', choices=['pending', 'completed', 'failed', 'running'], default='')
    calls.add_argument('--search', default='')
    calls.add_argument('--page', type=int, default=0, help='Zero-based page, 40 calls per page')
    calls.add_argument('--json', action='store_true')
    show = commands.add_parser('show', help='Show one call, its labels, and its transcript')
    show.add_argument('call_id')
    show.add_argument('--json', action='store_true')
    show.add_argument('--transcript', action='store_true', help='Also print the transcript')
    insights = commands.add_parser('insights', help='Rank labels by call count without calling a model')
    insights.add_argument('--group', help='For example: Pain points, Objections, Buying signals')
    insights.add_argument('--json', action='store_true')
    report = commands.add_parser('report', help='Prepare saved statistics, sampled evidence, and report prompts; no API requests')
    report.add_argument('kind', nargs='?', choices=['all', 'prospects', 'opportunities', 'playbook'], default='all')
    report.add_argument('--rep', help='Exact representative name; required for a playbook of one specific person')
    report.add_argument('--samples', type=int, default=12, help='Maximum 6,000-character excerpts to include (0–30, default 12)')
    report.add_argument('--out', help='New output directory; defaults to private/reports/<timestamp>')
    report.add_argument('--context', help='Optional business context text file, maximum 12,000 characters')
    report.add_argument('--outcome-label', action='append', help='Label ID to compare against other labels; repeat for up to 6 custom signals')
    executive = commands.add_parser('executive', help='Prepare executive briefs from finished reports, or export them as PDFs; no API requests')
    executive_commands = executive.add_subparsers(dest='executive_action', required=True)
    prepare = executive_commands.add_parser('prepare', help='Snapshot finished reports and prepare executive-writing instructions')
    prepare.add_argument('directory', help='Directory containing the finished Markdown reports')
    prepare.add_argument('--out', help='New private workspace; default: <report directory>/executive')
    render = executive_commands.add_parser('render', help='Export edited executive Markdown briefs to shareable PDFs')
    render.add_argument('directory', help='Executive workspace produced by prepare')
    render.add_argument('--out', help='New PDF-only directory; default: <executive workspace>/pdf')
    render.add_argument('--brand', default='Sales Intelligence Engine', help='Organization or report brand shown in the page footer')
    web = commands.add_parser('serve', help='Open the optional browser viewer')
    web.add_argument('--port', type=int, default=8765)
    return result


def classify(args):
    manager = Classifier(args.db)
    try:
        manager.start(args.retry, args.limit, args.call_id)
    except NoWork as error:
        print(encoded({'completed': 0, 'failed': 0, 'message': str(error)}) if args.json else str(error))
        return 0
    last = None
    interrupted = False
    while manager.thread.is_alive():
        try:
            status = dict(manager.progress)
            signature = (status['completed'], status['failed'], status['message'])
            if signature != last and not args.json:
                print(f"[{status['completed'] + status['failed']}/{status['total']}] {clean(status['message'])}", flush=True)
                last = signature
            manager.thread.join(.5)
        except KeyboardInterrupt:
            manager.stop_event.set()
            interrupted = True
            if not args.json:
                print('Stopping after the in-flight request. Completed results are saved.', flush=True)
    result = dict(manager.progress)
    if args.json:
        print(encoded(result))
    else:
        print(f"{result['completed']} classified · {result['failed']} failed. {clean(result['message'])}")
    return 130 if interrupted else (1 if result['failed'] or result['completed'] == 0 else 0)


def run(args):
    if args.command == 'executive':
        from .executive import prepare_executive, render_executive
        if args.executive_action == 'prepare':
            directory, names = prepare_executive(args.directory, args.out)
            print(f'Executive workspace: {directory}\n{len(names)} reports ready for executive editing.')
            print('Read START_HERE.md with your agent to write the briefs, then run conversations executive render. No API request was made.')
        else:
            directory, pages = render_executive(args.directory, args.out, args.brand)
            print(f'PDFs: {directory}')
            for name, count in pages.items():
                print(f'{name}: {count} page(s)')
            print('Share the PDFs only; the executive workspace also contains private source reports.')
        return 0
    if args.command == 'serve':
        from .label_web import serve
        serve(args.db, args.port)
        return 0
    store = LabelStore(args.db)
    try:
        if not store.db.execute('SELECT 1 FROM label_calls LIMIT 1').fetchone():
            store.refresh_index()
        if args.command == 'key':
            manager = Classifier(args.db)
            manager.save_key(getpass.getpass('Jev API key (hidden): '))
            print('Key saved on this machine. Run conversations classify to start.')
        elif args.command == 'import':
            path = Path(args.path).expanduser().resolve()
            if not path.exists():
                raise ValueError('Import path does not exist.')
            files = sorted(path.rglob('*')) if path.is_dir() else [path]
            totals = {'added_or_updated': 0, 'unchanged': 0, 'invalid': 0, 'failed_files': 0}
            supported = {'.txt', '.json', '.jsonl', '.vtt', '.srt'}
            files = [file for file in files if file.is_file() and file.suffix.lower() in supported]
            structured = {str(file.with_suffix('')).casefold() for file in files if file.suffix.lower() in ('.json', '.jsonl')}
            files = [file for file in files if file.suffix.lower() not in ('.txt', '.vtt', '.srt') or str(file.with_suffix('')).casefold() not in structured]
            if not files:
                raise ValueError('No transcript files found. Use TXT, JSON, JSONL, VTT, or SRT.')
            for index, file in enumerate(files):
                try:
                    if file.stat().st_size > 20_000_000:
                        raise ValueError('File exceeds 20 MB.')
                    name = str(file.relative_to(path)) if path.is_dir() else file.name
                    result = store.upload(name, file.read_text(encoding='utf-8-sig'))
                    for key in result:
                        totals[key] += result[key]
                except (ValueError, OSError) as error:
                    totals['failed_files'] += 1
                    print(f'{clean(file.name)}: {clean(error)}', file=sys.stderr)
                if not args.json and (index + 1) % 100 == 0:
                    print(f'Imported {index + 1}/{len(files)} files…', file=sys.stderr)
            print(encoded(totals) if args.json else f"{totals['added_or_updated']} added or updated · {totals['unchanged']} unchanged · {totals['invalid']} invalid records · {totals['failed_files']} failed files")
            return 1 if totals['failed_files'] or totals['invalid'] else 0
        elif args.command == 'classify':
            return classify(args)
        elif args.command == 'labels':
            if args.load or args.preset:
                path = Path(args.load) if args.load else Path(__file__).with_name('sales-analysis.json' if args.preset == 'sales' else 'labels.json')
                with worker_lock(store.path):
                    store.save_labels(json.loads(path.read_text()))
                if not args.json:
                    print('Labels saved. Calls without results for these definitions are pending.')
            labels = store.labels()
            if args.json:
                print(encoded(labels))
            else:
                table(['ID', 'Group', 'Label'], [[label['id'], label['group'], label['name']] for label in labels])
                print('\nEdit definitions: conversations labels --json > labels.json\nThen load them: conversations labels --load labels.json')
        elif args.command == 'stats':
            stats = store.stats()
            if args.json:
                print(encoded(stats))
            else:
                table(['Calls', 'Classified', 'Pending', 'Failed', 'Running'], [[stats['total'], stats['completed'], stats['pending'], stats['failed'], stats['running']]])
                print(f"Jev key: {'configured' if Classifier(args.db).key() else 'missing (run conversations key)'} · model: {MODEL}")
        elif args.command == 'calls':
            if args.page < 0:
                raise ValueError('Page cannot be negative.')
            result = store.calls(args.search, args.label, args.value, args.status, args.page)
            if args.json:
                print(encoded(result))
            else:
                names = {label['id']: label['name'] for label in store.labels()}
                table(['Call ID', 'Title', 'Status', 'Labels'], [[row['external_id'], row['title'][:45], row['status'], ', '.join(names[a['label_id']] + (' ?' if a['value'] == 'uncertain' else '') for a in row['labels'])] for row in result['items']])
                print(f"\n{result['total']} matching calls · page {args.page} (40 per page)")
        elif args.command == 'show':
            call = store.detail(args.call_id)
            if args.json:
                print(encoded(call))
            else:
                print(clean(call['title']) + '\n')
                names = {label['id']: label['name'] for label in store.labels()}
                table(['Label', 'Result', 'Confidence'], [[names[a['label_id']], a['value'], f"{a['confidence']:.0%}"] for a in call['labels']])
                if not call['labels']:
                    print('Not classified with the current labels yet.')
                if args.transcript:
                    print('\nTranscript:\n')
                    for line in call['transcript'].splitlines():
                        print(clean(line))
        elif args.command == 'insights':
            rows, stats = store.insights(), store.stats()
            if args.group:
                rows = [row for row in rows if row['group'].casefold() == args.group.casefold()]
                if not rows:
                    raise ValueError('Unknown group. Run conversations labels to see available groups.')
            rows.sort(key=lambda row: (-row['present'], row['group'], row['name']))
            if args.json:
                print(encoded({'classified_calls': stats['completed'], 'total_calls': stats['total'], 'labels': rows}))
            elif not stats['completed']:
                print(f"No classified calls yet ({stats['total']} imported). Add your Jev key and run conversations classify.")
            else:
                print(f"Based on {stats['completed']} classified calls out of {stats['total']} imported.\n")
                table(['Label', 'Group', 'Calls', '% of classified', 'Uncertain', 'Not discussed'], [[r['name'], r['group'], r['present'], f"{r['present'] / stats['completed']:.1%}", r['uncertain'], r['not_discussed']] for r in rows])
                print('\nCalls may have several labels. These counts use saved results; no model request was made.')
        elif args.command == 'report':
            from .reports import write_report
            directory, packet = write_report(store, args.kind, args.out, args.rep, args.samples, args.context, args.outcome_label)
            print(f"Report pack: {directory}\n{packet['scope']['completed']} classified calls · {len(packet['evidence'])} sampled excerpts.")
            print('summary.md contains computed facts. Read START_HERE.md to generate the narrative reports with your agent. No API request was made.')
    finally:
        store.close()
    return 0


def main():
    args = parser().parse_args()
    try:
        result = run(args)
    except (ValueError, OSError) as error:
        print('Error: ' + clean(error), file=sys.stderr)
        result = 1
    except KeyboardInterrupt:
        result = 130
    raise SystemExit(result)


if __name__ == '__main__':
    main()
