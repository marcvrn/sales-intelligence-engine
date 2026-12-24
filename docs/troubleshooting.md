# Troubleshoot an import, classification, or report

## Check the selected workspace

Run:

```sh
conversations stats
conversations calls --status failed --json
```

If calls seem missing, check `CONVERSATIONS_DB` or use an explicit path:

```sh
conversations --db private/workspace.db stats
```

The default database is `~/.local-conversations/workspace.db`. `.env` is not loaded automatically. A new terminal also needs the virtual environment activated and any workspace environment variable exported again.

## The command is not found

From the cloned repository:

```sh
source .venv/bin/activate
pip install '.[pdf]'
conversations --help
```

The install command must run in the directory containing `pyproject.toml`.

## Import finds no calls or reports invalid records

Check the [input formats](input-formats.md). Supported file extensions are TXT, JSON, JSONL, VTT, and SRT. Audio files are not transcripts.

A JSON record needs an `id` or `call_id` and transcript `text`, `segments`, or `turns`. Check that segment text and speaker values are strings. JSONL must have one complete JSON object per line. Files above 20 MB or 10,000 records must be split.

Use `conversations import PATH --json` to inspect the import counts. Errors can occur after some records were imported, so correct the input and rerun. Stable IDs prevent unchanged records from being added again.

## Jev rejects the key or access

| Error | Action |
| --- | --- |
| Missing key or HTTP 401 | Run `conversations key` in the intended workspace and enter a valid Jev key |
| HTTP 402 | Check account credits, add credits if needed, then retry |
| HTTP 403 | Check that the Jev account can access the pinned `jev-1.16.0` model; contact the provider if access is unclear |
| HTTP 429 | Wait for the rate limit to clear, then retry failed calls |
| HTTP 500, 502, 503, or 504 | Retry after the service recovers |
| Connection error | Check network access to Jev, then retry |
| Invalid classification response | Inspect failed calls and retry; the tool does not save malformed labels |

The client retries some temporary failures before marking the call failed. Authentication, credits, and model-access errors stop the current batch. Failed calls and untouched pending calls require separate commands after the cause is resolved:

```sh
conversations classify --retry
conversations classify
```

A saved workspace key overrides `TYPESAFE_API_KEY`. Changing the environment variable does not replace that saved key. Use `conversations key` to update it. Do not paste credentials into public issues.

## Labels became pending after a change

Changing label definitions creates a new classification profile. Previous results remain saved, but the new profile requires classification. Loading an identical set reuses its results.

Choose the sales preset or your custom labels before a large batch. Review a small pilot after changing definitions.

## No insights or report findings appear

Run `conversations stats`. Insights and report counts include only completed calls for the active label definitions and transcript versions. Importing calls alone does not classify them.

`report` writes computed statistics, sampled evidence, and prompts. It does not write the narrative documents automatically. Follow `START_HERE.md` with your agent or write the documents yourself.

If a representative report has no matches, use the exact `rep` value from an imported JSON record or `conversations calls --json`. Calls without representative metadata appear as `Unassigned`.

## Executive PDF export fails

| Message or symptom | Action |
| --- | --- |
| No finished reports found | Finish `prospects.md`, `opportunities.md`, `playbook.md`, or `sales-agent.md` before running `executive prepare` |
| Missing `*.executive.md` | Follow the generated executive prompt to write the briefs |
| PDF support is not installed | Run `pip install '.[pdf]'` from the repository with the correct virtual environment active |
| Technical references or unsupported markup | Remove internal references, links, tables, code, and email addresses from the executive brief |
| Brief exceeds the page or word limit | Shorten it to fit two A4 pages; headings and whitespace also use space |
| Workspace or PDF directory already exists | Choose a new `--out` directory rather than overwrite an earlier edition |
| Source snapshot changed | Prepare a new executive workspace from the updated detailed reports |

Review the exported PDFs visually before sharing. The renderer checks structure and page length; it does not fact-check the narrative or detect every personal identifier.
