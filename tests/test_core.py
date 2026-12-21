import tempfile
import unittest
from pathlib import Path
from conversation_intelligence.core import Store, analyze, validate
from conversation_intelligence.models import Ollama


class Model:
    identity = 'fixture'
    def generate(self, prompt):
        return {'observations': [{'kind':'pain','category':'manual_work','claim':'Manual work','segment_id':'0','quote':'Copying takes hours'}]}


class Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name)/'db')
        self.raw = {'id':'1','segments':[{'text':'Copying takes hours','speaker':'A'}]}
    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()
    def test_import_revision(self):
        self.assertTrue(self.store.ingest(self.raw))
        self.assertFalse(self.store.ingest(self.raw))
        analyze(self.store, Model())
        self.raw['segments'][0]['text']='Changed text'
        self.store.ingest(self.raw)
        self.assertIsNone(self.store.rows()[0]['run'])
        self.assertEqual(self.store.db.execute('select count(*) from revisions').fetchone()[0],2)
    def test_analyze_retry_and_skip(self):
        self.store.ingest(self.raw)
        self.assertEqual(analyze(self.store,Model())['completed'],1)
        self.assertEqual(analyze(self.store,Model())['skipped'],1)
        self.store.roles(self.store.rows()[0]['id'],{'A':'prospect'})
        self.assertEqual(analyze(self.store,Model())['completed'],1)
    def test_evidence_and_roles(self):
        pack={'kinds':{'coaching':['listening']}}
        out={'observations':[{'kind':'coaching','category':'listening','claim':'Listened','quote':'yes','segment_id':'0'}]}
        segments=[{'id':'0','text':'yes','speaker':'A'}]
        self.assertEqual(validate(out,segments,{},pack),[])
        out['observations'][0]['quote']='invented'
        with self.assertRaises(ValueError): validate(out,segments,{},pack)
    def test_roles_changed_during_analysis(self):
        self.store.ingest(self.raw)
        store=self.store
        class Changing(Model):
            def generate(self, prompt):
                store.roles(store.rows()[0]['id'], {'A':'prospect'})
                return super().generate(prompt)
        self.assertEqual(analyze(store,Changing())['failed'],1)
        self.assertEqual(analyze(store,Model())['completed'],1)

    def test_unknown_roles_and_revision_isolation(self):
        self.store.ingest(self.raw)
        first=self.store.rows()[0]['id']
        self.store.roles(first, {'A':'salesperson'})
        self.raw['segments'][0]['text']='A new recording'
        self.store.ingest(self.raw)
        self.assertEqual(self.store.rows()[0]['roles'],{})
        with self.assertRaises(ValueError): self.store.roles(self.store.rows()[0]['id'], {'UNKNOWN':'salesperson'})

    def test_review_immutable_on_failure_retry(self):
        self.store.ingest(self.raw)
        analyze(self.store,Model())
        first=self.store.rows()[0]['run']['id']
        self.store.review(first,0,'accepted')
        self.store.roles(self.store.rows()[0]['id'], {'A':'prospect'})
        analyze(self.store,Model())
        self.assertNotEqual(first,self.store.rows()[0]['run']['id'])
        self.assertEqual(self.store.rows()[0]['run']['observations'][0]['review'],'unreviewed')

    def test_local_boundary(self):
        for url in ['https://example.com','http://localhost:123','http://127.0.0.1@evil.com','http://127.0.0.1/path']:
            with self.assertRaises(ValueError): Ollama('model',url)
        with self.assertRaises(ValueError): Ollama('example-cloud','http://127.0.0.1:11434')

if __name__=='__main__': unittest.main()
