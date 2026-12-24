import hashlib
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

KINDS = ('prospects', 'opportunities', 'playbook', 'sales-agent')


def _digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _write(path, text):
    with path.open('x', encoding='utf-8') as stream:
        stream.write(text)
    path.chmod(0o600)


def _read(path):
    if path.stat().st_size > 1_000_000:
        raise ValueError(f'{path.name} exceeds the 1 MB document limit.')
    text = path.read_text(encoding='utf-8')
    if not text.strip():
        raise ValueError(f'{path.name} is empty. Finish the document before exporting.')
    return text


def prepare_executive(directory, output=None):
    source = Path(directory).expanduser().resolve()
    documents = {kind: _read(source / (kind + '.md')) for kind in KINDS if (source / (kind + '.md')).is_file()}
    if not documents:
        raise ValueError('No finished reports found. Write prospects.md, opportunities.md, playbook.md or sales-agent.md first; prompt files are not reports.')
    output = Path(output).expanduser().resolve() if output else source / 'executive'
    if output.exists():
        raise ValueError('Executive workspace already exists. Choose a new --out directory to preserve previous briefs.')
    output.mkdir(parents=True, mode=0o700)
    (output / 'sources').mkdir(mode=0o700)
    manifest = {'schema_version': 1, 'created_at': datetime.now(timezone.utc).isoformat(),
                'source_directory': str(source), 'documents': {kind: {'sha256': _digest(text)} for kind, text in documents.items()}}
    for kind, text in documents.items():
        _write(output / 'sources' / (kind + '.md'), text)
    _write(output / 'manifest.json', json.dumps(manifest, indent=2) + '\n')
    _write(output / 'executive.prompt.md', (Path(__file__).with_name('prompts') / 'executive.md').read_text())
    _write(output / 'START_HERE.md', '''# Create shareable executive briefs

This workspace contains private source reports. Keep it outside public version control.

1. Ask your agent: “Read executive.prompt.md and manifest.json here. Use the finished reports in sources/ to write each requested executive brief. Do not upload data to another service or fetch the original calls.”
2. Review the briefs for accurate conclusions, useful actions and removal of prospect details. Preparation does not automatically invoke a model. A hosted agent sees the source reports you give it.
3. From this directory, run:

```sh
conversations executive render .
# Optional branding and a new export revision:
conversations executive render . --brand "Your organization" --out pdf-v2
```

Install PDF support once with `pip install '.[pdf]'` from the source repository (or `pip install 'local-conversation-intelligence[pdf]'` if using a published package).

The renderer accepts short Markdown briefs, limits each PDF to two pages, and rejects technical references or unsupported layout markup. It does not summarize or fact-check the text. If a brief overflows, shorten it and rerun. Existing exports are never overwritten: choose a new --out for a revision.

Share only the files in pdf/. The private sources and manifest retain the audit trail without printing it in the PDFs. Review the PDFs visually before sharing; automated checks are not complete personal-information detection.
''')
    return output, list(documents)


def _validate_brief(text, name):
    if not re.match(r'^# [^\n]+', text.strip()):
        raise ValueError(f'{name}: start with a single # title.')
    if len(re.findall(r'^# ', text, re.M)) != 1:
        raise ValueError(f'{name}: use one title and ##/### section headings.')
    technical = r'\[(?:evidence|label|comparison):|\b[\w.-]+\.(?:json|jsonl|db)\b|(?:/Users/|/home/)|\bcall[ _-]?id\b'
    if re.search(technical, text, re.I) or re.search(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', text):
        raise ValueError(f'{name}: remove technical references, local paths and email addresses from the shareable brief.')
    if re.search(r'\]\(|https?://|```|^\s*\||^\s*>|^####', text, re.M):
        raise ValueError(f'{name}: use paragraphs, headings and simple bullets; links, code, tables and blockquotes are not supported.')
    if text.count('<!-- pagebreak -->') > 1:
        raise ValueError(f'{name}: at most one explicit page break is allowed.')
    if len(text.split()) > 850:
        raise ValueError(f'{name}: shorten the executive brief to approximately 450–650 words (850 maximum).')


def _pdf(text, brand, date):
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_LEFT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, PageBreak
    except ImportError as error:
        raise ValueError("PDF support is not installed. From the repository run: pip install '.[pdf]'") from error

    styles = {
        'title': ParagraphStyle('title', fontName='Helvetica-Bold', fontSize=25, leading=29, textColor=colors.HexColor('#163347'), spaceAfter=18),
        'h2': ParagraphStyle('h2', fontName='Helvetica-Bold', fontSize=13, leading=17, textColor=colors.HexColor('#163347'), spaceBefore=13, spaceAfter=7, keepWithNext=True),
        'h3': ParagraphStyle('h3', fontName='Helvetica-Bold', fontSize=11, leading=15, spaceBefore=9, spaceAfter=5, keepWithNext=True),
        'body': ParagraphStyle('body', fontName='Helvetica', fontSize=10.5, leading=15, spaceAfter=9, alignment=TA_LEFT),
        'bullet': ParagraphStyle('bullet', fontName='Helvetica', fontSize=10.5, leading=15, spaceAfter=7, leftIndent=12, firstLineIndent=0, bulletIndent=0),
    }

    def inline(value):
        safe = escape(value)
        return re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', safe)

    story, paragraph = [], []

    def flush():
        if paragraph:
            story.append(Paragraph(inline(' '.join(paragraph)), styles['body']))
            paragraph.clear()

    title = text.strip().splitlines()[0][2:]
    for line in text.strip().splitlines():
        stripped = line.strip()
        if not stripped:
            flush()
        elif stripped == '<!-- pagebreak -->':
            flush()
            story.append(PageBreak())
        elif re.match(r'^#{1,3} ', stripped):
            flush()
            hashes, content = stripped.split(' ', 1)
            style = {'#':'title', '##':'h2', '###':'h3'}[hashes]
            story.append(Paragraph(inline(content), styles[style]))
        elif re.match(r'^(?:[-*]|\d+\.) ', stripped):
            flush()
            marker, content = stripped.split(' ', 1)
            story.append(Paragraph(inline(content), styles['bullet'], bulletText='•' if marker in ('-', '*') else marker))
        else:
            paragraph.append(stripped)
    flush()
    story.append(Spacer(1, 2))
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=48, leftMargin=48, topMargin=46, bottomMargin=48,
                            title=title, author=brand, subject='Executive sales brief')
    page_count = 0

    def footer(canvas, document):
        nonlocal page_count
        page_count = max(page_count, document.page)
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor('#D6E0E5'))
        canvas.line(48, 36, A4[0]-48, 36)
        canvas.setFont('Helvetica', 8)
        canvas.setFillColor(colors.HexColor('#536774'))
        canvas.drawString(48, 23, brand)
        canvas.drawRightString(A4[0]-48, 23, f'{date}  |  {document.page}')
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    if page_count > 2:
        raise ValueError(f'Brief "{title}" needs {page_count} pages. Shorten it to fit the two-page executive format, then rerun.')
    return buffer.getvalue(), page_count


def render_executive(directory, output=None, brand='Sales Intelligence Engine'):
    directory = Path(directory).expanduser().resolve()
    output = Path(output).expanduser().resolve() if output else directory / 'pdf'
    if output.exists():
        raise ValueError('PDF directory already exists. Choose a new --out directory to preserve previous exports.')
    if not brand.strip() or len(brand) > 60 or any(not c.isprintable() for c in brand):
        raise ValueError('Brand must contain 1–60 printable characters.')
    try:
        manifest = json.loads(_read(directory / 'manifest.json'))
        documents = manifest['documents']
        if manifest['schema_version'] != 1 or not isinstance(documents, dict) or not documents or set(documents)-set(KINDS):
            raise ValueError('Invalid executive workspace manifest.')
    except (KeyError, TypeError) as error:
        raise ValueError('Invalid executive workspace manifest.') from error
    rendered, counts = {}, {}
    date = datetime.now(timezone.utc).date().isoformat()
    for kind, metadata in documents.items():
        if not isinstance(metadata, dict) or _digest(_read(directory / 'sources' / (kind+'.md'))) != metadata.get('sha256'):
            raise ValueError(f'{kind}: source snapshot changed. Prepare a new workspace from the updated reports.')
        name = kind + '.executive.md'
        path = directory / name
        if not path.is_file():
            raise ValueError(f'Missing {name}. Read executive.prompt.md and write the brief before rendering.')
        text = _read(path)
        _validate_brief(text, name)
        content, pages = _pdf(text, brand, date)
        filename = kind + '.pdf'
        rendered[filename] = content
        counts[filename] = pages
    output.mkdir(parents=True, mode=0o700)
    for name, content in rendered.items():
        path = output / name
        with path.open('xb') as stream:
            stream.write(content)
        path.chmod(0o600)
    return output, counts
