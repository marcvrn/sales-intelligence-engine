import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from conversation_intelligence.executive import prepare_executive, render_executive


PDF_AVAILABLE = importlib.util.find_spec('reportlab') is not None


class ExecutiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'reports'
        self.source.mkdir()
        (self.source / 'prospects.md').write_text('# Research\n\nSupported finding. [label:pain_time]\n')

    def workspace(self):
        directory, names = prepare_executive(self.source)
        self.assertEqual(names, ['prospects'])
        return directory

    def brief(self, directory, text='# Prospect priorities\n\n## Takeaway\n\nMake the next action useful.\n'):
        (directory / 'prospects.executive.md').write_text(text)

    def test_prepare_snapshots_only_finished_reports_and_preserves_existing_work(self):
        (self.source / 'data.json').write_text('PRIVATE RAW EVIDENCE')
        directory = self.workspace()
        self.assertEqual((directory / 'sources/prospects.md').read_text(), (self.source / 'prospects.md').read_text())
        self.assertFalse((directory / 'data.json').exists())
        self.assertEqual((directory / 'sources/prospects.md').stat().st_mode & 0o777, 0o600)
        with self.assertRaisesRegex(ValueError, 'already exists'):
            prepare_executive(self.source)

    def test_prompt_files_do_not_count_as_finished_reports(self):
        (self.source / 'prospects.md').rename(self.source / 'prospects.prompt.md')
        with self.assertRaisesRegex(ValueError, 'No finished reports'):
            prepare_executive(self.source)

    def test_export_requires_written_brief_without_partial_pdf_directory(self):
        directory = self.workspace()
        with self.assertRaisesRegex(ValueError, 'Missing prospects.executive.md'):
            render_executive(directory)
        self.assertFalse((directory / 'pdf').exists())

    def test_changed_source_snapshot_is_rejected(self):
        directory = self.workspace()
        self.brief(directory)
        (directory / 'sources/prospects.md').write_text('Changed conclusion')
        with self.assertRaisesRegex(ValueError, 'source snapshot changed'):
            render_executive(directory)

    def test_rejects_internal_references_and_contacts_before_export(self):
        directory = self.workspace()
        for content in ['See data.json', '[evidence:E01]', 'Call ID: 12345', 'person@example.com', '[source](../evidence.md)', '| table |']:
            with self.subTest(content=content):
                self.brief(directory, '# Brief\n\n' + content)
                with self.assertRaises(ValueError):
                    render_executive(directory)
                self.assertFalse((directory / 'pdf').exists())

    def test_manifest_cannot_select_arbitrary_paths(self):
        directory = self.workspace()
        manifest = json.loads((directory / 'manifest.json').read_text())
        manifest['documents'] = {'../../private': {}}
        (directory / 'manifest.json').write_text(json.dumps(manifest))
        with self.assertRaisesRegex(ValueError, 'Invalid executive'):
            render_executive(directory)

    def test_cli_preparation_does_not_open_database(self):
        db = self.root / 'must-not-exist.db'
        result = subprocess.run([sys.executable, '-m', 'conversation_intelligence', '--db', str(db),
                                 'executive', 'prepare', str(self.source)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(db.exists())

    @unittest.skipUnless(PDF_AVAILABLE, 'Install the pdf extra to test PDF export')
    def test_pdf_output_is_separate_and_existing_export_is_preserved(self):
        directory = self.workspace()
        self.brief(directory, '# Prospect priorities\n\n**Keep discovery specific.**\n\n<!-- pagebreak -->\n\n## Actions\n\n- Agree the next step.\n')
        output, pages = render_executive(directory, brand='Example Company')
        self.assertEqual(pages, {'prospects.pdf': 2})
        self.assertEqual([p.name for p in output.iterdir()], ['prospects.pdf'])
        pdf = (output / 'prospects.pdf').read_bytes()
        self.assertTrue(pdf.startswith(b'%PDF-'))
        with self.assertRaisesRegex(ValueError, 'already exists'):
            render_executive(directory)
        self.assertEqual((output / 'prospects.pdf').read_bytes(), pdf)

    @unittest.skipUnless(PDF_AVAILABLE, 'Install the pdf extra to test PDF export')
    def test_short_but_vertically_overlong_brief_does_not_export(self):
        directory = self.workspace()
        self.brief(directory, '# Brief\n\n' + '\n\n'.join('## A heading\n\nA finding.' for _ in range(50)))
        with self.assertRaisesRegex(ValueError, 'two-page'):
            render_executive(directory)
        self.assertFalse((directory / 'pdf').exists())
