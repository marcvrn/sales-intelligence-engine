import json
import tempfile
import unittest
from pathlib import Path

from conversation_intelligence.core import Store, analyze, chunks, validate


class Model:
    identity = 'fixture-a'

    def generate(self, prompt):
        return {'observations': [{'kind': 'pain', 'category': 'manual_work',
                                 'claim': 'Manual entry', 'segment_id': '0', 'quote': 'Manual entry'}]}


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.directory.name) / 'data.db')
        self.store.ingest({'id': 'first', 'segments': [{'text': 'Manual entry', 'speaker': 'A'}]})

    def tearDown(self):
        self.store.db.close()
        self.directory.cleanup()

    def test_partial_invalid_results_are_not_published(self):
        class Invalid(Model):
            def generate(self, prompt):
                result = super().generate(prompt)
                result['observations'].append({**result['observations'][0], 'quote': 'Invented'})
                return result
        self.assertEqual(analyze(self.store, Invalid())['failed'], 1)
        self.assertEqual(self.store.rows()[0]['run']['observations'], [])
        self.assertEqual(analyze(self.store, Model())['completed'], 1)

    def test_bad_revision_does_not_run_other_calls(self):
        for revision in ('', 'missing'):
            with self.assertRaises(ValueError):
                analyze(self.store, Model(), revision=revision)
        self.assertIsNone(self.store.rows()[0]['run'])

    def test_one_bounded_evidence_correction(self):
        class Correcting(Model):
            calls = 0
            def generate(self, prompt):
                self.calls += 1
                result = super().generate(prompt)
                if self.calls == 1:
                    result['observations'][0]['quote'] = 'Does not exist'
                return result
        model = Correcting()
        self.assertEqual(analyze(self.store, model)['completed'], 1)
        self.assertEqual(model.calls, 2)
        self.assertEqual(self.store.rows()[0]['run']['observations'][0]['quote'], 'Manual entry')

    def test_failure_does_not_starve_pending(self):
        class Fail(Model):
            def generate(self, prompt):
                raise ValueError('fixture failure')
        analyze(self.store, Fail())
        self.store.ingest({'id': 'second', 'segments': [{'text': 'Manual entry'}]})
        self.assertEqual(analyze(self.store, Model())['completed'], 1)
        rows = {r['metadata']['external_id']: r for r in self.store.rows()}
        self.assertEqual(rows['second']['run']['status'], 'completed')

    def test_failed_alternative_preserves_history_and_switch_back(self):
        analyze(self.store, Model())
        original = self.store.rows()[0]['run']['id']
        class Alternative(Model):
            identity = 'fixture-b'
            def generate(self, prompt):
                raise ValueError('failure')
        analyze(self.store, Alternative())
        row = self.store.rows()[0]
        self.assertEqual(row['run']['status'], 'failed')
        self.assertIn(original, [r['id'] for r in self.store.history(row['id'])])
        self.assertEqual(analyze(self.store, Model())['skipped'], 1)
        self.assertEqual(self.store.rows()[0]['run']['id'], original)

    def test_revision_changed_during_analysis_cannot_publish(self):
        store = self.store
        class Changing(Model):
            def generate(self, prompt):
                store.ingest({'id': 'first', 'segments': [{'text': 'Revised transcript'}]})
                return super().generate(prompt)
        self.assertEqual(analyze(store, Changing())['failed'], 1)
        self.assertIsNone(store.rows()[0]['run'])

    def test_review_identity_survives_noop_role_save(self):
        analyze(self.store, Model())
        row = self.store.rows()[0]
        self.store.review(row['run']['id'], 0, 'accepted')
        self.store.roles(row['id'], {})
        self.assertEqual(analyze(self.store, Model())['skipped'], 1)
        self.assertEqual(self.store.rows()[0]['run']['observations'][0]['review'], 'accepted')

    def test_reject_malformed_speakers_and_timestamps(self):
        for speaker in ({}, [], 2):
            with self.assertRaises(ValueError):
                self.store.ingest({'id': 'bad', 'segments': [{'text': 'words', 'speaker': speaker}]})
        for start in (-1, float('nan'), float('inf'), 'yesterday'):
            with self.assertRaises(ValueError):
                self.store.ingest({'id': 'bad', 'segments': [{'text': 'words', 'start': start}]})

    def test_chunk_coverage_and_adjacent_context(self):
        segments = [{'id': '0', 'speaker': 'A', 'text': 'abcdefgh'},
                    {'id': '1', 'speaker': 'B', 'text': '12345678901234567890'}]
        groups = list(chunks(segments, size=10))
        covered = {s['id']: set() for s in segments}
        for group in groups:
            for part in group:
                covered[part['id']].update(range(part['offset'], part['offset'] + len(part['text'])))
        for segment in segments:
            self.assertEqual(covered[segment['id']], set(range(len(segment['text']))))
        self.assertTrue(any(len({s['id'] for s in group}) == 2 for group in groups))

    def test_quality_flags_and_nonfinite_dates(self):
        for value in ('warning', [1], {'warning': True}):
            with self.assertRaises(ValueError):
                self.store.ingest({'id': 'bad', 'quality_flags': value, 'text': 'words'})
        for value in (float('nan'), float('inf')):
            with self.assertRaises(ValueError):
                self.store.ingest({'id': 'bad', 'date': value, 'text': 'words'})
        self.store.ingest({'id': 'null-flags', 'quality_flags': None, 'text': 'words'})
        self.assertEqual(self.store.rows()[0]['body']['quality_flags'], [])

    def test_salesperson_commitment_is_retained_with_actor(self):
        output = {'observations': [{'kind': 'commitment', 'category': 'next_step',
                  'claim': 'Rep promises a proposal', 'segment_id': '0', 'quote': 'I will send the proposal Friday.'}]}
        segments = [{'id': '0', 'speaker': 'A', 'text': output['observations'][0]['quote']}]
        result = validate(output, segments, {'A': 'salesperson'}, {'kinds': {'commitment': ['next_step']}})
        self.assertEqual(result[0]['attribution'], 'salesperson')

    def test_exact_quote_resolves_wrong_segment_without_inventing_attribution(self):
        output = {'observations': [{'kind': 'pain', 'category': 'manual_work', 'claim': 'Manual entry', 'segment_id': '0', 'quote': 'Manual entry'}]}
        segments = [{'id': '0', 'speaker': 'A', 'text': 'A question'}, {'id': '1', 'speaker': 'B', 'text': 'Manual entry'}]
        pack = {'kinds': {'pain': ['manual_work']}}
        result = validate(output, segments, {'A': 'salesperson', 'B': 'prospect'}, pack)
        self.assertEqual(result[0]['segment_id'], '1')
        self.assertEqual(result[0]['attribution'], 'prospect')
        self.assertEqual(result[0]['evidence_resolution'], 'unique_exact_quote')
        segments.append({'id': '2', 'speaker': 'C', 'text': 'Manual entry'})
        with self.assertRaises(ValueError):
            validate(output, segments, {}, pack)

    def test_multisegment_failure_preserves_immutable_reviews(self):
        analyze(self.store, Model())
        first = self.store.rows()[0]
        self.store.review(first['run']['id'], 0, 'accepted')
        self.store.roles(first['id'], {'A': 'prospect'})
        analyze(self.store, Model())
        history = self.store.history(first['id'])
        self.assertEqual(history[0]['observations'][0]['review'], 'unreviewed')
        self.assertEqual(history[1]['observations'][0]['review'], 'accepted')


if __name__ == '__main__':
    unittest.main()
