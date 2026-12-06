# Financial Intel

A map of who supplies and who buys from each company, built from public filings. Every link is marked reported or estimated and keeps its evidence: the document, page and figure it came from.

Status: early. The first step reads related-party transactions from Indian annual reports.

## Setup

1. Install [uv](https://docs.astral.sh/uv/), then run `uv sync`.
2. Create a free Postgres database at [Neon](https://neon.com), copy `.env.example` to `.env` and paste the connection string.
3. Sign in to the Claude API: `ant auth login`, or set `ANTHROPIC_API_KEY` in `.env`.
4. Create the tables: `uv run python -m pipeline init-db`

## Use

```
uv run python -m pipeline extract --name "Company Ltd" --isin INE000A01000 --fy FY24 --url https://.../annual-report.pdf --dry-run
```

- `--dry-run` lists the pages that would be sent, with no API call.
- `--no-save` calls Claude and prints the links without writing to the database.
- Without either flag, the links are saved. Re-running a report replaces its links.

Each link is marked `ok` when its counterparty name and amount are both found on the cited page, and `??` when they need a human check.

## Rules

- Educational and non-commercial.
- The repository holds code only. Downloaded filings and the database are never committed, and data from paid or non-commercial-licensed sources is not redistributed.
- Respect each site's terms and rate limits; prefer filing documents over scraping market-data pages.

## Licence

MIT, see [LICENSE](LICENSE). The licence covers the code, not data gathered from third-party sources.
