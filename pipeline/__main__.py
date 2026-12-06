"""Command line.

    uv run python -m pipeline init-db
    uv run python -m pipeline extract --name "..." --isin INE... --fy FY24 --url https://...pdf [--dry-run | --no-save]
"""

import argparse
import hashlib
import re
import sys

import pymupdf
from dotenv import load_dotenv

from . import db, related_party


def _isin(value: str) -> str:
    value = value.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", value):
        raise argparse.ArgumentTypeError("not an ISIN, expected something like INE585B01010")
    return value


def _fiscal_year(value: str) -> str:
    value = value.strip().upper()
    if not re.fullmatch(r"FY\d{2}", value):
        raise argparse.ArgumentTypeError("expected FY plus two digits, e.g. FY24")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m pipeline")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="create the tables in the database")
    extract = commands.add_parser("extract", help="read one annual report and store its related-party links")
    extract.add_argument("--name", required=True, help="company name")
    extract.add_argument("--isin", required=True, type=_isin)
    extract.add_argument("--fy", required=True, type=_fiscal_year, help="fiscal year of the report, e.g. FY24")
    extract.add_argument("--url", required=True, help="link to the annual report PDF")
    extract.add_argument("--max-pages", type=int, default=40, help="most pages to send to Claude (default 40)")
    extract.add_argument("--dry-run", action="store_true", help="only list the pages that would be sent: no Claude call, nothing saved")
    extract.add_argument("--no-save", action="store_true", help="call Claude and print the links, but don't write to the database")
    return parser


def main() -> None:
    sys.stdout.reconfigure(errors="replace")
    load_dotenv()
    args = _parser().parse_args()

    if args.command == "init-db":
        db.init_db()
        print("Tables are ready.")
        return

    data = related_party.download(args.url)
    doc = pymupdf.open(stream=data, filetype="pdf")
    pages = related_party.find_pages(doc, args.max_pages)
    print(f"{doc.page_count} pages in the report; {len(pages)} to send: {', '.join(str(p + 1) for p in pages)}")
    if args.dry_run:
        return

    year_end = f"31 March 20{args.fy[2:]}"
    transactions, cost = related_party.extract(doc, pages, args.name, args.fy, year_end)
    links = [related_party.to_link(tx, doc, pages) for tx in transactions]

    for link in links:
        mark = "ok" if link["checked"] else "??"
        amount = f"{link['amount_inr_crore']:,.2f} cr" if link["amount_inr_crore"] is not None else link["amount_as_written"]
        print(f"{mark}  {link['direction']:<8} {amount:>14}  p.{link['page']:<4} {link['statement']:<12} {link['counterparty']}")
    print(f"{len(links)} links, {sum(link['checked'] for link in links)} checked against the page. "
          f"Estimated cost ${cost:.2f}.")

    if not args.no_save:
        db.save(args.name, args.isin, args.fy, args.url, hashlib.sha256(data).hexdigest(), links)
        print("Saved to the database.")


if __name__ == "__main__":
    main()
