"""Find related-party purchases and sales in an Indian annual report (PDF)."""

import base64
import json
import re
import urllib.request

import anthropic
import pymupdf

MODEL = "claude-opus-5-5"
EFFORT = "high"  # thinking depth; try "medium" once the hand-check shows it holds up
PRICE_PER_MTOK = (4.00, 20.00)  # USD input, output for MODEL; only used for the cost estimate
MAX_PDF_BYTES = 150 * 2**20
MAX_REQUEST_BYTES = 30 * 2**20  # the API takes up to 32 MB per request
USER_AGENT = "financial-intel/0.1 (open-source research project)"

CRORE_PER_UNIT = {"crore": 1.0, "lakh": 0.01, "million": 0.1, "thousand": 0.0001, "rupee": 1e-7}

SCHEMA = {
    "type": "object",
    "properties": {
        "transactions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "counterparty": {"type": "string"},
                    "relationship": {"type": "string"},
                    "direction": {"type": "string", "enum": ["supplier", "customer"]},
                    "nature": {"type": "string"},
                    "amount_as_written": {"type": "string"},
                    "unit": {"type": "string", "enum": list(CRORE_PER_UNIT)},
                    "statement": {"type": "string", "enum": ["standalone", "consolidated", "unknown"]},
                    "page": {"type": "integer"},
                },
                "required": ["counterparty", "relationship", "direction", "nature",
                             "amount_as_written", "unit", "statement", "page"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["transactions"],
    "additionalProperties": False,
}


def download(url: str) -> bytes:
    if not url.startswith(("https://", "http://")):
        raise SystemExit("--url must start with https:// or http://")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read(MAX_PDF_BYTES + 1)
    if len(data) > MAX_PDF_BYTES:
        raise SystemExit("The PDF is over 150 MB; skipped.")
    if b"%PDF" not in data[:1024]:
        raise SystemExit("The URL did not return a PDF. The site may block scripts; try the company's own website.")
    return data


def find_pages(doc: pymupdf.Document, max_pages: int) -> list[int]:
    """0-based pages that look like related-party transaction tables, plus the page after each (tables run over)."""
    texts = [page.get_text().lower() for page in doc]
    if sum(len(t.strip()) for t in texts) < 1000:
        raise SystemExit("The PDF has no text layer (probably scanned); not supported yet.")
    hits = [i for i, t in enumerate(texts) if "related part" in t and ("purchase" in t or "sale" in t)]
    pages = sorted({p for i in hits for p in (i, i + 1) if p < len(texts)})
    if not pages:
        raise SystemExit("No related-party pages found.")
    if len(pages) > max_pages:
        raise SystemExit(f"{len(pages)} candidate pages, more than --max-pages {max_pages}. "
                         f"Re-run with --max-pages {len(pages)} to send them all (costs more).")
    return pages


def _page_document(doc: pymupdf.Document, index: int) -> dict:
    single = pymupdf.open()
    single.insert_pdf(doc, from_page=index, to_page=index)
    data = single.tobytes(garbage=3, deflate=True)
    single.close()
    return {
        "type": "document",
        "source": {"type": "base64", "media_type": "application/pdf",
                   "data": base64.standard_b64encode(data).decode()},
        "title": f"Page {index + 1}",
    }


def _prompt(company: str, fy: str, year_end: str) -> str:
    return f"""These are pages from the annual report of {company}, an Indian listed company. Each document is one page; its title gives the page number in the full report.

List every related-party transaction in the year ended {year_end} ({fy}) where {company} bought goods or services from, or sold goods or services to, another entity.

- direction "supplier": {company} bought from the counterparty (purchase of goods, raw materials, components, services, job work, contract manufacturing).
- direction "customer": {company} sold to the counterparty (sale of goods, products or services).
- Leave out everything else: loans, interest, dividends, investments, guarantees, deposits, rent, royalty, remuneration, reimbursements, CSR.
- Leave out individuals (key managerial personnel and their relatives). Keep companies, firms and trusts.
- Use only the {fy} column, not the previous year. If the report uses a different year end, use the current-year column.
- Copy counterparty and amount_as_written exactly as printed on the page, including commas and decimals.
- unit: the unit stated for that table, for example "₹ in crore" is crore and "₹ in lakhs" is lakh.
- page: the number in the title of the document where the row appears.
- statement: standalone or consolidated, from the page heading; unknown if the page does not say.
- relationship: as stated (subsidiary, joint venture, associate, holding company, fellow subsidiary, ...), or "" if not stated.
- Skip rows that give one total for a group of entities instead of a single named entity.
- If nothing qualifies, return an empty list."""


def extract(doc: pymupdf.Document, pages: list[int], company: str, fy: str, year_end: str) -> tuple[list[dict], float]:
    """Ask Claude for the transactions on the given pages. Returns them and the estimated cost in USD."""
    content = [_page_document(doc, i) for i in pages]
    if sum(len(block["source"]["data"]) for block in content) > MAX_REQUEST_BYTES:
        raise SystemExit("The selected pages are too large for one request; lower --max-pages.")
    content.append({"type": "text", "text": _prompt(company, fy, year_end)})

    client = anthropic.Anthropic()
    with client.beta.messages.stream(
        model=MODEL,
        max_tokens=64000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # if this model declines, the API re-runs the request on a fallback model
        output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": content}],
    ) as stream:
        message = stream.get_final_message()

    if message.stop_reason == "refusal":
        raise SystemExit(f"Claude declined this request: {message.stop_details}")
    if message.stop_reason == "max_tokens":
        raise SystemExit("Claude's answer was cut off (max_tokens); nothing saved.")
    text = [block.text for block in message.content if block.type == "text"][-1]
    usage = message.usage
    cost = (usage.input_tokens * PRICE_PER_MTOK[0] + usage.output_tokens * PRICE_PER_MTOK[1]) / 1e6

    seen, transactions = set(), []
    for tx in json.loads(text)["transactions"]:
        key = (tx["counterparty"].lower(), tx["direction"], tx["nature"].lower(), tx["statement"], tx["amount_as_written"])
        if key not in seen:
            seen.add(key)
            transactions.append(tx)
    return transactions, cost


_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", text.lower()).strip() + " "


def to_link(tx: dict, doc: pymupdf.Document, pages: list[int]) -> dict:
    """Check the evidence: the name and the amount must both appear on the cited page."""
    amount = tx["amount_as_written"].strip().strip("()").strip()
    checked = False
    if tx["page"] - 1 in pages:
        page_text = doc[tx["page"] - 1].get_text()
        name = _words(tx["counterparty"])
        checked = bool(name.strip()) and name in _words(page_text) and amount in _NUMBER.findall(page_text)
    try:
        crore = float(amount.replace(",", "")) * CRORE_PER_UNIT[tx["unit"]]
    except ValueError:
        crore = None
    return {**tx, "amount_inr_crore": crore, "checked": checked}
