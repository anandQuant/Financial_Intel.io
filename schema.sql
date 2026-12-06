-- Safe to run more than once.

create table if not exists companies (
    id      bigserial primary key,
    name    text not null,
    isin    text unique,
    country text not null default 'IN'
);

-- One row per document we read. The document itself is not stored.
create table if not exists sources (
    id          bigserial primary key,
    company_id  bigint not null references companies(id),
    kind        text not null,            -- annual_report for now
    fiscal_year text not null,            -- e.g. FY24
    url         text not null unique,
    sha256      text not null,            -- fingerprint: shows if the file at the URL changes
    fetched_at  timestamptz not null default now()
);

-- One row per supplier or customer link, with its evidence.
create table if not exists links (
    id                bigserial primary key,
    company_id        bigint not null references companies(id),
    counterparty      text not null,      -- name as printed; matched to a company later
    counterparty_id   bigint references companies(id),
    direction         text not null check (direction in ('supplier', 'customer')),
    related_party     boolean not null,
    relationship      text not null,      -- subsidiary, joint venture, ... as stated
    nature            text not null,      -- row label as printed, e.g. Purchase of goods
    fiscal_year       text not null,
    statement         text not null check (statement in ('standalone', 'consolidated', 'unknown')),
    amount_as_written text not null,
    unit              text not null,
    amount_inr_crore  numeric,
    basis             text not null default 'reported' check (basis in ('reported', 'estimated')),
    source_id         bigint not null references sources(id) on delete cascade,
    page              int not null,
    checked           boolean not null,   -- name and amount were found on the cited page
    created_at        timestamptz not null default now()
);

create index if not exists links_company_idx on links (company_id);
create index if not exists links_source_idx on links (source_id);
