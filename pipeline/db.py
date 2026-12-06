"""Neon Postgres: create the tables, save one source with its links."""

import os
from pathlib import Path

import psycopg

SCHEMA_FILE = Path(__file__).resolve().parent.parent / "schema.sql"


def connect() -> psycopg.Connection:
    # Prefer Neon's direct connection: psycopg's prepared statements can fail through the pooler.
    url = os.environ.get("DATABASE_URL_UNPOOLED") or os.environ.get("DATABASE_URL")
    if not url:
        raise SystemExit("DATABASE_URL is not set: run `neon init`, or copy .env.example to .env and paste your Neon connection string.")
    return psycopg.connect(url)


def init_db() -> None:
    with connect() as conn:
        conn.execute(SCHEMA_FILE.read_text(encoding="utf-8"))


def save(name: str, isin: str, fiscal_year: str, url: str, sha256: str, links: list[dict]) -> None:
    """Replace everything stored for this source in one transaction, so a re-run never leaves duplicates."""
    with connect() as conn:  # commits at the end, rolls back on any error
        company_id = conn.execute(
            """insert into companies (name, isin) values (%s, %s)
               on conflict (isin) do update set name = excluded.name
               returning id""",
            (name, isin),
        ).fetchone()[0]
        source_id = conn.execute(
            """insert into sources (company_id, kind, fiscal_year, url, sha256)
               values (%s, 'annual_report', %s, %s, %s)
               on conflict (url) do update set company_id = excluded.company_id,
                   fiscal_year = excluded.fiscal_year, sha256 = excluded.sha256, fetched_at = now()
               returning id""",
            (company_id, fiscal_year, url, sha256),
        ).fetchone()[0]
        conn.execute("delete from links where source_id = %s", (source_id,))
        with conn.cursor() as cur:
            cur.executemany(
                """insert into links (company_id, counterparty, direction, related_party, relationship,
                       nature, fiscal_year, statement, amount_as_written, unit, amount_inr_crore,
                       source_id, page, checked)
                   values (%(company_id)s, %(counterparty)s, %(direction)s, true, %(relationship)s,
                       %(nature)s, %(fiscal_year)s, %(statement)s, %(amount_as_written)s, %(unit)s,
                       %(amount_inr_crore)s, %(source_id)s, %(page)s, %(checked)s)""",
                [{**link, "company_id": company_id, "source_id": source_id, "fiscal_year": fiscal_year} for link in links],
            )
