# Database (Supabase)

Project: `support-ticket-assistant` (free plan, eu-central-1 Frankfurt), in Idan's Supabase organization.
Schema file: `backend/db/schema.sql` (applied as a Supabase migration, never by the app).

## Tables
| Table | One row per | Notes |
|---|---|---|
| tickets | ticket | text, requester (name, site, phone, email), product_version (ArteriQ version at the site, '' = unknown), opened_by / assigned_to (agent ids), status, category, urgency, answer, answer status, resolution (text, resolution_code, resolved_by), sources / retrieved chunks / history / work notes as jsonb, complaint_ai (the possible-complaint flag) and complaint_decisions (Tier 2 decisions, append-only) as jsonb |
| feedback | "helpful / not helpful" click | ticket_id, helpful, comment, created_at. The ticket shows the latest click. |
| escalations | handoff to Tier 2 | ticket_id, tier, reason, note, created_at. The ticket shows the latest one. |
| agents | support agent | id (a01...), name, tier 1/2, email, active. Never deleted, only deactivated. Empty table -> the 5 default agents are saved on start. |
| attachments | file attached to a ticket | id (f + 20 hex), ticket_id (cascade delete), name, mime, size (up to 10MB), data bytea, created_at. The ticket's `attachments` jsonb lists the same files without the bytes. |
| settings | setting | key, value jsonb. Now: `sla` (response and resolution minutes per urgency) and `versions` (the product versions a new ticket can pick). Empty -> the defaults. |

The manual index (embeddings) is not stored; it is rebuilt from the manuals on every start.

## dev and main
| Railway environment | Schema | Role | Where to see it |
|---|---|---|---|
| dev | `dev` | `app_dev` | Table Editor, schema dropdown -> dev |
| main | `public` | `app_main` | Table Editor, schema public |

Each role can only read and write the tables in its own schema (row level security on, one policy
for that role). The public anon key reads and writes nothing (RLS on, no policy for anon).
Passwords exist only in the Railway variable `DATABASE_URL` of each backend service. Not in the repo.

## Connection
`DATABASE_URL=postgresql://<role>.<project-ref>:<password>@aws-0-eu-central-1.pooler.supabase.com:5432/postgres?sslmode=require`
Shared pooler (Supavisor), session mode, IPv4. The direct host `db.<ref>.supabase.co` is IPv6 only.

## Behaviour
- Start: load all tickets. Empty database -> save the 20 sample tickets.
- Every change (new ticket, analysis, edit, status, feedback, escalation) is written right away.
- Database unreachable on start: the app runs in memory only and `/health` shows `"storage": "memory"`
  with the error. Restart the backend after the database is back.

## Keeping the project awake
Free projects pause after about a week with too few database queries (Supabase docs: "a few user
requests to the database each day" is typically enough). The backend reads from memory, and Railway's
free plan puts it to sleep when idle and later resumes it without a restart (checked 2026-12-18: a
/health call after 25 idle minutes reached the app with no new start and no database connection). So an
unused demo sends the database nothing, and waking the backend is not enough.
`GET /health/db` runs one read-only select (`set transaction read only; select 1 from tickets limit 1`)
as the environment's role (`app_main` / `app_dev`), at most once a minute, and answers only `ok`, `error`
or `none`. `.github/workflows/keep-supabase-awake.yml` calls it on both backends at 03:17, 11:17 and
19:17 UTC; one environment is enough, two cover a broken one. A run fails, and GitHub emails the repo
owner, unless the answer is `ok`. No secrets. Schedules run only from the default branch (`main`), and
GitHub turns them off after 60 days without commits in a public repo.

If the project paused anyway:
1. supabase.com/dashboard -> project support-ticket-assistant. If it says Paused, press Restore (a few minutes).
2. Railway -> backend -> Restart, so it reconnects. `/health` should show `"storage": "database"`.

## Changing the tables
schema.sql is written so it can run again on an existing database: new columns are added with
`alter table ... add column if not exists`. Apply the change to schema `dev` first, and to `public` just before
the merge to main. Add the columns before the new code starts, or its writes fail (they are logged on /health).
Columns added on 2026-12-16: requester_phone, requester_email, requester_site, opened_by, assigned_to.
Tables added on 2026-12-17: agents and settings, on `dev` only (migration dev_agents_and_settings: RLS on,
GRANT select/insert/update/delete to app_dev, policy backend_all for app_dev). Add them to `public` the same way,
with app_main, just before the merge to main. If they are missing the app runs with the default agents and SLA
and /health shows the error.
Column added on 2026-12-17: tickets.product_version (text not null default ''), on `dev` only (migration
dev_ticket_product_version). Add it to `public` just before the merge to main. Rows saved before it get a
version on start (backend/app/versions.py), written back once.
On 2026-12-17, before the merge to main, all three were added to `public` in one migration
(public_agents_settings_product_version): agents and settings with RLS on, GRANT to app_main and policy
backend_all for app_main, plus tickets.product_version. Checked after: app_dev has no access to them, and on
main the 436 tickets got versions (T12 stays unknown), 5 agents and 2 settings rows were saved on start.
Columns added on 2026-12-17 for resolutions and work notes, first on `dev` (migration dev_resolution_and_notes)
and then on `public` just before the merge to main (migrations public_resolution_and_notes and
public_resolution_and_notes_not_null):
tickets.notes (jsonb not null default '[]'), resolution (text not null default ''), resolution_code (text, null
until a ticket is closed with a code) and resolved_by (text not null default ''). Resolved demo tickets saved before them get a resolution on start (backend/app/demo.py,
the same one every time), written back once.

Added on 2026-12-17 for attachments, first on `dev` (migration dev_ticket_attachments): tickets.attachments
(jsonb not null default '[]') and table attachments (bytes as bytea, RLS on, GRANT to app_dev, policy backend_all
for app_dev). On `public` the same way with app_main (migration public_attachments), applied on Idan's OK just before the merge to main on Dec 17. Why bytea and not
Supabase Storage: Storage needs the service key, which only Idan can copy, and the files are small and few
(10MB each, 10 a ticket, 100MB a schema; the whole database was 15MB of the free 500MB when this was added).

Columns added on 2026-12-18 for the possible regulatory complaint flag (decision 18): tickets.complaint_ai (jsonb,
null until the ticket is created or analyzed) and tickets.complaint_decisions (jsonb not null default '[]'). On
`dev` first (migration dev_complaint_flag), then `public` on 2026-12-18 just before the merge to main (migration
public_complaint_flag, on Idan's OK). Without them every write of a ticket on main fails. Demo tickets saved before them get a flag and decisions on start (backend/app/demo.py,
the same ones every time), written back once.

## Reset the demo data
In the SQL editor: `truncate dev.tickets cascade;` (or `public.tickets` for main), then restart the backend:
it saves the 20 sample tickets again.

Columns added on 2026-12-23 for AI reliability (decision 20): tickets.model_answer (text not null default '') and
tickets.reply_outcome (jsonb, null = not judged), on `dev` only (migration dev_reply_outcome). Add them to `public`
just before the merge to main, before the new code starts (its writes list both columns).

Demo dates moved forward on 2026-12-23, `dev` only (Idan asked: "רק להזיז דמו"). The demo history was seeded on
Dec 16 and its newest ticket was a week old, so the team screen's trends showed zero for the last week. Every
timestamp of the 400 demo tickets (columns, the "at" inside events, status_history, complaint_decisions,
complaint_ai, reply_outcome) and of their escalations and feedback rows moved by 6 days; the few changes people
made on demo tickets after Dec 17 (tests) were placed in the last 10 minutes before the shift, in the same order,
so nothing lies in the future. Real tickets (T) untouched. The backend was restarted after the update so it
reloaded the new dates. Backup before the change: tables dev._demo_dates_backup_20261223 and
dev._demo_esc_fb_backup_20261223 (RLS on); drop them once nobody needs to undo it. `public` (main) not changed.

Old open demo tickets closed on 2026-12-23, `dev` only (Idan asked: "לסגור ישנות בדמו"). Eight demo tickets that had
been open 2 to 6 months (D001, D013, D043, D098, D222, D384, D386, D395) were resolved with a resolution from
demo.resolution_for, a resolved time after their last status change, a status line, and a reply outcome from
reply_outcome.demo_outcome_for. Kept open: the 14 demo tickets from the last 9 days, including both complaints that
wait for a decision. Backup of the 8 rows before the change: dev._demo_closed_backup_20261223 (RLS on). Backend
restarted after the update.

Same two changes on `public` (main), 2026-12-23 (Idan asked: "להחיל ב-main"). Main's demo data is its own copy, so
the method was applied there, not dev's rows copied. First D013, D015 and D041 got back the times they had before the
main merge's first start (from public._demo_before_team_merge_20261223), then every demo timestamp and the demo
escalations and feedback moved 6 days the same way as on dev. Then 9 demo tickets open 2 to 6 months were resolved
the same way (D001, D013, D043, D098, D172, D222, D384, D386, D395; D172 had been with Tier 2 since September and was
already closed on dev). 16 demo tickets from the last 9 days stay open. Reply outcomes were filled by the start-up
step, as for any resolved demo ticket. Real tickets (T) untouched. Backups before the change:
public._demo_dates_backup_20261223 (all 400 demo rows) and public._demo_esc_fb_backup_20261223 (RLS on). Main
backend restarted after the update.
