import http.client
import json
import os
import tempfile
import threading
import unittest
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from conversation_intelligence.labels import APIError, Classifier, Jev, LabelStore, MODEL, RULES, classify_call, parse_answers, transcript_chunks
from conversation_intelligence.label_web import make_server


def answers(labels, value='present'):
    return {label['id']: {'value': value, 'confidence': .95, 'probability': .97} for label in labels}


def response(labels):
    return {'model': MODEL, 'answers': {label['id']: {'type': 'choice', 'choice': 'present', 'confidence': .95,
            'probabilities': {'present': .97, 'absent': .01, 'not_discussed': .01, 'uncertain': .01}} for label in labels}}


class FakeJev:
    calls = 0
    def __init__(self, key):
        pass
    def classify(self, text, labels):
        self.calls += 1
        return answers(labels)


class LabelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'calls.db'
        self.store = LabelStore(self.path)
        self.store.upload('one.txt', 'We struggle to attract customers.')
        self.manager = Classifier(self.path, FakeJev)
        self.manager.save_key('synthetic-test-key')

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def run_job(self, retry=False):
        self.manager.start(retry)
        self.manager.thread.join(10)
        self.assertFalse(self.manager.progress['running'])

    def test_import_idempotence_and_revision_invalidation(self):
        self.run_job()
        self.assertEqual(self.store.stats()['completed'], 1)
        self.assertEqual(self.store.upload('one.txt', 'We struggle to attract customers.')['unchanged'], 1)
        self.assertEqual(self.store.stats()['completed'], 1)
        self.store.upload('one.txt', 'We now have enough customers.')
        self.assertEqual(self.store.stats()['pending'], 1)
        self.assertEqual(self.store.stats()['completed'], 0)
        self.assertTrue(all(row['present'] == 0 for row in self.store.insights()))

    def test_labels_change_only_current_aggregates(self):
        self.run_job()
        labels = self.store.labels()
        self.assertTrue(all(row['present'] == 1 for row in self.store.insights()))
        labels[0]['definition'] += ' New definition.'
        self.store.save_labels(labels)
        self.assertEqual(self.store.stats()['pending'], 1)
        self.assertTrue(all(row['present'] == 0 for row in self.store.insights()))

    def test_completed_calls_are_not_sent_twice(self):
        self.run_job()
        with self.assertRaises(ValueError):
            self.manager.start()
        self.store.upload('two.txt', 'The price is too high.')
        self.run_job()
        self.assertEqual(self.manager.progress['total'], 1)
        self.assertEqual(self.store.stats()['completed'], 2)

    def test_limit_target_and_interrupted_recovery(self):
        self.store.upload('two.txt', 'Another call')
        self.manager.start(limit=1, call_id='one.txt')
        self.manager.thread.join(10)
        self.assertEqual(len(self.store.detail('one.txt')['labels']), 16)
        self.assertEqual(self.store.detail('two.txt')['labels'], [])
        row = self.store.db.execute("SELECT id,input_hash FROM label_calls WHERE external_id='two.txt'").fetchone()
        with self.store.db:
            self.store.db.execute("INSERT INTO label_results VALUES(?,?,?,'running',NULL,?,0)", (row['id'], row['input_hash'], self.store.profile(), MODEL))
        self.manager.start(retry=True)
        self.manager.thread.join(10)
        self.assertEqual(self.store.stats()['completed'], 2)

    def test_terminal_queries_and_definition_export(self):
        self.run_job()
        def cli(*args):
            result = subprocess.run([sys.executable, '-m', 'conversation_intelligence', '--db', str(self.path), *args], capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout
        data = json.loads(cli('insights', '--group', 'Pain points', '--json'))
        self.assertEqual(data['classified_calls'], 1)
        self.assertTrue(all(label['group'] == 'Pain points' for label in data['labels']))
        self.assertEqual(json.loads(cli('calls', '--label', 'pain_customers', '--json'))['total'], 1)
        self.assertEqual(json.loads(cli('show', 'one.txt', '--json'))['external_id'], 'one.txt')
        self.assertEqual(len(json.loads(cli('labels', '--json'))), 16)
        self.assertIn('No pending calls match', cli('classify'))

    def test_folder_prefers_json_over_text_sidecar(self):
        folder = Path(self.temp.name) / 'import'
        folder.mkdir()
        (folder / 'paired.json').write_text(json.dumps({'id': 'paired', 'text': 'A call'}))
        (folder / 'paired.txt').write_text('A call')
        result = subprocess.run([sys.executable, '-m', 'conversation_intelligence', '--db', str(self.path), 'import', str(folder), '--json'], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['added_or_updated'], 1)
        self.assertEqual(self.store.stats()['total'], 2)

    def test_multi_asset_one_call(self):
        record = {'call_id': 123, 'kind': 'recording', 'text': 'First asset'}
        self.store.upload('call.json', json.dumps(record))
        record.update(kind='voicemail', text='Second asset')
        self.store.upload('call.json', json.dumps(record))
        self.assertEqual(self.store.stats()['total'], 2)
        call = self.store.calls(search='123')['items'][0]
        text = self.store.detail(call['id'])['transcript']
        self.assertIn('First asset', text)
        self.assertIn('Second asset', text)

    def test_failed_calls_retry_explicitly_without_fake_labels(self):
        class Fail(FakeJev):
            def classify(self, text, labels):
                raise APIError('Synthetic failure')
        self.manager.client_factory = Fail
        self.run_job()
        self.assertEqual(self.store.stats()['failed'], 1)
        self.assertTrue(all(row['present'] == 0 for row in self.store.insights()))
        self.manager.client_factory = FakeJev
        self.run_job(retry=True)
        self.assertEqual(self.store.stats()['completed'], 1)

    def test_fatal_auth_stops_batch(self):
        self.store.upload('two.txt', 'Another call')
        class Fail(FakeJev):
            def classify(self, text, labels):
                raise APIError('Invalid key', fatal=True)
        self.manager.client_factory = Fail
        self.run_job()
        self.assertEqual(self.store.stats()['failed'], 1)
        self.assertEqual(self.store.stats()['pending'], 1)

    def test_input_changed_during_request_not_published(self):
        store = self.store
        path = self.path
        class Changing(FakeJev):
            def classify(self, text, labels):
                other = LabelStore(path)
                try:
                    other.upload('one.txt', 'Updated during request')
                finally:
                    other.close()
                return answers(labels)
        self.manager.client_factory = Changing
        self.run_job()
        self.assertEqual(store.stats()['pending'], 1)
        self.assertTrue(all(row['present'] == 0 for row in store.insights()))

    def test_later_chunk_failure_publishes_no_partial_labels(self):
        self.store.upload('one.txt', 'long text ' * 1000)
        class Partial(FakeJev):
            calls = 0
            def classify(self, text, labels):
                self.calls += 1
                if self.calls > 1:
                    raise APIError('Second chunk failed')
                return answers(labels)
        self.manager.client_factory = Partial
        self.run_job()
        self.assertEqual(self.store.stats()['failed'], 1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM label_answers').fetchone()[0], 0)

    def test_filters_and_insights_use_saved_results(self):
        self.run_job()
        with patch.object(Jev, 'classify', side_effect=AssertionError('Should not call API')):
            self.assertEqual(self.store.calls(label='pain_customers', value='present')['total'], 1)
            self.assertEqual(self.store.calls(label='pain_customers', value='not_discussed')['total'], 0)
            self.assertEqual(self.store.insights()[0]['present'], 1)
            self.assertEqual(self.store.calls(search='%')['total'], 0)

    def test_response_validation_and_uncertainty(self):
        labels = self.store.labels()
        data = response(labels)
        data['answers'][labels[0]['id']]['confidence'] = .3
        self.assertEqual(parse_answers(data, labels)[labels[0]['id']]['value'], 'uncertain')
        del data['answers'][labels[1]['id']]
        with self.assertRaises(ValueError):
            parse_answers(data, labels)

    def test_chunking_covers_every_character(self):
        text = ''.join(chr(0x400 + index % 100) for index in range(15000))
        chunks = list(transcript_chunks(text))
        rebuilt = chunks[0] + ''.join(chunk[300:] for chunk in chunks[1:])
        self.assertEqual(rebuilt, text)

    def test_wire_request_and_auth_error_redaction(self):
        labels = self.store.labels()
        seen = []
        class Reply:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self): return json.dumps(response(labels)).encode()
        class Opener:
            def open(self, request, timeout):
                seen.append(request)
                return Reply()
        with patch('conversation_intelligence.labels.build_opener', return_value=Opener()):
            result = Jev('synthetic-secret').classify('Synthetic transcript', labels)
        request = seen[0]
        self.assertEqual(request.full_url, 'https://api.typesafe.ai/v1/systemone')
        self.assertEqual(request.get_header('Authorization'), 'Bearer synthetic-secret')
        self.assertEqual(json.loads(request.data)['questions']['pain_customers']['criteria'], RULES)
        self.assertEqual(len(result), len(labels))
        class Denied:
            def open(self, request, timeout):
                raise HTTPError(request.full_url, 401, 'synthetic-secret', {}, None)
        with patch('conversation_intelligence.labels.build_opener', return_value=Denied()):
            with self.assertRaises(APIError) as error:
                Jev('synthetic-secret').classify('Synthetic transcript', labels)
        self.assertTrue(error.exception.fatal)
        self.assertNotIn('synthetic-secret', str(error.exception))


class BrowserAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'data.db'
        self.manager = Classifier(self.path, FakeJev)
        self.server = make_server(self.path, 0, self.manager)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, route, data=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        body = json.dumps(data) if data is not None else None
        connection.request('POST' if data is not None else 'GET', route, body, {'Content-Type': 'application/json', **(headers or {})})
        response = connection.getresponse()
        payload = response.read()
        connection.close()
        return response.status, json.loads(payload)

    def test_upload_key_classify_filter_insights(self):
        self.assertFalse(self.request('/api/status')[1]['has_key'])
        self.assertEqual(self.request('/api/upload', {'name': 'demo.txt', 'text': 'Synthetic prospect needs more customers.'})[1]['added_or_updated'], 1)
        self.assertEqual(self.request('/api/key', {'key': 'synthetic-secret'})[0], 200)
        state = self.request('/api/status')[1]
        self.assertTrue(state['has_key'])
        self.assertNotIn('synthetic-secret', json.dumps(state))
        self.assertEqual(self.request('/api/classify', {})[0], 200)
        self.manager.thread.join(10)
        self.assertEqual(self.request('/api/calls?label=pain_customers')[1]['total'], 1)
        insights = self.request('/api/insights')[1]
        self.assertEqual(insights['stats']['completed'], 1)
        self.assertEqual(insights['labels'][0]['present'], 1)

    def test_local_boundary_and_invalid_upload(self):
        self.assertEqual(self.request('/api/status', headers={'Host': 'evil.example'})[0], 403)
        self.assertEqual(self.request('/api/key', {'key': 'synthetic-secret'}, {'Origin': 'https://evil.example'})[0], 403)
        self.assertEqual(self.request('/api/upload', {'name': 'recording.mp3', 'text': 'fake audio'})[0], 400)
        self.assertEqual(self.request('/api/classify', {})[0], 400)
        self.assertEqual(self.request('/api/labels', {'labels': []})[0], 400)
        self.assertEqual(self.request('/api/upload', {'name': 'metadata.json', 'text': '{"id": 1}'})[1]['invalid'], 1)


if __name__ == '__main__':
    unittest.main()
