# Prepare transcripts for import

Keep input files under `private/transcripts/`. The importer accepts TXT, JSON, JSONL, VTT, and SRT, including subfolders. Each file must be at most 20 MB. Audio must be transcribed before import.

## Import a plain-text transcript

Save one call per file. Use a stable filename, such as `call-001.txt`:

```text
Salesperson: What takes the most time in your workflow?
Prospect: We copy orders into spreadsheets every afternoon.
Salesperson: Would a demonstration help?
Prospect: Yes, next Tuesday would work.
```

Import the folder:

```sh
conversations import private/transcripts
```

Plain text works without speaker names, but missing attribution limits salesperson analysis. VTT and SRT are imported as text; their timestamp and speaker markup is not converted into structured turns.

The path relative to the imported folder is used as the call ID for text files. Keep filenames and the folder you import stable. Importing the same file through a different folder root can change its ID. Use JSON with explicit IDs when files may move.

## Import JSON with speaker turns

Save an object like this as `call-001.json`:

```json
{
  "id": "call-001",
  "source": "my-crm",
  "title": "Synthetic discovery call",
  "rep": "Example Rep",
  "date": "2026-01-15T10:00:00Z",
  "language": "en",
  "segments": [
    {
      "speaker": "Salesperson",
      "text": "What takes the most time in your workflow?"
    },
    {
      "speaker": "Prospect",
      "text": "We copy orders into spreadsheets every afternoon."
    }
  ]
}
```

`id` is required and must be a string or integer. `text`, `segments`, or `turns` supplies the transcript. A segment has a text string and an optional speaker string. Optional `start` and `end` values are non-negative times in seconds; `start` cannot exceed `end`.

A minimal record uses plain text:

```json
{
  "id": "call-002",
  "text": "Salesperson: What is blocking the purchase?\nProspect: The price is above our budget."
}
```

A JSON file may contain a single object or an array of objects. A JSONL file contains one JSON object per line. Each file may contain up to 10,000 records. Use the synthetic [example calls](../examples/calls.json) as a starting point.

## Preserve useful metadata

| Field | Purpose |
| --- | --- |
| `id` | Stable identity within a source and workspace account |
| `source` | Source namespace; defaults to `file` for generic JSON |
| `title` | Human-readable call title |
| `rep` | Exact representative name used by `report --rep`; defaults to `Unassigned` |
| `date` | ISO date string or finite Unix timestamp |
| `language` | Language metadata string |
| `kind` | Transcript asset type; defaults to `recording` |

Use the same `source` and `id` when correcting a transcript. Reimporting unchanged content is cached. Changed content updates the current version and makes that call pending for classification.

Calls are identified by source, workspace account, and external ID. Distinct asset kinds for the same call are combined for classification. Do not change `kind` just to mark a revision. Use separate databases for separate organizations or call accounts to avoid overlapping identities.

Metadata such as `rep` identifies the assigned representative; it does not prove which voice belongs to that person. Accurate speaker labels remain useful.

When a folder contains a text file and a JSON or JSONL file with the same stem, the importer prefers the structured file. Do not put unrelated calls under the same stem.

## Import an Aircall-compatible transcript export

The importer accepts the following transcript shape:

```json
{
  "call_id": "aircall-example-001",
  "kind": "recording",
  "call": {
    "started_at": "2026-01-15T10:00:00Z",
    "user": { "name": "Example Rep" }
  },
  "turns": [
    { "speaker": "Salesperson", "text": "What would help you decide?" },
    { "speaker": "Prospect", "text": "I would like to see a demonstration." }
  ]
}
```

With `call_id`, the source defaults to `aircall`. The record still needs transcript `text`, `turns`, or `segments`. Call metadata without transcript text is not enough. If you have another export shape, map its ID and transcript into the generic JSON format above.

This repository does not connect to Aircall, download recordings, or transcribe audio. It needs no Aircall API key. It works with text you have already exported or transcribed.
