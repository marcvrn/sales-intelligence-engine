# Sales Intelligence Engine

Turn a folder of sales-call transcripts into searchable labels, prospect insights, coaching notes, and shareable executive PDFs.

Use it to answer questions such as "Which objections come up most?", "What do prospects value?", and "Which selling behaviors are worth teaching?" Classify calls once with Jev, then query the saved labels without sending the transcripts again.

The tool works with transcripts from any source that matches the [input formats](docs/input-formats.md). Aircall-compatible exports are supported, but no Aircall account is required. Labels, business context, and report branding are configurable.

## What you need

- Python 3.10 or later on macOS or Linux.
- Text transcripts. This tool does not download calls or transcribe audio.
- A Jev API key and credits for classification. Get your key from the [TypeSafe console](https://console.typesafe.ai/keys).
- A coding agent or manual editing for the narrative reports and executive briefs. The CLI prepares their inputs and prompts; it does not automatically write them.

**Classification uses the hosted Jev API.** It sends transcript text and label definitions to Jev. Imports, queries, report preparation, and PDF rendering run locally. A hosted coding agent also receives the material you give it.

## 1. Install and try the example

Run these commands in a terminal:

```sh
git clone https://github.com/marcvrn/sales-intelligence-engine.git
cd sales-intelligence-engine
python3 -m venv .venv
source .venv/bin/activate
pip install '.[pdf]'

mkdir -p private/transcripts
export CONVERSATIONS_DB="$PWD/private/demo.db"
conversations labels --preset sales
conversations import examples/calls.json
conversations stats
conversations show example-001 --transcript
```

You should see two imported calls, both pending classification, and a synthetic transcript. This step needs no API key and makes no classification request. Keep the demo database separate from real calls.

## 2. Add your calls and review a pilot

Choose a new workspace for your real calls:

```sh
export CONVERSATIONS_DB="$PWD/private/workspace.db"
conversations labels --preset sales
conversations key
```

The key prompt hides what you type. Copy your transcripts into `private/transcripts/`, then run:

```sh
conversations import private/transcripts
conversations classify --limit 10
conversations calls
conversations show CALL_ID --transcript
```

Replace `CALL_ID` with an ID shown by `calls`. Review the labels against the transcript before processing the rest:

```sh
conversations classify
conversations insights --group "Pain points"
conversations insights --group "Objections"
conversations calls --label objection_price
```

The sales preset covers pains, objections, buying signals, valued propositions, and sales behaviors. Use the same `CONVERSATIONS_DB` setting in each terminal session. To adapt the questions before a large run, follow [Customize labels](docs/reference.md#customize-labels).

## 3. Create the detailed reports

Add your business context, then prepare a report folder:

```sh
cp examples/report-context.md private/report-context.md
# Fill in private/report-context.md with your product and sales context.
conversations report all --context private/report-context.md --out private/reports/review-01
```

The folder contains computed counts, selected call excerpts, and writing prompts. Ask your coding agent:

> Read START_HERE.md and the .prompt.md files in private/reports/review-01. Use the supplied evidence to write the requested Markdown reports in that folder. Preserve citations and uncertainty. Do not fetch the original transcript collection or send data to other services.

The finished documents should be:

| Document | Use it for |
| --- | --- |
| `prospects.md` | Prospect needs, objections, valued benefits, and decision criteria |
| `opportunities.md` | Strengths to preserve, coaching opportunities, and proposed actions |
| `playbook.md` | Evidence-backed selling behaviors another person can learn |
| `sales-agent.md` | A reusable operating prompt derived from the playbook |

For an individual salesperson's playbook, use `conversations report playbook --rep "Example Rep" --out private/reports/rep-review-01`. Replace the name with an exact `rep` value from your imported calls. A report without that filter includes the whole workspace.

## 4. Export executive PDFs

After the detailed documents exist, prepare their executive editions:

```sh
conversations executive prepare private/reports/review-01
```

Ask your agent to read `private/reports/review-01/executive/START_HERE.md` and `executive.prompt.md`, then write the requested `*.executive.md` briefs. The briefs focus on takeaways and actions rather than technical references.

Render them locally:

```sh
conversations executive render private/reports/review-01/executive --brand "Your company"
```

The PDFs appear in `private/reports/review-01/executive/pdf/`. Each brief is at most two pages. Review the PDFs, then share only those files. The surrounding workspace contains private source reports.

## Add new calls later

```sh
conversations import private/transcripts
conversations classify
conversations classify --retry
```

Unchanged imports and completed classifications are cached. New or changed calls become pending. `--retry` processes failed calls. Prepare a new report directory, such as `private/reports/review-02`, when you want updated reports. Existing report folders are not overwritten.

## Keep your data separate

Keep calls, credentials, custom labels, and generated outputs under `private/`, which is gitignored. The public repository contains source code, templates, and synthetic examples only. Use a separate database for each organization or call account.

The application does not automatically load `.env`. Use `conversations key`, `CONVERSATIONS_DB`, or the explicit setup in the [configuration reference](docs/reference.md#workspace-and-credentials). Gitignore is not a security boundary and does not remove files already committed.

## More help

- [Input formats](docs/input-formats.md): text, speaker turns, JSON, and Aircall-compatible exports.
- [Command and configuration reference](docs/reference.md): filters, custom labels, reports, privacy, and the optional browser.
- [Troubleshooting](docs/troubleshooting.md): import problems, API errors, retries, and PDF export.
- [Contributing](CONTRIBUTING.md): development setup and tests using synthetic data.

Counts describe calls, not distinct prospects or verified sales. Multiple labels can apply to one call. A missing label is not proof of a missed sales opportunity. Review source evidence before making coaching or commercial decisions.

MIT licensed. The project does not join CRM outcomes, automatically discover new labels, or automatically generate narrative reports.
