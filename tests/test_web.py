import http.client
import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from conversation_intelligence.core import Store


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        database = Path(cls.temp.name) / 'data.db'
        store = Store(database)
        for i in range(32):
            store.ingest({'id': str(i), 'title': 'Call ' + str(i), 'rep': 'constructor',
                          'prospect': '123', 'segments': [{'speaker': 'A', 'text': '<script>alert(1)</script>'}]}, account='one' if i < 16 else 'two')
        cls.revision = store.rows()[0]['id']
        store.db.close()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            cls.port = sock.getsockname()[1]
        cls.process = subprocess.Popen([sys.executable, '-c', 'from conversation_intelligence.web import serve; import sys; serve(sys.argv[1],int(sys.argv[2]))', str(database), str(cls.port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                connection = http.client.HTTPConnection('127.0.0.1', cls.port, timeout=1)
                connection.request('GET', '/')
                response = connection.getresponse()
                response.read()
                connection.close()
                if response.status == 200:
                    return
            except OSError:
                time.sleep(.05)
        cls.process.terminate()
        raise RuntimeError('Test server did not start')

    @classmethod
    def tearDownClass(cls):
        cls.process.terminate()
        cls.process.wait(timeout=10)
        cls.temp.cleanup()

    def request(self, route, data=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=5)
        extra = {'Content-Type': 'application/json'}
        extra.update(headers or {})
        connection.request('POST' if data is not None else 'GET', route, body=data, headers=extra)
        response = connection.getresponse()
        body = response.read()
        status = response.status
        connection.close()
        return status, json.loads(body)

    def test_paginated_summaries_exclude_transcript(self):
        status, first = self.request('/api/conversations')
        self.assertEqual(status, 200)
        self.assertEqual(first['total'], 32)
        self.assertEqual(len(first['items']), 30)
        self.assertNotIn('body', first['items'][0])
        self.assertEqual(len(self.request('/api/conversations?page=1')[1]['items']), 2)

    def test_host_origin_and_malformed_input(self):
        for headers in ({'Host': 'evil.example'}, {'Origin': 'https://evil.example'}):
            self.assertEqual(self.request('/api/conversations', headers=headers)[0], 403)
        for data in ('{"run":{},"index":0,"decision":"accepted"}', '{"run":"x","index":Infinity,"decision":"accepted"}', '[]'):
            self.assertEqual(self.request('/api/review', data)[0], 400)

    def test_detail_and_invalid_queries(self):
        self.assertEqual(self.request('/api/detail?id=' + self.revision)[0], 200)
        self.assertEqual(self.request('/api/detail')[0], 400)
        self.assertEqual(self.request('/api/detail?id=missing')[0], 404)
        self.assertEqual(self.request('/api/conversations?page=bad')[0], 400)

    def test_account_scoped_prospects_and_prototype_named_rep(self):
        groups = self.request('/api/groups?view=Prospects')[1]
        self.assertEqual(len(groups), 2)
        self.assertEqual([g['calls'] for g in groups], [16, 16])
        coaching = self.request('/api/groups?view=Coaching')[1]
        self.assertEqual(len(coaching), 2)
        self.assertTrue(all(g['label'] == 'constructor' for g in coaching))

    def test_role_validation(self):
        for roles in ([], {'UNKNOWN': 'salesperson'}, {'not-a-speaker': 'salesperson'}):
            status, _ = self.request('/api/roles', json.dumps({'conversation': self.revision, 'roles': roles}))
            self.assertEqual(status, 400)


if __name__ == '__main__':
    unittest.main()
