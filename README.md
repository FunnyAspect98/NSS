# NSS Volunteers

A small web app over an SQLite database of NSS volunteers, shared by NSS departments. It produces the University of Mumbai **Proforma III** (consolidated enrolment report) and **Proforma IV** (class-wise enrolment lists).

- **Overview:** live counts per class, the SC/ST share, and records that need fixing.
- **Students:** search, add, edit and remove. VEC numbers never change when others are added or removed.
- **College details:** principal, programme officers, dates and totals for each academic year.
- **Categories:** how list categories (Open, NT-B, EBC…) count as SC/ST/OBC/MIN/GEN.
- **SQL console:** write SQL against the database, save queries for everyone, and download results as CSV.
- **Print Proforma III / IV:** print-ready pages. Use the browser's *Save as PDF*.
- **Excel download:** the full workbook with formulas.
- **Import & backup (admin):** load a year's volunteer list (.xlsx), download or restore the whole database.
- **Users & activity (admin):** per-department accounts, roles, and a log of every change and query.

> **Student data never goes in this repository.** The database (`data/nss.db`), volunteer lists, PDFs and spreadsheets are all in `.gitignore`. The repository is public: keep it that way.

## Roles

| Role | Can do |
|---|---|
| `viewer` | See everything, print the forms, run `SELECT` queries |
| `editor` | Also edit students, college details and categories, and run `INSERT` / `UPDATE` / `DELETE` |
| `admin` | Also manage users, import lists, back up and restore, and create, alter or drop tables and views |

### How the SQL console is kept safe
- One statement per run, a 10-second time limit and 1,000 rows on screen (CSV for more).
- Viewers' queries run on a **read-only** connection.
- Before any change, the app takes a **backup** (`data/backups/`, last 50 kept).
- SQLite's authorizer blocks `ATTACH`, `BEGIN`/`COMMIT`, and `PRAGMA` other than `table_info`-style ones. It also blocks changes to `users`, `audit_log` and `saved_queries` (those are managed through the app's own pages). `users.password_hash` always reads as NULL.
- Every query is written to `audit_log` with the user's name.

## Database

SQLite file. Tables: `students`, `year_settings`, `category_map`, `branches`, `study_years`, `users`, `audit_log`, `saved_queries`. Views: `v_students`, `v_proforma4`, `v_proforma3`, `v_data_problems`. Schema and rules are in [`nss_db.py`](nss_db.py), with example queries in [`queries.sql`](queries.sql).

Command line, from this folder:
```
python nss_db.py import "Volunteers list 2026-27.xlsx" --year 2026-2027
python nss_db.py show --year 2026-2027
python nss_db.py sql "SELECT * FROM v_proforma3"
```

## Run locally

```
pip install -r requirements.txt
```
Then, in PowerShell:
```
$env:NSS_ADMIN_PASSWORD = "choose-a-strong-password"
$env:NSS_SECRET_KEY = "any-long-random-string"
$env:NSS_INSECURE_COOKIES = "1"      # only for http://localhost
python app.py
```
Open http://localhost:5000 and log in as **admin**. `NSS_ADMIN_PASSWORD` is used only while no account exists. Then create accounts for each department under **Users**.

| Variable | Meaning |
|---|---|
| `NSS_ADMIN_PASSWORD` | password for the first `admin` account (used only while there are no users) |
| `NSS_SECRET_KEY` | long random string that signs login cookies. **Required** in production |
| `NSS_DB_PATH` | database location (default `data/nss.db`) |
| `NSS_INSECURE_COOKIES` | set to `1` only for plain-http local testing |

## Deploy on PythonAnywhere (free, keeps the SQLite file)

1. **Sign up** at pythonanywhere.com (free "Beginner" account). Your site will be `https://<username>.pythonanywhere.com`.
2. **Get the code and set it up.** Open **Consoles → Bash** and run:
   ```
   git clone https://github.com/FunnyAspect98/NSS.git
   bash ~/NSS/setup_pythonanywhere.sh
   ```
   The script installs the app, asks you to choose the first **admin** password, creates a secret key in `data/config.env` (private, never in git), and prints the exact values for the next step.
3. **Upload the student database.** In the **Files** tab, open `/home/<username>/NSS/data/` and upload your `nss.db` there.
4. **Create the website.** Go to **Web → Add a new web app → Next → Manual configuration → Python 3.10**. Then on the Web tab:
   - **Source code** and **Working directory**: `/home/<username>/NSS`
   - **Virtualenv**: `/home/<username>/.virtualenvs/nss`
   - **Force HTTPS**: Enabled
   - **WSGI configuration file**: open it, delete everything, and paste the 3 lines the setup script printed:
     ```python
     import sys
     sys.path.insert(0, "/home/<username>/NSS")
     from app import app as application
     ```
5. Click the green **Reload** button. Open `https://<username>.pythonanywhere.com` and log in as `admin`.
6. Under **Users**, create one account per committee member or department. Then change the admin password (click your username at the top right).

**Updating the code later:** in a Bash console run `cd ~/NSS && git pull`, then **Reload** on the Web tab. The database and settings in `data/` are not touched.

**Keeping it running:** free web apps must be renewed every 3 months. Log in and click *Run until 3 months from today* on the Web tab.

**Backups:** regularly use **Import & backup → Download database backup** and keep the file somewhere private. The app also keeps the last 50 automatic backups (taken before SQL changes) in `data/backups/`.

**If something goes wrong:** the Web tab has an **Error log** link. Its last lines say what failed.
