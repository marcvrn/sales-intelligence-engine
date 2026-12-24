# Command and configuration reference

## Workspace and credentials

Each SQLite workspace stores its own calls, label definitions, and classification results. Select a separate workspace for each organization or call account.

| Setting | Selection order or command |
| --- | --- |
| Workspace database | Global `--db PATH`, then `CONVERSATIONS_DB`, then `~/.local-conversations/workspace.db` |
| Jev key | Saved `<database>.jev-key`, then `TYPESAFE_API_KEY` |
| Save or replace a key | `conversations key` |
| Built-in labels | `conversations labels --preset sales` or `--preset starter` |
| Custom labels | `conversations labels --load private/labels.json` |
| PDF footer | `conversations executive render DIRECTORY --brand "Your company"` |
| Optional viewer port | `conversations serve --port 8765` |

The global database option goes before the command:

```sh
conversations --db private/team-a/workspace.db stats
conversations --db private/team-b/workspace.db stats
```

Saved keys have owner-only permissions. They are never returned in query results. A saved key takes precedence over an environment key. Replace it with `conversations key` when changing credentials.

The application does not load `.env` automatically. Optional shell setup:

```sh
cp .env.example .env
# Edit .env locally, then load it into the current shell.
set -a
source .env
set +a
```

Blank settings use defaults. Relative database paths resolve from your current directory. An absolute `CONVERSATIONS_DB` path avoids selecting a different workspace after changing directories.

The Jev model is pinned to `jev-1.16.0`. The endpoint and model are implementation constants, not runtime settings. No Aircall key is needed for importing exported transcripts.

## Labels and interpretation

The default starter preset has 16 labels across Pain points, Objections, Buying signals, and Requests. The sales preset has 24 labels and adds purchase commitment, valued propositions, and sales behaviors for the report workflow.

Every label receives one of four values:

| Value | Meaning |
| --- | --- |
| `present` | The transcript clearly supports the label |
| `absent` | The topic is discussed and explicitly contradicted |
| `not_discussed` | The transcript does not address the topic |
| `uncertain` | Evidence, attribution, or transcription is too ambiguous |

Several labels can apply to one call. Model confidence is not a verified accuracy score. Answers below the product's confidence threshold are displayed as uncertain.

Long transcripts are classified in overlapping chunks. A clear occurrence in any chunk gives the call that label. Otherwise, uncertainty takes precedence over explicit absence, then an undiscussed topic. Labels describe whether a theme appears anywhere in a call, not its final resolution.

Insights count calls, not mentions or unique prospects. Percentages can sum to more than 100%. Their denominator includes completed classifications for the current transcript versions and label definitions. Pending and failed calls are shown separately.

## Customize labels

Export the current definitions before editing:

```sh
mkdir -p private
conversations labels --json > private/labels.json
# Edit private/labels.json before loading it.
conversations labels --load private/labels.json
conversations classify --limit 10
```

Each label has exactly these fields:

```json
{
  "id": "pain_manual",
  "group": "Pain points",
  "name": "Manual work",
  "definition": "The prospect describes repetitive manual data entry as a problem. A salesperson describing a hypothetical problem is not enough."
}
```

The file contains an array of 1 to 24 labels. IDs start with a letter and contain only letters, digits, and underscores. IDs are unique. Maximum field lengths are 60 characters for `id` and `group`, 80 for `name`, and 400 for `definition`.

Define the actual statement or behavior that counts, including exclusions. [examples/labels.json](../examples/labels.json) is a small synthetic example, not the complete sales preset. Loading a preset or custom file replaces the active set rather than adding labels to it.

Unchanged definitions reuse saved results. Changed definitions make calls pending for the new set. Previous results remain in the database but are not mixed with the new set. Changing report prompts alone cannot recover a question the labels never measured.

## Query saved results

```sh
conversations stats
conversations labels
conversations calls --label pain_customers
conversations calls --label objection_price --value uncertain
conversations calls --status failed
conversations calls --search "spreadsheet"
conversations calls --page 1
conversations show CALL_ID
conversations show CALL_ID --transcript
conversations insights --group "Objections"
mkdir -p private/outputs
conversations insights --json > private/outputs/insights.json
```

`calls` returns 40 calls per page. Pages start at zero. Add `--json` to `calls`, `show`, `stats`, `labels`, or `insights` for scripting. If a source ID is ambiguous, use the internal `id` from `calls --json`.

Queries use local saved results and make no classification requests. They do not perform arbitrary natural-language analysis over unmeasured topics.

## Import, classify, and retry

```sh
conversations import private/transcripts
conversations classify --limit 10
conversations classify
conversations classify --retry
conversations classify --call-id CALL_ID --retry
```

`classify` processes pending calls. `--retry` processes failures. `--limit` caps the number of attempted calls, not successful calls or API requests. A long call can require multiple requests.

Ctrl+C stops after the in-flight request. Completed results remain saved. After a crash, interrupted calls become retryable when classification starts again. Reimporting unchanged content does not require classification again.

## Detailed reports

```sh
conversations report all --out private/reports/review-01
conversations report playbook --rep "Example Rep" --samples 20 --out private/reports/rep-review-01
conversations report all --context private/report-context.md --out private/reports/context-review-01
```

`report` prepares inputs; an agent or person writes the narratives. It makes no API requests. Every output directory must be new.

| File | Contents |
| --- | --- |
| `summary.md` | Computed label counts and coverage |
| `data.json` | Frozen counts, same-call comparisons, and bounded transcript excerpts |
| `*.prompt.md` | Instructions for the selected writing tasks |
| `START_HERE.md` | Steps for generating and reviewing the reports |

The default sample contains at most 12 excerpts of 6,000 characters each. Use `--samples 0` for counts only or up to `--samples 30` for evidence. Samples favor label coverage and include some counterexamples. They are not random or comprehensive.

`--rep` matches the exact representative metadata. Without it, reports include the whole workspace. An individual playbook requires attributable examples from that person. Missing speaker attribution limits what can be learned about a salesperson.

The optional context file is limited to 12,000 characters. Copy [examples/report-context.md](../examples/report-context.md) into your private workspace and describe your business. Context explains the offer; it does not establish that prospects value it.

Use repeated `--outcome-label LABEL_ID` flags to select 1 to 6 custom comparison signals. These replace the default signals. Comparisons show same-call co-occurrence, not causation or a before-and-after sequence. Interest and follow-up are not verified purchases.

The writing rules live in [system.md](../conversation_intelligence/prompts/system.md), [prospects.md](../conversation_intelligence/prompts/prospects.md), [opportunities.md](../conversation_intelligence/prompts/opportunities.md), and [playbook.md](../conversation_intelligence/prompts/playbook.md).

## Executive PDFs

```sh
conversations executive prepare private/reports/review-01
# Write the executive briefs using the generated instructions.
conversations executive render private/reports/review-01/executive
conversations executive render private/reports/review-01/executive --brand "Your company" --out private/reports/review-01/executive/pdf-v2
```

Preparation snapshots the available finished `prospects.md`, `opportunities.md`, `playbook.md`, and `sales-agent.md` documents. Prompt files alone do not count as finished reports. The source documents and manifest remain private.

An agent or person writes each `*.executive.md` brief. The renderer does not summarize or fact-check the text. A hosted agent receives the source material you give it. The [executive prompt](../conversation_intelligence/prompts/executive.md) defines the audience and editorial rules.

The PDF renderer accepts one title, section headings, paragraphs, bold text, and simple bullets. A standalone `<!-- pagebreak -->` starts a second page. Each brief must fit two A4 pages. Links, tables, code blocks, technical references, and overly long text are rejected. Install support with `pip install '.[pdf]'` from the repository.

Existing workspaces and PDF exports are never overwritten. Use `--out` for a new workspace or export revision. A changed source snapshot requires a new executive workspace. PDF rendering needs neither a workspace database nor an API key.

Share only the PDFs. Review their content and layout first; format checks do not detect every personal identifier.

## Private data

Suggested layout:

```text
sales-intelligence-engine/
├── conversation_intelligence/   # public source
├── examples/                    # synthetic examples
├── tests/                       # synthetic fixtures
└── private/                     # gitignored
    ├── transcripts/
    ├── labels.json
    ├── report-context.md
    ├── workspace.db
    ├── workspace.db.jev-key
    └── reports/
```

Databases, key files, `.env`, recordings, transcripts, logs, PDFs, and common output directories are ignored by Git. Keep arbitrary private files under `private/`; an unusual filename elsewhere may not match an ignore rule. Gitignore does not remove committed files or prevent forced staging.

Classification sends transcript text and label definitions to Jev. Speaker identifiers included in the text are also sent. Automatic redaction is not provided. Audio and recording URLs in metadata are not sent by the classifier. Databases and detailed report packets contain original transcript text.

## Optional browser

```sh
conversations serve
```

Open http://127.0.0.1:8765 to import transcripts, start classification, filter calls, and inspect counts. The viewer binds to localhost and has no multi-user authentication. Use it for a single local workspace.

## Implementation

The CLI uses Python and SQLite. PDF export adds ReportLab. Jev requests use the System One API with Choice outputs and the pinned model. Existing imports and older local-analysis data remain when upgrading; older findings are not presented as Jev classifications.
