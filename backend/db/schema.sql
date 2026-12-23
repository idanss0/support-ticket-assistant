-- Tables for the support ticket assistant (tickets, feedback, escalations).
-- Unqualified names: run with search_path set to the target schema
-- (dev environment -> schema "dev", main environment -> schema "public").
-- Applied in Supabase as a migration; tests apply it to a local Postgres.
-- The manual index (embeddings) is not stored here: it is rebuilt from the manuals on start.

create table if not exists tickets (
  id                    text primary key,
  subject               text not null,
  text                  text not null,
  language              text not null check (language in ('he', 'en')),
  requester             text not null default '',          -- requester's name
  requester_phone       text not null default '',
  requester_email       text not null default '',
  requester_site        text not null default '',          -- hospital / site
  product_version       text not null default '',          -- ArteriQ version at the site, '' = not known
  channel               text not null default 'portal' check (channel in ('phone', 'email', 'portal')),
  opened_by             text not null default '',          -- agent id (backend/app/tickets.py AGENTS)
  assigned_to           text not null default '',          -- agent id, '' = not assigned
  sample                boolean not null default false,
  status                text not null default 'new'
                          check (status in ('new', 'open', 'pending', 'escalated', 'resolved')),
  category              text,
  urgency               text check (urgency in ('low', 'medium', 'high', 'critical')),
  answer                text not null default '',
  answer_by             text not null default 'none' check (answer_by in ('none', 'model', 'agent')),
  answer_status         text,
  search_query          text not null default '',
  classification_reason text not null default '',
  escalation_suggested  text,
  model                 text not null default '',
  model_connected       boolean not null default false,
  analysis_error        text not null default '',
  analyzed_at           timestamptz,
  sources               jsonb not null default '[]'::jsonb,   -- [{doc, page, doc_id, section}]
  retrieved             jsonb not null default '[]'::jsonb,   -- manual chunks the search found
  events                jsonb not null default '[]'::jsonb,   -- ticket history shown in the UI
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now()
);

-- One row per "helpful / not helpful" click on the suggested answer (the ticket shows the latest).
create table if not exists feedback (
  id         bigint generated always as identity primary key,
  ticket_id  text not null references tickets (id) on delete cascade,
  helpful    boolean not null,
  comment    text not null default '',
  created_at timestamptz not null default now()
);

-- One row per handoff to Tier 2 (the ticket shows the latest).
create table if not exists escalations (
  id         bigint generated always as identity primary key,
  ticket_id  text not null references tickets (id) on delete cascade,
  tier       smallint not null default 2,
  reason     text not null check (reason in ('not_in_docs', 'clinical', 'needs_remote_access', 'bug_suspected', 'other')),
  note       text not null default '',
  created_at timestamptz not null default now()
);

-- Added Dec 16 (requester contact details and agents). For a database made before that:
alter table tickets add column if not exists requester_phone text not null default '';
alter table tickets add column if not exists requester_email text not null default '';
alter table tickets add column if not exists requester_site  text not null default '';
alter table tickets add column if not exists opened_by       text not null default '';
alter table tickets add column if not exists assigned_to     text not null default '';

-- Added Dec 17 (dashboard, docs/DASHBOARD_SPEC.md): demo history flag, status history and SLA times.
alter table tickets add column if not exists demo              boolean not null default false;
alter table tickets add column if not exists status_history    jsonb not null default '[]'::jsonb;
alter table tickets add column if not exists first_response_at timestamptz;
alter table tickets add column if not exists resolved_at       timestamptz;

-- Added Dec 17 (admin screens): the support agents (never deleted, only deactivated) and system settings
-- (key "sla": {urgency: {response_min, resolution_min}}). Empty tables get the defaults of backend/app/admin.py.
create table if not exists agents (
  id         text primary key,
  name       text not null,
  tier       smallint not null check (tier in (1, 2)),
  email      text not null default '',
  active     boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists settings (
  key        text primary key,
  value      jsonb not null,
  updated_at timestamptz not null default now()
);

create index if not exists feedback_ticket_idx on feedback (ticket_id, created_at desc);
create index if not exists escalations_ticket_idx on escalations (ticket_id, created_at desc);

-- Row level security on: in Supabase, tables in "public" are reachable through the Data API with the
-- public anon key. With RLS on and no policy for anon, that key reads and writes nothing.
-- The backend connects as its own role, which gets a policy (see docs/wiki/database.md).
alter table tickets enable row level security;
alter table feedback enable row level security;
alter table escalations enable row level security;
alter table agents enable row level security;
alter table settings enable row level security;

-- Added Dec 17 (product version on tickets, backend/app/versions.py). Settings key "versions" holds the list.
alter table tickets add column if not exists product_version text not null default '';

-- Added Dec 17 (resolution and work notes, docs/wiki/decisions.md): internal work notes [{at, by, text, kind}],
-- and the documented resolution, required when a ticket is resolved and cleared when it is opened again.
alter table tickets add column if not exists notes           jsonb not null default '[]'::jsonb;
alter table tickets add column if not exists resolution      text not null default '';
alter table tickets add column if not exists resolution_code text;
alter table tickets add column if not exists resolved_by     text not null default '';

-- Added Dec 17 (attachments and subject, docs/wiki/decisions.md 15): the file list on the ticket
-- [{id, name, size, type, kind, by, at}], and the bytes in their own table (never sent to the model).
-- Limits in backend/app/attachments.py: 10MB a file, 10 files a ticket, 100MB a schema.
alter table tickets add column if not exists attachments jsonb not null default '[]'::jsonb;
create table if not exists attachments (
  id         text primary key,
  ticket_id  text not null references tickets(id) on delete cascade,
  name       text not null,
  mime       text not null,
  size       integer not null check (size > 0 and size <= 10485760),
  data       bytea not null,
  created_at timestamptz not null default now()
);
create index if not exists attachments_ticket_idx on attachments(ticket_id);
alter table attachments enable row level security;
-- then, per schema: grant select, insert, update, delete on attachments to app_dev (or app_main),
-- and create policy backend_all on attachments for all to app_dev using (true) with check (true).

-- Added Dec 18 (possible regulatory complaints, backend/app/complaints.py, docs/wiki/decisions.md 18):
-- what triage found {level, alleges_deficiency, patient_impact, evidence, warning_words, at} (null = not analyzed
-- since the feature), and the Tier 2 decisions [{decision, rationale, by, at}], only added, never edited.
alter table tickets add column if not exists complaint_ai        jsonb;
alter table tickets add column if not exists complaint_decisions jsonb not null default '[]'::jsonb;

-- Added Dec 23 (AI reliability, backend/app/reply_outcome.py, docs/wiki/decisions.md 20): the model's draft as it
-- wrote it (kept when the agent edits the answer), and what became of it, set when the ticket is resolved:
-- {outcome: as_is | edited | discarded, similarity 0..1, at}. null = not judged.
alter table tickets add column if not exists model_answer  text not null default '';
alter table tickets add column if not exists reply_outcome jsonb;
