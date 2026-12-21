# Sales Intelligence Engine

A terminal-first tool for turning sales call transcripts into searchable labels and aggregate insights using the Jev API. Import calls, classify once, and explore the saved results. An optional local browser viewer is included.

Questions such as "what are the main pain points?" are answered by counting stored labels. Exploring results does not send the transcripts to a model again.

## Start

Python 3.10+ on macOS or Linux. No local model installation is needed.

```sh
git clone https://github.com/marcvrn/sales-intelligence-engine.git
cd sales-intelligence-engine

python3 -m venv .venv
source .venv/bin/activate
pip install .

conversations key
conversations import /path/to/transcripts
conversations classify --limit 10
conversations insights --group "Pain points"
```

`key` prompts without echoing your secret. Get a key from the [TypeSafe console](https://console.typesafe.ai/keys). Alternatively, supply `TYPESAFE_API_KEY` through your environment. The backend sends transcript text to the Jev API when you run `classify`; it does not send audio or recording URLs from call metadata.

The default workspace is `~/.local-conversations/workspace.db`. Set `CONVERSATIONS_DB` or use the global `--db PATH` option for another workspace. Your API key is stored beside the database with owner-only permissions and is never included in results.

## Try the included examples

The examples and test fixtures are synthetic. No real calls, account credentials, or analysis outputs are included.

```sh
# Keep the demo separate from your real calls.
conversations --db private/demo.db import examples/calls.json
conversations --db private/demo.db stats

# These two commands require a Jev key and API credits.
conversations --db private/demo.db key
conversations --db private/demo.db classify --limit 2
conversations --db private/demo.db insights
```

Importing and inspecting pending calls work without a key. Classification sends transcript text to Jev and uses your account's credits.

## What gets labeled?

| Group | Starter labels |
| --- | --- |
| Pain points | Not enough customers, Poor visibility, Manual work, Lack of time, High costs, Unsatisfactory tools |
| Objections | Price or budget, Bad timing, Trust or proof, Not a fit, Switching effort |
| Buying signals | Interested, Follow-up agreed, Declined |
| Requests | Demo or more information, Specific capability |

Every label receives `present`, `absent` (explicitly contradicted), `not_discussed`, or `uncertain`, plus model-reported confidence. Several labels can apply to one call. Definitions tell Jev to distinguish the prospect's statements from a salesperson's pitch.

Illustrative output, not a measured result:

```text
Label               Result          Confidence
Manual work         present         92%
Price or budget     present         86%
Switching effort    uncertain       58%
Poor visibility     not_discussed   93%
```

## Explore calls

```sh
conversations stats
conversations labels
conversations calls --label pain_customers
conversations calls --label objection_price --value uncertain
conversations calls --status failed
conversations calls --search "spreadsheet"
conversations show CALL_ID
conversations show CALL_ID --transcript
conversations insights --group "Objections"
mkdir -p private/outputs
conversations insights --json > private/outputs/insights.json
```

`calls` returns 40 calls per page; use `--page 1` for the next page. Add `--json` to `calls`, `show`, `stats`, `labels`, or `insights` for scripting. Call IDs are source IDs or filenames. If two accounts have the same source ID, use the internal `id` from `calls --json`.

Insights count calls, not mentions. One call can carry several labels, so percentages can sum to more than 100%. The denominator is the number of classified calls for the current label definitions; pending and failed calls are shown separately.

## Add more calls or retry errors

```sh
conversations import /path/to/new/transcripts
conversations classify
conversations classify --retry
conversations classify --call-id CALL_ID --retry
```

Unchanged imports and completed classifications are cached. `classify` processes pending calls; `--retry` processes failures. `--limit 10` caps either run at ten attempts. Ctrl+C stops after the in-flight request. Completed results remain saved. After a crash, interrupted calls become retryable when you start classification again.

Supported files are TXT, JSON, JSONL, VTT, and SRT. Audio files must be transcribed first. A folder may include subfolders. When a text file and JSON file have the same stem, the structured JSON is preferred to avoid duplicate calls. Use stable filenames for plain-text transcripts.

Aircall transcript exports with `call_id`, `kind`, and `text` or `turns` work directly. Generic JSON records need an `id` and `text` or `segments`. A JSON file can also contain an array of records. JSONL has one record per line. Optional fields include `title`, `rep`, `source`, `date`, and `language`. Files are limited to 20 MB each.

## Customize the questions

The starter set covers pain points, objections, buying signals, and requests. Each label is checked independently, so a call can match multiple pains or objections.

```sh
mkdir -p private
conversations labels --json > private/labels.json
# Edit the label names and definitions in private/labels.json.
conversations labels --load private/labels.json
conversations classify
```

For a smaller example configuration, see [examples/labels.json](examples/labels.json). Copy it to `private/labels.json`, adapt it to your business, and load it using the command above. You can define pains, objections, salesperson behaviors, or other questions without changing the source code.

Each label has an `id`, `group`, `name`, and `definition`. Use up to 24 labels per set. Define the customer behavior or statement that should count, with exclusions where needed. Loading an unchanged set reuses results. Changing definitions makes calls pending for the new set. Previous results remain in the database.

Jev returns `present`, `absent`, `not_discussed`, or `uncertain` for each label. Low-confidence answers are displayed as uncertain. The initial confidence threshold of 0.65 is a conservative product default, not a measured accuracy guarantee. Review a small batch before classifying a large collection.

Long calls are classified in overlapping chunks. A clear occurrence in any chunk gives the call that label. Otherwise uncertainty takes precedence over explicit absence, which takes precedence over an undiscussed topic. This measures whether a theme appears anywhere in a call, not its final resolution.

## Configuration and private data

| Setting | How to configure it |
| --- | --- |
| Jev credentials | `conversations key` (hidden prompt), or `TYPESAFE_API_KEY` |
| Workspace database | `--db PATH`, then `CONVERSATIONS_DB`, then `~/.local-conversations/workspace.db` |
| Labels and business definitions | `conversations labels --load private/labels.json`; stored per workspace |
| Calls to process | `classify --limit N`, `--call-id ID`, or `--retry` |
| Browser port | `serve --port 8765` |

A saved workspace key takes precedence over `TYPESAFE_API_KEY`. The key file is `<database>.jev-key` and has owner-only permissions. Each database is a separate workspace; use separate databases for separate businesses or accounts.

The API model is pinned to `jev-1.16.0` for consistent results. The endpoint and model are implementation constants, not required user configuration. No Aircall credentials are required: this tool reads exported transcripts.

Optional shell setup:

```sh
cp .env.example .env
# Edit .env locally, then load it into your shell:
set -a
source .env
set +a
```

`.env` is not loaded automatically. Blank settings use the defaults. You can instead use `conversations key` and explicit `--db` flags without an environment file.

The default database lives outside this repository. For a self-contained local workspace, use this layout:

```text
sales-intelligence-engine/
├── conversation_intelligence/   # shareable application code
├── examples/                    # synthetic calls and sample labels
├── tests/                       # synthetic fixtures only
├── .env.example                 # blank configuration template
└── private/                     # entirely gitignored
    ├── transcripts/             # your inputs
    ├── labels.json              # your business-specific definitions
    ├── workspace.db             # imported calls and classification results
    ├── workspace.db.jev-key     # your saved API key
    └── outputs/                 # exported results
```

```sh
mkdir -p private/transcripts private/outputs
export CONVERSATIONS_DB="$PWD/private/workspace.db"
conversations import private/transcripts
```

The repository also ignores databases, key files, `.env` files, recordings, transcripts, logs, build files, and common output directories. Keep arbitrary private files under `private/`; a transcript with an unusual filename elsewhere is not guaranteed to match an ignore rule. Gitignore prevents normal staging, not intentional `git add -f`, and does not remove already committed files.

Only `classify` sends transcript text and label definitions to Jev. Speaker identifiers included in the transcript are also sent; this tool does not automatically redact them. Imports, filters, and aggregate queries run locally. The database and exports contain the original transcript text and should be treated as private. The optional viewer binds to localhost and has no multi-user authentication.

## Optional browser

```sh
conversations serve
```

Open http://127.0.0.1:8765 to upload files or folders, start classification, filter the call table, and view label-count charts. Key and label settings are also available there. The viewer binds to localhost and is intended for a single local workspace.

## Implementation and verification

The app uses Python's standard library and SQLite. Jev requests use the documented [System One API](https://docs.typesafe.ai/api/system-one) and [Choice format](https://docs.typesafe.ai/primitives/choice), pinned to `jev-1.16.0`. Tests exercise the HTTP request and response shapes using synthetic fixtures. Live API execution requires your own key.

```sh
pip install -e .
python -m unittest discover -s tests
```

Tests use temporary databases and mocked Jev responses; they require no API key or real calls. GitHub Actions runs the suite on Python 3.10 and 3.12. To contribute, use synthetic fixtures and inspect `git diff --cached` before committing. Never attach real transcripts, database files, or credentials to public issues.

Existing transcript imports and older local-analysis data are retained when upgrading. The terminal and browser use the new Jev label results; older local findings are not presented as Jev classifications.

This version does not fetch new calls directly from Aircall, transcribe audio, discover arbitrary new labels automatically, or provide a natural-language chatbot. Add a new question by defining its label, classify once, then query its saved results.

MIT license. Keep databases, transcript exports, and API keys out of a public repository.
