import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from conversation_intelligence.labels import LabelStore, MODEL, validate_labels
from conversation_intelligence.reports import build_packet, write_report


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = LabelStore(self.root / 'calls.db')
        labels = json.loads((Path(__file__).parents[1] / 'conversation_intelligence/sales-analysis.json').read_text())
        self.store.save_labels(labels)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def add(self, call_id, rep='Example Rep', present=(), absent=(), uncertain=(), text=None, status='completed'):
        text = text or 'Prospect: Manual data entry costs us two hours a day.\nSalesperson: What would that extra time let you do?'
        self.store.upload('calls.json', json.dumps({'id': call_id, 'rep': rep, 'text': text}))
        row = self.store.db.execute('SELECT id,input_hash FROM label_calls WHERE external_id=?', (call_id,)).fetchone()
        with self.store.db:
            self.store.db.execute('INSERT INTO label_results VALUES(?,?,?,?,NULL,?,0)', (*row, self.store.profile(), status, MODEL))
            for label in self.store.labels():
                value = 'present' if label['id'] in present else 'absent' if label['id'] in absent else 'uncertain' if label['id'] in uncertain else 'not_discussed'
                self.store.db.execute('INSERT INTO label_answers VALUES(?,?,?,?,?,?,?,?)', (*row, self.store.profile(), label['id'], value, .9, .95, 0))
        return row['id']

    def test_preset_has_24_valid_customer_value_and_behavior_labels(self):
        labels = validate_labels(self.store.labels())
        self.assertEqual(len(labels), 24)
        self.assertEqual(sum(row['group'] == 'Sales behaviors' for row in labels), 6)
        self.assertEqual(sum(row['group'] == 'Valued propositions' for row in labels), 3)

    def test_denominators_joint_counts_and_rep_scope(self):
        self.add('one', present=('pain_manual', 'intent_interested'))
        self.add('two', present=('pain_manual',), absent=('intent_interested',))
        self.add('three', absent=('pain_manual',), present=('intent_interested',))
        self.add('other', rep='Other Rep', present=('pain_manual', 'intent_interested'))
        self.add('failed', status='failed', present=('pain_manual',))
        packet = build_packet(self.store, rep='Example Rep', samples=0)
        self.assertEqual(packet['scope']['completed'], 3)
        self.assertEqual(packet['scope']['failed'], 1)
        pain = next(row for row in packet['labels'] if row['id'] == 'pain_manual')
        self.assertEqual(pain['counts'], dict(present=2, absent=1, not_discussed=0, uncertain=0))
        comparison = next(row for row in packet['comparisons'] if row['id'] == 'pain_manual__intent_interested')
        self.assertEqual(comparison['signal_present_given_label_present'], dict(numerator=1, denominator=2))
        self.assertEqual(comparison['signal_present_given_label_explicitly_absent'], dict(numerator=1, denominator=1))
        self.assertTrue(comparison['exploratory'])
        self.assertEqual(packet['representatives'], [{'rep': 'Example Rep', 'calls': 3}])

    def test_unknowns_are_not_negative_comparison_group(self):
        self.add('one', present=('pain_manual',), uncertain=('intent_interested',))
        self.add('two', present=('intent_interested',))
        packet = build_packet(self.store, samples=0)
        comparison = next(row for row in packet['comparisons'] if row['id'] == 'pain_manual__intent_interested')
        self.assertEqual(comparison['signal_present_given_label_explicitly_absent']['denominator'], 0)
        self.assertEqual(comparison['joint_counts']['not_discussed']['present'], 1)
        self.assertEqual(comparison['joint_counts']['present']['uncertain'], 1)

    def test_stale_input_and_profile_never_appear(self):
        self.add('one', present=('pain_manual',))
        self.store.upload('call.json', json.dumps({'id': 'one', 'rep': 'Example Rep', 'text': 'Changed transcript'}))
        packet = build_packet(self.store)
        self.assertEqual(packet['scope']['completed'], 0)
        self.assertEqual(packet['evidence'], [])
        labels = self.store.labels()
        labels[0]['definition'] += ' Clarification.'
        self.store.save_labels(labels)
        self.assertEqual(build_packet(self.store)['scope']['pending'], 1)

    def test_failed_answer_rows_are_excluded(self):
        self.add('failed', status='failed', present=('pain_manual',), text='NEVER INCLUDE THIS FAILED TEXT')
        packet = build_packet(self.store)
        self.assertEqual(packet['evidence'], [])
        self.assertNotIn('NEVER INCLUDE', json.dumps(packet))
        self.assertEqual(packet['comparisons'], [])

    def test_bounded_exact_chunk_evidence_without_full_corpus(self):
        text = 'A' * 5700 + 'Prospect: I need this workflow automated. ' * 200
        call = self.add('long', present=('pain_manual',), text=text)
        with self.store.db:
            self.store.db.execute("UPDATE label_answers SET chunk=1 WHERE call_id=? AND label_id='pain_manual'", (call,))
        transcript = self.store.detail(call)['transcript']
        packet = build_packet(self.store, samples=1)
        evidence = packet['evidence'][0]
        self.assertEqual(evidence['text'], transcript[5700:11700])
        self.assertEqual(len(evidence['text']), 6000)
        self.assertTrue(evidence['truncated_call'])
        self.assertEqual(evidence['character_start'], 5700)
        self.assertEqual(packet['sampling']['max_excerpts'], 1)
        self.assertNotIn(transcript, json.dumps(packet))

    def test_unknown_rep_and_invalid_inputs(self):
        for size in (-1, 31):
            with self.assertRaises(ValueError):
                build_packet(self.store, samples=size)
        with self.assertRaises(ValueError):
            build_packet(self.store, rep='Nobody')
        with self.assertRaises(ValueError):
            build_packet(self.store, outcomes=['undefined'])
        self.assertFalse(self.store.db.in_transaction)

    def test_zero_data_and_missing_dimensions_are_explicit(self):
        starter = json.loads((Path(__file__).parents[1] / 'conversation_intelligence/labels.json').read_text())
        self.store.save_labels(starter)
        output, packet = write_report(self.store, output=self.root / 'report')
        self.assertIn('Not enough data yet', (output / 'summary.md').read_text())
        self.assertIn('Sales behaviors', packet['missing_groups'])
        self.assertIn('Valued propositions', packet['missing_groups'])
        self.assertEqual(packet['evidence'], [])
        self.assertTrue((output / 'playbook.prompt.md').exists())
        self.assertFalse((output / 'playbook.md').exists())

    def test_private_artifacts_no_overwrite_no_api_and_no_database_change(self):
        self.add('one', present=('pain_manual',))
        context = self.root / 'context.md'
        context.write_text('Our offer is a hypothetical workflow tool.')
        before = self.store.db.total_changes
        with patch('conversation_intelligence.labels.Jev.classify', side_effect=AssertionError('No API')):
            output, packet = write_report(self.store, output=self.root / 'report', context=context)
        self.assertEqual(self.store.db.total_changes, before)
        self.assertEqual(packet['business_context'], context.read_text())
        self.assertEqual(os.stat(output / 'data.json').st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            write_report(self.store, output=output)
        self.assertNotIn('api_key', (output / 'data.json').read_text())
        self.assertIn('sales-agent.md', (output / 'playbook.prompt.md').read_text())

    def test_cli_report_and_preset_work_without_credentials(self):
        env = dict(os.environ)
        env.pop('TYPESAFE_API_KEY', None)
        command = [sys.executable, '-m', 'conversation_intelligence', '--db', str(self.root / 'cli.db')]
        subprocess.run(command + ['labels', '--preset', 'sales'], env=env, capture_output=True, check=True)
        completed = subprocess.run(command + ['report', 'all', '--out', str(self.root / 'cli-report'), '--samples', '0'], env=env, capture_output=True, text=True, check=True)
        self.assertIn('No API request', completed.stdout)
        packet = json.loads((self.root / 'cli-report/data.json').read_text())
        self.assertEqual(len(packet['labels']), 24)
        self.assertEqual(packet['scope']['completed'], 0)


if __name__ == '__main__':
    unittest.main()
