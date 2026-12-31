# MARANIA 360

**Workforce, Production & Operations Management System** — a centralised Django web application for managing employees, attendance, machine operations, bobbins, mending work, operational reports, role-based access, activity history and database backups.

---

## 1. What is included

| Module | Capabilities |
|---|---|
| **Employees** | Employee master with auto-generated IDs (`EMP-0001`…), department, designation, contact, joining date, employment type/status, emergency contact, employee profile and activity history, department management |
| **Attendance** | One attendance day per employee per date with **multiple check-in/check-out intervals**, automatic worked-hours and overtime calculation, Present / Late / Half Day / On Leave / Absent tracking, daily register and monthly summary |
| **Machines** | Machine register, status, capacity, operator assignments by shift and date range (overlap validation), daily operation records with operating hours, downtime, output/unit and remarks, machine-wise and operator-wise analytics |
| **Bobbins** | Issue/return ledger, employee-wise allocations, derived outstanding balance, good/damaged/missing/unused breakdown, ledger integrity guards, movement and balance reports |
| **Mending** | Assign work to employees, pending → in-progress → completed workflow with one-click Start/Complete actions, start/completion timestamps, partial progress, notes and record history |
| **Reports & Analytics** | Eight reports with date, employee, machine, department, status and granularity filters; quick date ranges; **Excel (.xlsx)** and **PDF** exports; consolidated dashboard with charts |
| **Users & Permissions** | Four roles — Administrator, Supervisor, Machine Operator, Staff — with server-side enforcement and role-scoped data |
| **Governance** | Immutable activity log (logins, logouts, creates, updates with changed fields, deletes, exports, backups), searchable/filterable audit view, automated database backup command and backup management screen |

The interface is server-rendered HTML5/CSS3/vanilla JavaScript — no frontend build step and no external CDN dependencies.

---

## 2. Technology stack

- **Backend:** Python 3.11+, Django 4.2 LTS
- **Database:** PostgreSQL (production); SQLite is supported only as a quick local evaluation fallback
- **Frontend:** HTML5, CSS3, vanilla JavaScript (responsive, laptop-first)
- **Exports:** openpyxl (Excel), WeasyPrint (PDF from HTML/CSS)
- **Static files / serving:** WhiteNoise, Waitress (included for production serving)
- **Architecture:** modular Django apps — `core`, `accounts`, `employees`, `attendance`, `machines`, `bobbins`, `mending`, `reports`

---

## 3. Project layout

```text
marania_360_proj/
├─ manage.py
├─ requirements.txt
├─ .env.example                 # production-style configuration template
├─ .env                         # local configuration used in this workspace (SQLite demo)
├─ marania_360_proj/            # settings, root URLs, WSGI/ASGI
├─ core/                        # dashboard, audit log, backups, shared CRUD bases, UI helpers
├─ accounts/                    # custom User with role + optional employee link, auth, user admin
├─ employees/                   # Department, Employee, employee/department CRUD
├─ attendance/                  # Attendance model, calculation rules, register CRUD
├─ machines/                    # Machine, MachineAssignment, MachineOperation, role scoping
├─ bobbins/                     # BobbinTransaction ledger and balance views
├─ mending/                     # MendingActivity, workflow actions
├─ reports/                     # report engine, Excel/PDF exporters, report UI
├─ templates/                   # global base, login, dashboard, partials, PDF template
├─ static/                      # app.css, app.js, favicon
└─ backups/                     # created at runtime by backup_db
```

Each business app has `models.py`, `forms.py`, `views.py`, `urls.py`, migrations and tests. Future modules can follow the same pattern and be mounted under a new URL prefix and a new sidebar section.

---

## 4. Quick start

### 4.1 Local evaluation (current workspace: SQLite fallback)

The `.env` in this workspace is set to `DB_ENGINE=sqlite` so the application runs without an external PostgreSQL server. This is only for local evaluation and automated tests.

```powershell
cd PythonProjects\marania_360\marania_360_proj
..\..\marania_invoice_venv\Scripts\python.exe -m pip install -r requirements.txt
..\..\marania_invoice_venv\Scripts\python.exe manage.py migrate
..\..\marania_invoice_venv\Scripts\python.exe manage.py seed_demo
..\..\marania_invoice_venv\Scripts\python.exe manage.py runserver
```

Open <http://127.0.0.1:8000/>. (If you create your own virtual environment, use its `python` in place of the path above.)

### 4.2 PostgreSQL setup (required production configuration)

1. Create the database and user:

   ```sql
   CREATE USER marania360 WITH PASSWORD 'change-me';
   CREATE DATABASE marania360 OWNER marania360;
   ```

2. Copy `.env.example` to `.env` (or edit it) and set:

   ```dotenv
   DB_ENGINE=postgresql
   DB_NAME=marania360
   DB_USER=marania360
   DB_PASSWORD=change-me
   DB_HOST=localhost
   DB_PORT=5432
   ```

3. Install requirements, run migrations and create the first administrator:

   ```powershell
   python -m pip install -r requirements.txt
   python manage.py migrate
   python manage.py createsuperuser        # role is automatically Administrator
   python manage.py seed_demo             # optional demo data
   python manage.py runserver
   ```

`psycopg[binary]` is included in `requirements.txt`, so no separate system driver is needed. For backups on PostgreSQL, ensure `pg_dump` is on `PATH` or set `PG_DUMP_PATH` in `.env` (for example `C:\Program Files\PostgreSQL\18\bin\pg_dump.exe`).

### 4.3 Demo data and accounts

`python manage.py seed_demo` creates 6 departments, 14 employees, 5 user accounts, 8 machines, assignments, ~400 attendance records, ~110 machine operations, 30 bobbin movements and 13 mending activities. Re-run with `--reset` to wipe operational data and reseed.

| Role | Username | Password | Linked employee |
|---|---|---|---|
| Administrator | `admin` | `Admin@123` | — (superuser) |
| Supervisor | `supervisor` | `Super@123` | — |
| Machine Operator | `operator` | `Operator@123` | Ramesh Kumar (`EMP-0001`) |
| Machine Operator | `operator2` | `Operator@123` | Suresh Patel (`EMP-0002`) |
| Staff | `staff` | `Staff@123` | Mohan Lal (`EMP-0011`) |

> Change all demo passwords before using the system with real data.

---

## 5. Roles and permissions

| Capability | Administrator | Supervisor | Machine Operator | Staff |
|---|:---:|:---:|:---:|:---:|
| Dashboard | Full organisation | Full organisation | Own machines & attendance | Workforce overview |
| Employees | View, add, edit, delete | View, add, edit | — | View only |
| Departments | Manage | — | — | — |
| Attendance | View, add, edit, delete | View, add, edit, delete | Own records (view only) | View, add, edit |
| Machine register | View, add, edit, delete | View, add, edit | Assigned machines only (view) | — |
| Operator assignments | Manage | Manage | — | — |
| Machine operations | View, add, edit, delete | View, add, edit, delete | Assigned machines only; add/edit with operator fixed to self | — |
| Bobbin management | Full | Full | — | — |
| Mending | Full | Full | — | — |
| Reports | All 8 reports | All 8 reports | Only own/assigned-machine production reports | Attendance reports only |
| Users & roles | Manage | — | — | — |
| Activity log | View | — | — | — |
| Database backups | Manage & download | — | — | — |

Enforcement is server-side in views/forms/report builders; the sidebar and action buttons only hide what the current role cannot use. Machine operators without a linked employee record see no machines and cannot record operations until an administrator links them.

---

## 6. Business rules

### Attendance
- One attendance **day** per employee per date (database unique constraint). Within that day an employee can have **one or more check-in/check-out intervals**, because staff may check out and check in again later (for example a split shift or a mid-day break).
- Each interval is stored as an `AttendancePunch` row (check-in time, optional check-out time). The attendance form lets you add or remove interval rows; existing intervals are edited in place.
- Attendance cannot be recorded for a future date.
- Working days (Present, Late, Half Day) require at least one interval with a check-in. An interval's check-out is optional while the employee is still working, but only the **latest** interval may be open, and check-out must be later than check-in. Overnight intervals crossing midnight must be recorded on separate attendance days.
- Intervals cannot overlap. They may be back-to-back (for example 09:00–13:00 and 13:00–18:00).
- **Interval hours** = check-out − check-in, less the unpaid break (default **1 hour**) only when that single interval is longer than the break threshold (default **6 hours**). Gaps between separate intervals are already unpaid, so no extra break is deducted from shorter split intervals.
- **Daily worked hours** = sum of all completed intervals for the day. An open interval contributes 0.00 until check-out is entered.
- **Overtime** = daily worked hours above standard daily hours (default **8 hours**) for Present/Late records only. Half Day, On Leave and Absent never accrue overtime.
- Absent/On Leave days have no intervals; selecting Absent or On Leave in the form removes the intervals when the day is saved.

Examples:
- Single interval 09:00–18:00 = 9h elapsed → **8.00 worked**, 0.00 overtime.
- Single interval 09:00–19:00 = 10h elapsed → **9.00 worked**, 1.00 overtime.
- Split shift 09:00–13:00 and 14:00–18:00 = 4.00 + 4.00 → **8.00 worked**, 0.00 overtime (the 13:00–14:00 gap is unpaid).
- Split shift 09:00–13:00 and 14:00–19:00 = 4.00 + 5.00 → **9.00 worked**, 1.00 overtime.
- Half day 09:00–13:00 = **4.00 worked**, no overtime.

**Bulk attendance** (Attendance → *Bulk entry*): choose an employee and a month to see that month's existing records, clear selected or all of them (Supervisor/Administrator), and upload many days at once. Each line is `DD-MM-YYYY/check-in/check-out`, for example `01-12-2026/07:00 AM/06:30 PM`; several lines with the same date become several intervals for that day. Uploads go through a preview that lists every parsed day and its hours; saving is blocked while any line has an error, and you can choose whether existing days on those dates are replaced or skipped.

Entry shortcuts: type `9` or `930` for 09:30, `2pm` for 14:00; use arrow keys or the −15 / +15 / Now buttons on each time field. When an employee and date are chosen on the create form and a record already exists, that record is opened for editing instead of creating a duplicate.

Attendance lists, employee profiles, dashboards and reports show all intervals (for example `09:00–13:00 · 14:00–18:00`), while attendance and overtime summary figures are calculated per employee per day.

### Machines
- Machine numbers are unique (normalised to uppercase).
- Assignment rules: date range cannot end before it starts; an operator cannot have overlapping assignments on the same machine **or another machine** in the same shift; General Shift overlaps Day and Night shifts. Ended assignments remain as history.
- Operation rules: one record per machine/date/shift; operating + downtime hours ≤ 24; no future dates; start/end times optional but must be entered together and end after start; non-negative hours/output enforced in forms and database check constraints.
- Operators can only select machines actively assigned to them and always record as their linked employee.
- Utilisation uses calendar availability: `period days × 24 hours` per machine.

### Bobbins
- The outstanding allocation is always derived: `sum(issue quantities) − sum(return quantities)`; it is never stored.
- For an issue, only `quantity` is used. For a return, `quantity = good + damaged + missing + unused`.
- A return cannot exceed the employee's current outstanding balance; editing or deleting a transaction is blocked if it would make any balance negative (for example deleting an issue that has dependent returns).
- Missing and damaged quantities are part of the accounted return total and reduce the outstanding balance.

### Mending
- **Pending:** no start/completion time, completed quantity 0.
- **In Progress:** start time required (auto-filled when blank), no completion time, partial quantity allowed.
- **Completed:** start and completion times required (auto-filled when blank), completion ≥ start, completed quantity must equal assigned quantity (auto-filled to full when left at 0).
- **Cancelled:** no completion time.
- Start/Complete actions record timestamps and audit history automatically. Notes can be updated at any time.

---

## 7. Reports & exports

Open **Reports & Analytics** in the sidebar. Choose a report from the catalogue, set filters and use **Excel** or **PDF** to download.

1. **Attendance Register** — daily rows with all check-in/check-out intervals, worked hours, overtime, status and remarks.
2. **Attendance Summary by Employee** — days recorded, present/late/half-day/leave/absent, hours, overtime, attendance %.
3. **Employee-wise Production** — output, operating and downtime hours per operator and output unit.
4. **Machine-wise Production** — output and hours per machine and output unit.
5. **Machine Utilisation & Downtime** — available vs operating hours, utilisation %, downtime %, output.
6. **Bobbin Movement Report** — issue/return rows, condition breakdown and current outstanding balance.
7. **Mending Work & Completion** — job details, quantities, statuses, timestamps and notes, with completion rate.
8. **Operational Summary** — daily, weekly (Mon–Sun) or monthly consolidated attendance, machine, production, mending and bobbin metrics, including periods with no activity.

Notes:
- Production output is always grouped by output unit (`Pieces`, `Meters`, `Kilograms`, `Rolls`, `Units`) and is never summed across different units.
- Filters are applied consistently to HTML, Excel and PDF. The export event is written to the activity log.
- Default period is the current month; quick ranges (Today, Last 7 days, This month, Last 30 days, This year) are one click away.
- Operators only see their own production and machines currently assigned to them; requesting another machine by URL returns 403. Staff can only access attendance reports.

---

## 8. Activity log and backups

### Activity log
Every create/update/delete performed through the application is logged with user, action, record, timestamp, IP address and (for updates) a `field: from → to` diff. Sign-ins and sign-outs are logged via Django auth signals; exports and backups are logged too. Administrators can filter by user, action, record type and date at **Administration → Activity Log**.

### Database backups
- **Manual:** Administrators use **Administration → Database Backups → Create backup now**, then download or delete backups. Each action is logged.
- **Command line / scheduler:** `python manage.py backup_db` creates a timestamped consistent backup and prunes files older than `BACKUP_RETENTION_DAYS` (default 30).
  - PostgreSQL: `pg_dump --format=custom` → `backups/marania360_backup_postgresql_<timestamp>.dump`; restore with `pg_restore`.
  - SQLite: online SQLite backup API → `backups/marania360_backup_sqlite_<timestamp>.sqlite3`.
- **Automated schedule (Windows Task Scheduler):** create a daily task whose *Program* is your `python.exe` and *Arguments* are `manage.py backup_db`, with *Start in* set to the project directory (for example `...\marania_360_proj`). Run whether the user is logged on or not, at a time such as 23:30.
- **Automated schedule (Linux cron):**

  ```cron
  30 23 * * * cd /opt/marania_360/marania_360_proj && /opt/marania_360/venv/bin/python manage.py backup_db >> /var/log/marania360_backup.log 2>&1
  ```

Configuration: `BACKUP_DIR` (default `backups/` inside the project), `BACKUP_RETENTION_DAYS`, and optional `PG_DUMP_PATH`.

---

## 9. Testing

```powershell
python manage.py test
```

The suite currently contains **77 tests** covering:
- role permissions and redirects for every module, including operator machine/operation scoping and staff restrictions;
- attendance hour/overtime calculations, multi-interval formset validation (overlaps, open intervals, required intervals, auto-clear on leave), daily totals and unique records;
- machine operation limits, assignment overlap rules and access expiry;
- bobbin ledger integrity, return breakdown validation and delete guards;
- mending workflow actions and form defaults;
- all eight reports (values, date handling, operator scoping, staff access) and **all Excel/PDF exports**;
- user creation/password reset rules, audit logging with field diffs, protected deletes, backup creation/download/logging and dashboard rendering for every role.

---

## 10. Configuration reference (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | development fallback | **Set a long random value in production** |
| `DJANGO_DEBUG` | `True` in settings; `False` in `.env.example` | Debug mode |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Comma-separated hosts |
| `CSRF_TRUSTED_ORIGINS` | empty | Comma-separated origins (include `https://…`) |
| `DB_ENGINE` | `postgresql` | `postgresql` (production) or `sqlite` (local evaluation) |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | `marania360`, `marania360`, empty, `localhost`, `5432` | PostgreSQL connection |
| `TIME_ZONE` | `Asia/Kolkata` | Business timezone for dates, “today”, attendance and timestamps |
| `STANDARD_WORK_HOURS` | `8` | Daily threshold before overtime |
| `BREAK_HOURS` | `1` | Unpaid break deducted for long shifts |
| `BREAK_THRESHOLD_HOURS` | `6` | Shift length above which the break is deducted |
| `BACKUP_DIR` | `<project>/backups` | Backup destination |
| `BACKUP_RETENTION_DAYS` | `30` | Prune backups older than this (0 disables pruning) |
| `PG_DUMP_PATH` | auto-detect | Explicit `pg_dump` path on Windows |
| `PAGE_SIZE` | `15` | Rows per page in list screens |
| `DJANGO_SECURE_SSL_REDIRECT`, `DJANGO_SESSION_COOKIE_SECURE`, `DJANGO_CSRF_COOKIE_SECURE` | `False` | Enable behind HTTPS in production |

> **Workspace note:** the `.env` file present in this folder is deliberately set to `DB_ENGINE=sqlite` so the demo can be started instantly on this machine. For the required PostgreSQL deployment, switch `.env` to the PostgreSQL values from `.env.example`. `.env` is git-ignored.

---

## 11. Production deployment checklist

1. Use PostgreSQL (`DB_ENGINE=postgresql`) with a dedicated database and strong password.
2. Set a strong `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=False`, real `DJANGO_ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`.
3. Run `python manage.py migrate` and `python manage.py collectstatic --noinput`.
4. Serve with a WSGI server, for example:

   ```powershell
   waitress-serve --listen=0.0.0.0:8000 marania_360_proj.wsgi:application
   ```

   (WhiteNoise serves collected static files; put Nginx/IIS in front for HTTPS, which also enables the secure-cookie settings.)
5. Schedule `python manage.py backup_db` daily and copy `backups/` to off-host storage.
6. Create real users with least-privilege roles; replace demo passwords.

---

## 12. Architecture and future expansion

- **Modular apps:** each business domain owns its models, forms, views, URLs and migrations; shared concerns live in `core` (audited CRUD base views, role mixin, activity log, backups, dashboard).
- **Extensible reporting:** the report engine in `reports/services.py` returns a format-neutral `ReportResult`; new reports are added by registering a builder and a catalogue entry, and automatically gain HTML, Excel and PDF output.
- **Role model:** permissions are expressed as role sets on views and data-scoping functions, so adding a role or a module permission is localized.
- **Integration-ready:** models use explicit foreign keys and protected deletes to preserve history; the activity log references users and record identities generically.
- **Suggested next modules:** Payroll (extend Employee with salary structures and link Attendance overtime/leave), Raw Material & Inventory (stock ledger pattern like bobbins), Purchase (vendors/orders/GRN), Machine Maintenance (schedules against Machine), Production Planning (work orders against Machine + Employee), Advanced Analytics (read from existing models or add a reporting replica).

---

© 2027 MARANIA 360 · Workforce, Production & Operations Management System
