"""NSS volunteer database (SQLite).

The database file holds every volunteer, per academic year, plus the college settings for that year.
Proforma III / IV are produced from it by build_proforma.py.

Commands (run from this folder):
  python nss_db.py init                                   create the database (safe to re-run)
  python nss_db.py import "<volunteer list.xlsx>" --year 2026-2027 [--replace]
  python nss_db.py set --year 2026-2027 principal "Name"  change a setting (see SETTINGS below)
  python nss_db.py show --year 2026-2027                  settings, Proforma III counts and data problems
  python nss_db.py sql "SELECT ..."                       run any SQL query and print the result
"""
import argparse, datetime, os, re, sqlite3, sys

HERE = os.path.dirname(os.path.abspath(__file__))
# The database lives in data/ (never committed). Override with the NSS_DB_PATH environment variable.
DEFAULT_DB = os.environ.get("NSS_DB_PATH") or os.path.join(HERE, "data", "nss.db")

SCHEMA = """
PRAGMA foreign_keys = ON;

-- Year of study (FY/SY/TY/LY) and its order on the forms
CREATE TABLE IF NOT EXISTS study_years (
    code        TEXT PRIMARY KEY,
    sort_order  INTEGER NOT NULL
);

-- Branches: full name as it appears in the volunteer list, and the short name used in class names
CREATE TABLE IF NOT EXISTS branches (
    name        TEXT PRIMARY KEY,
    short       TEXT NOT NULL UNIQUE,
    sort_order  INTEGER NOT NULL
);

-- How a category in the volunteer list is counted on the Proforma
CREATE TABLE IF NOT EXISTS category_map (
    source      TEXT PRIMARY KEY COLLATE NOCASE,
    caste       TEXT NOT NULL CHECK (caste IN ('SC','ST','OBC','MIN','GEN')),
    note        TEXT
);

-- College details for one academic year (what the Excel 'Settings' sheet shows)
CREATE TABLE IF NOT EXISTS year_settings (
    academic_year       TEXT PRIMARY KEY CHECK (academic_year GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9]'),
    college_name        TEXT NOT NULL,
    college_file_no     TEXT NOT NULL DEFAULT '',
    vec_prefix          TEXT NOT NULL DEFAULT 'MH 09',
    college_code        TEXT NOT NULL DEFAULT 'XXX',
    notice_board_date   TEXT CHECK (notice_board_date IS NULL OR date(notice_board_date) = notice_board_date),
    principal           TEXT NOT NULL DEFAULT '',
    programme_officer   TEXT NOT NULL DEFAULT '',
    programme_officer_2 TEXT NOT NULL DEFAULT '',
    programme_officer_3 TEXT NOT NULL DEFAULT '',
    female_symbol       TEXT NOT NULL DEFAULT 'F',
    total_male          INTEGER,
    total_female        INTEGER,
    nss_units           INTEGER,
    place               TEXT NOT NULL DEFAULT 'Mumbai'
);

-- One row per volunteer per academic year
CREATE TABLE IF NOT EXISTS students (
    id              INTEGER PRIMARY KEY,
    academic_year   TEXT NOT NULL REFERENCES year_settings(academic_year),
    seq             INTEGER NOT NULL,              -- running number used in the VEC No; never reused
    year_of_study   TEXT NOT NULL REFERENCES study_years(code),
    branch          TEXT NOT NULL REFERENCES branches(name),
    name            TEXT NOT NULL,                 -- SURNAME FIRST FATHER MOTHER
    gender          TEXT NOT NULL CHECK (gender IN ('M','F')),
    source_category TEXT NOT NULL,
    dob             TEXT CHECK (dob IS NULL OR date(dob) = dob),   -- YYYY-MM-DD, NULL if the list had a bad date
    dob_raw         TEXT,                          -- the date exactly as written in the list
    mobile          TEXT,
    email           TEXT,
    blood_group     TEXT CHECK (blood_group IS NULL OR blood_group IN ('A+','A-','B+','B-','O+','O-','AB+','AB-')),
    my_bharat       TEXT CHECK (my_bharat IS NULL OR my_bharat IN ('YES','NO')),
    yoj             TEXT NOT NULL CHECK (yoj GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9]'),
    original_sr     INTEGER,                       -- row number in the volunteer list it came from
    UNIQUE (academic_year, seq)
);

-- People who can log in to the web app
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    full_name     TEXT NOT NULL DEFAULT '',
    department    TEXT NOT NULL DEFAULT '',
    role          TEXT NOT NULL CHECK (role IN ('viewer','editor','admin')),
    password_hash TEXT NOT NULL,
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Every change and every SQL query run in the web app
CREATE TABLE IF NOT EXISTS audit_log (
    id        INTEGER PRIMARY KEY,
    at        TEXT NOT NULL DEFAULT (datetime('now')),
    username  TEXT NOT NULL,
    action    TEXT NOT NULL,
    detail    TEXT
);

-- Queries saved in the SQL console, shared with everyone
CREATE TABLE IF NOT EXISTS saved_queries (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    sql         TEXT NOT NULL,
    created_by  TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Everything about a student that is worked out rather than stored
DROP VIEW IF EXISTS v_students;
CREATE VIEW v_students AS
SELECT s.*,
       s.year_of_study || ' ' || b.short                                   AS class,
       COALESCE(cm.caste, 'CHECK')                                          AS caste,
       ys.vec_prefix || ' ' || ys.college_code || ' ' || substr(s.yoj, 3, 2) || ' ' || printf('%03d', s.seq) AS vec_no,
       y.sort_order AS year_order, b.sort_order AS branch_order,
       trim(
         CASE WHEN s.email IS NULL OR instr(s.email, '@') = 0 THEN 'Email has no ''@''; ' ELSE '' END ||
         CASE WHEN s.dob IS NULL OR s.dob > '2012-12-31' THEN 'Check Date of Birth; ' ELSE '' END ||
         CASE WHEN length(trim(s.name)) - length(replace(trim(s.name), ' ', '')) + 1 < 3
              THEN 'Name may not be SURNAME FIRST FATHER MOTHER; ' ELSE '' END ||
         CASE WHEN cm.caste IS NULL THEN 'Category not in category_map; ' ELSE '' END,
         '; ')                                                              AS remarks
FROM students s
JOIN year_settings ys ON ys.academic_year = s.academic_year
JOIN branches b       ON b.name = s.branch
JOIN study_years y    ON y.code = s.year_of_study
LEFT JOIN category_map cm ON cm.source = trim(s.source_category);

-- Proforma IV rows, in the order they are printed
DROP VIEW IF EXISTS v_proforma4;
CREATE VIEW v_proforma4 AS
SELECT academic_year, class,
       ROW_NUMBER() OVER (PARTITION BY academic_year, class ORDER BY upper(name)) AS sr_no,
       vec_no,
       CASE gender WHEN 'M' THEN 'M' ELSE (SELECT female_symbol FROM year_settings z WHERE z.academic_year = v.academic_year) END AS m_f,
       caste, upper(name) AS name,
       strftime('%d/%m/%Y', dob) AS date_of_birth, mobile, upper(email) AS email,
       blood_group, my_bharat, yoj,
       year_order, branch_order
FROM v_students v;

-- Proforma III: counts per class
DROP VIEW IF EXISTS v_proforma3;
CREATE VIEW v_proforma3 AS
SELECT academic_year, class,
       SUM(gender='M' AND caste='SC')  AS m_sc,  SUM(gender='M' AND caste='ST')  AS m_st,
       SUM(gender='M' AND caste='OBC') AS m_obc, SUM(gender='M' AND caste='MIN') AS m_min,
       SUM(gender='M' AND caste='GEN') AS m_gen, SUM(gender='M')                 AS m_total,
       SUM(gender='F' AND caste='SC')  AS f_sc,  SUM(gender='F' AND caste='ST')  AS f_st,
       SUM(gender='F' AND caste='OBC') AS f_obc, SUM(gender='F' AND caste='MIN') AS f_min,
       SUM(gender='F' AND caste='GEN') AS f_gen, SUM(gender='F')                 AS f_total,
       SUM(caste='SC') AS sc, SUM(caste='ST') AS st, SUM(caste='OBC') AS obc,
       SUM(caste='MIN') AS min, SUM(caste='GEN') AS gen, COUNT(*) AS total
FROM v_students
GROUP BY academic_year, class
ORDER BY academic_year, MIN(year_order), MIN(branch_order);

-- Students whose data needs fixing
DROP VIEW IF EXISTS v_data_problems;
CREATE VIEW v_data_problems AS
SELECT academic_year, id, seq, class, name, dob_raw, email, remarks
FROM v_students WHERE remarks <> ''
ORDER BY academic_year, year_order, branch_order, upper(name);
"""

SEED_YEARS = [("FY", 1), ("SY", 2), ("TY", 3), ("LY", 4)]
SEED_BRANCHES = [("Computer Engineering", "COMP", 1), ("Information Technology", "IT", 2),
                 ("Artificial Intelligence and Data Science", "AI&DS", 3),
                 ("Electronics and Telecommunication", "EXTC", 4)]
SEED_CATEGORIES = [("Open", "GEN", ""), ("Minority", "MIN", ""), ("OBC", "OBC", ""), ("SC", "SC", ""), ("ST", "ST", ""),
                   ("NT-B", "OBC", "Matches the submitted Proforma III (.docx)"),
                   ("NT-D", "OBC", "Matches the submitted Proforma III (.docx)"),
                   ("EBC", "OBC", "Matches the submitted Proforma III (.docx) - it counts EBC as OBC"),
                   ("SC-BC", "SC", "Matches the submitted Proforma III (.docx)"),
                   ("SC(Minority)", "SC", "Matches the submitted Proforma III (.docx)")]

SEED_QUERIES = [
    ("Proforma III counts for 2026-2027", "SELECT * FROM v_proforma3 WHERE academic_year = '2026-2027';"),
    ("Proforma IV list for one class",
     "SELECT sr_no, vec_no, m_f, caste, name, date_of_birth, mobile, email, blood_group, my_bharat, yoj\n"
     "FROM v_proforma4\nWHERE academic_year = '2026-2027' AND class = 'SY EXTC'\nORDER BY sr_no;"),
    ("Students whose data needs fixing", "SELECT * FROM v_data_problems WHERE academic_year = '2026-2027';"),
    ("Find a student by name", "SELECT seq, class, name, mobile, email\nFROM v_students\nWHERE name LIKE '%surname%';"),
    ("Volunteers per branch and gender",
     "SELECT branch, gender, COUNT(*) AS volunteers\nFROM students\nWHERE academic_year = '2026-2027'\n"
     "GROUP BY branch, gender\nORDER BY branch, gender;"),
    ("Category share vs 11.8% SC / 9.4% ST guideline",
     "SELECT caste, COUNT(*) AS students,\n       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS percent\n"
     "FROM v_students WHERE academic_year = '2026-2027'\nGROUP BY caste;"),
    ("Missing blood group",
     "SELECT seq, class, name, mobile FROM v_students\nWHERE academic_year = '2026-2027' AND blood_group IS NULL\n"
     "ORDER BY class, name;"),
    ("Fill a blood group (editors) - change seq and value first",
     "UPDATE students SET blood_group = 'B+'\nWHERE academic_year = '2026-2027' AND seq = 1;"),
]

SETTINGS = ["college_name", "college_file_no", "vec_prefix", "college_code", "notice_board_date", "principal",
            "programme_officer", "programme_officer_2", "programme_officer_3", "female_symbol",
            "total_male", "total_female", "nss_units", "place"]


def connect(path=DEFAULT_DB):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init(con):
    con.executescript(SCHEMA)
    con.executemany("INSERT OR IGNORE INTO study_years VALUES (?,?)", SEED_YEARS)
    con.executemany("INSERT OR IGNORE INTO branches VALUES (?,?,?)", SEED_BRANCHES)
    con.executemany("INSERT OR IGNORE INTO category_map VALUES (?,?,?)", SEED_CATEGORIES)
    if not con.execute("SELECT 1 FROM saved_queries LIMIT 1").fetchone():
        con.executemany("INSERT INTO saved_queries (title, sql, created_by) VALUES (?,?,'system')", SEED_QUERIES)
    con.commit()


def parse_dob(s):
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s or "")
    if not m:
        return None
    try:
        return datetime.date(int(m[3]), int(m[2]), int(m[1])).isoformat()
    except ValueError:
        return None


def ensure_year(con, year):
    if con.execute("SELECT 1 FROM year_settings WHERE academic_year=?", (year,)).fetchone():
        return
    prev = con.execute("SELECT * FROM year_settings WHERE academic_year < ? ORDER BY academic_year DESC LIMIT 1",
                       (year,)).fetchone()
    if prev:   # carry last year's college details forward; counts and date must be re-entered
        vals = dict(prev); vals.update(academic_year=year, notice_board_date=None,
                                       total_male=None, total_female=None, nss_units=None)
    else:
        vals = dict(academic_year=year, college_name="K. J. Somaiya Institute of Technology")
    cols = ", ".join(vals); qs = ", ".join("?" * len(vals))
    con.execute(f"INSERT INTO year_settings ({cols}) VALUES ({qs})", list(vals.values()))


def import_list(con, xlsx, year, replace=False, my_bharat="YES"):
    import openpyxl
    have = con.execute("SELECT COUNT(*) FROM students WHERE academic_year=?", (year,)).fetchone()[0]
    if have and not replace:
        sys.exit(f"{year} already has {have} students. Use --replace to throw them away and re-import.")
    ensure_year(con, year)
    if replace:
        con.execute("DELETE FROM students WHERE academic_year=?", (year,))
    branches = {r["name"]: r["sort_order"] for r in con.execute("SELECT * FROM branches")}
    years = {r["code"]: r["sort_order"] for r in con.execute("SELECT * FROM study_years")}
    rows = []
    for r in openpyxl.load_workbook(xlsx, data_only=True).active.iter_rows(min_row=2, values_only=True):
        if len(r) < 12 or r[4] in (None, "Name"):
            continue
        d = dict(orig=int(r[0]) if r[0] else None, name=" ".join(str(r[4]).split()),
                 gender=str(r[5]).strip().upper(), dob_raw=str(r[6]).strip() if r[6] else None,
                 year=str(r[7]).strip().upper(), branch=str(r[8]).strip(),
                 email=str(r[9]).strip() if r[9] else None,
                 mobile=str(int(r[10])) if isinstance(r[10], (int, float)) else (str(r[10]).strip() if r[10] else None),
                 cat=str(r[11]).strip())
        if d["branch"] not in branches:
            sys.exit(f"Unknown branch '{d['branch']}' for {d['name']}: add it to the branches table first.")
        if d["year"] not in years:
            sys.exit(f"Unknown year of study '{d['year']}' for {d['name']}.")
        rows.append(d)
    rows.sort(key=lambda d: (years[d["year"]], branches[d["branch"]], d["name"].upper()))
    for seq, d in enumerate(rows, 1):
        con.execute("""INSERT INTO students (academic_year, seq, year_of_study, branch, name, gender, source_category,
                                             dob, dob_raw, mobile, email, blood_group, my_bharat, yoj, original_sr)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (year, seq, d["year"], d["branch"], d["name"], d["gender"], d["cat"], parse_dob(d["dob_raw"]),
                     d["dob_raw"], d["mobile"], d["email"], None, my_bharat, year, d["orig"]))
    con.commit()
    return len(rows)


def print_rows(cur):
    rows = cur.fetchall()
    if not rows:
        print("(no rows)"); return
    cols = rows[0].keys()
    w = [max(len(str(c)), *(len(str(r[c] if r[c] is not None else "")) for r in rows)) for c in cols]
    print("  ".join(str(c).ljust(x) for c, x in zip(cols, w)))
    for r in rows:
        print("  ".join(str(r[c] if r[c] is not None else "").ljust(x) for c, x in zip(cols, w)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=DEFAULT_DB)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    p = sub.add_parser("import"); p.add_argument("xlsx"); p.add_argument("--year", required=True)
    p.add_argument("--replace", action="store_true")
    p = sub.add_parser("set"); p.add_argument("--year", required=True); p.add_argument("key", choices=SETTINGS)
    p.add_argument("value")
    p = sub.add_parser("show"); p.add_argument("--year", required=True)
    p = sub.add_parser("sql"); p.add_argument("query")
    a = ap.parse_args()
    con = connect(a.db); init(con)
    if a.cmd == "import":
        n = import_list(con, a.xlsx, a.year, a.replace)
        print(f"Imported {n} students for {a.year} into {a.db}")
    elif a.cmd == "set":
        ensure_year(con, a.year)
        v = None if a.value == "" and a.key in ("total_male", "total_female", "nss_units", "notice_board_date") else a.value
        con.execute(f"UPDATE year_settings SET {a.key}=? WHERE academic_year=?", (v, a.year)); con.commit()
        print(f"{a.year}: {a.key} = {v!r}")
    elif a.cmd == "show":
        print_rows(con.execute("SELECT * FROM year_settings WHERE academic_year=?", (a.year,)))
        print(); print_rows(con.execute("SELECT * FROM v_proforma3 WHERE academic_year=?", (a.year,)))
        print(); print_rows(con.execute("SELECT seq, class, name, remarks FROM v_data_problems WHERE academic_year=?", (a.year,)))
    elif a.cmd == "sql":
        print_rows(con.execute(a.query))
    elif a.cmd == "init":
        print(f"Database ready: {a.db}")


if __name__ == "__main__":
    main()
