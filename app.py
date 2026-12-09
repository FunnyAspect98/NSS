"""NSS volunteer database - web frontend.

Environment variables
  NSS_ADMIN_PASSWORD  password for the first 'admin' account, used only while no user exists yet
  NSS_SECRET_KEY      random string used to sign the login cookie (required in production)
  NSS_DB_PATH       path to the SQLite database (default: data/nss.db)
"""
import csv, datetime, hmac, io, os, secrets, sqlite3, subprocess, sys, tempfile
from functools import wraps


def _load_config_file():
    """Read KEY=VALUE lines from data/config.env (made by setup_pythonanywhere.sh; never committed).
    Real environment variables win over the file."""
    path = os.environ.get("NSS_CONFIG") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "config.env")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())


_load_config_file()   # must run before nss_db is imported (it reads NSS_DB_PATH)

from flask import (Flask, abort, flash, g, redirect, render_template, request, send_file, session,
                   url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import nss_db

HERE = os.path.dirname(os.path.abspath(__file__))
DB_PATH = nss_db.DEFAULT_DB

app = Flask(__name__)
app.secret_key = os.environ.get("NSS_SECRET_KEY") or secrets.token_hex(32)
if not os.environ.get("NSS_SECRET_KEY"):
    print("WARNING: NSS_SECRET_KEY is not set - everyone is logged out whenever the app restarts.", file=sys.stderr)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("NSS_INSECURE_COOKIES") != "1",
                  PERMANENT_SESSION_LIFETIME=datetime.timedelta(hours=8),
                  MAX_CONTENT_LENGTH=20 * 1024 * 1024)

YEAR_LABEL = {"FY": "F.Y.", "SY": "S.Y.", "TY": "T.Y.", "LY": "L.Y."}
BRANCH_LABEL = {"COMP": "Comp. Engg.", "IT": "I.T.", "AI&DS": "AI & DS", "EXTC": "EXTC"}
BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-"]
CASTES = ["SC", "ST", "OBC", "MIN", "GEN"]
SETTING_FIELDS = [  # (column, label, input type, hint, needed on the forms, section)
    ("college_name", "College name", "text", "Full official name", True, "College"),
    ("principal", "Principal's name", "text", "Printed above “Principal” on the forms", True, "College"),
    ("programme_officer", "NSS Programme Officer", "text", "Printed above “NSS Programme Officer”", True, "College"),
    ("programme_officer_2", "Second Programme Officer", "text", "Only if you have one", False, "College"),
    ("programme_officer_3", "Third Programme Officer", "text", "Only if you have 3 units", False, "College"),
    ("place", "Place", "text", "e.g. Mumbai", True, "College"),
    ("total_male", "Boys in the whole college", "number", "All degree students, not only NSS", True, "Numbers for Proforma III"),
    ("total_female", "Girls in the whole college", "number", "All degree students, not only NSS", True, "Numbers for Proforma III"),
    ("nss_units", "Number of NSS units", "number", "Given by the University, usually 1", True, "Numbers for Proforma III"),
    ("notice_board_date", "Date the list was put on the notice board", "date", "Printed on both forms", True, "Numbers for Proforma III"),
    ("college_code", "College code", "text", "From the University, e.g. A06. Used in every VEC number", True, "Advanced (rarely changed)"),
    ("vec_prefix", "VEC number start", "text", "Usually MH 09", True, "Advanced (rarely changed)"),
    ("college_file_no", "College File No", "text", "Leave empty - it is written by hand", False, "Advanced (rarely changed)"),
    ("female_symbol", "Female shown in M/F column as", "text", "F", True, "Advanced (rarely changed)"),
]
STUDENT_FIELDS = ["year_of_study", "branch", "name", "gender", "source_category", "dob", "mobile", "email",
                  "blood_group", "my_bharat", "yoj"]


# ---------------------------------------------------------------- database
def db():
    if "db" not in g:
        g.db = nss_db.connect(DB_PATH)
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    con = g.pop("db", None)
    if con is not None:
        con.close()


with app.app_context():
    nss_db.init(db())


def years():
    return [r["academic_year"] for r in db().execute("SELECT academic_year FROM year_settings ORDER BY 1 DESC")]


def current_year():
    ys = years()
    y = session.get("year")
    return y if y in ys else (ys[0] if ys else None)


# ---------------------------------------------------------------- security
ASSET_VERSION = int(os.path.getmtime(os.path.join(HERE, "static", "style.css")))  # new CSS -> new URL -> no stale cache
ROLE_RANK = {"viewer": 1, "editor": 2, "admin": 3}
OPEN_ENDPOINTS = {"login", "static", "health"}


def bootstrap_admin():
    """First start: create user 'admin' from NSS_ADMIN_PASSWORD if nobody can log in yet."""
    con = db()
    if con.execute("SELECT 1 FROM users WHERE active=1 LIMIT 1").fetchone():
        return
    pw = os.environ.get("NSS_ADMIN_PASSWORD", "")
    if pw:
        con.execute("INSERT OR REPLACE INTO users (username, full_name, role, password_hash) VALUES ('admin', 'Administrator', 'admin', ?)",
                    (generate_password_hash(pw),))
        con.commit()


with app.app_context():
    bootstrap_admin()


def me():
    if "user" not in g:
        uid = session.get("uid")
        g.user = db().execute("SELECT * FROM users WHERE id=? AND active=1", (uid,)).fetchone() if uid else None
    return g.user


def can(role):
    u = me()
    return bool(u) and ROLE_RANK[u["role"]] >= ROLE_RANK[role]


def audit(action, detail=""):
    db().execute("INSERT INTO audit_log (username, action, detail) VALUES (?,?,?)",
                 (me()["username"] if me() else "-", action, detail[:4000]))
    db().commit()


def need_role(role):
    def deco(f):
        @wraps(f)
        def wrapper(*a, **k):
            if not can(role):
                abort(403)
            return f(*a, **k)
        return wrapper
    return deco


@app.before_request
def protect():
    if request.endpoint in OPEN_ENDPOINTS:
        return
    if not me():
        session.clear()
        return redirect(url_for("login", next=request.path))
    if request.method == "POST":
        if not hmac.compare_digest(request.form.get("csrf", ""), session.get("csrf", "")):
            abort(400, "Form expired - go back, reload the page and try again.")


@app.errorhandler(403)
def forbidden(_e):
    return render_template("message.html", title="Not allowed",
                           text="Your account can't do this. Ask an NSS admin to change your role."), 403


@app.context_processor
def inject():
    u = me() if session.get("uid") else None
    return dict(csrf=session.get("csrf", ""), user=u, can=can, asset_v=ASSET_VERSION,
                years=years() if u else [], year=current_year() if u else None)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = db().execute("SELECT * FROM users WHERE username=? AND active=1",
                         (request.form.get("username", "").strip(),)).fetchone()
        if u and check_password_hash(u["password_hash"], request.form.get("password", "")):
            session.clear(); session.permanent = True
            session.update(uid=u["id"], csrf=secrets.token_hex(16))
            g.pop("user", None); audit("login")
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("dashboard"))
        flash("Wrong username or password.", "error")
    no_users = not db().execute("SELECT 1 FROM users WHERE active=1 LIMIT 1").fetchone()
    return render_template("login.html", no_users=no_users)


@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.get("/health")
def health():
    return "ok"


@app.post("/year")
def switch_year():
    if request.form.get("year") in years():
        session["year"] = request.form["year"]
    return redirect(request.referrer or url_for("dashboard"))


def need_year(f):
    @wraps(f)
    def wrapper(*a, **k):
        if not current_year():
            flash("There is no data yet. Import a volunteer list first.", "error")
            return redirect(url_for("import_list"))
        return f(*a, **k)
    return wrapper


# ---------------------------------------------------------------- pages
@app.get("/")
@need_year
def dashboard():
    y = current_year()
    p3 = db().execute("SELECT * FROM v_proforma3 WHERE academic_year=?", (y,)).fetchall()
    tot = {k: sum(r[k] for r in p3) for k in ("m_total", "f_total", "total", "sc", "st", "obc", "min", "gen")}
    problems = db().execute("SELECT * FROM v_data_problems WHERE academic_year=?", (y,)).fetchall()
    missing_bg = db().execute("SELECT COUNT(*) FROM students WHERE academic_year=? AND blood_group IS NULL",
                              (y,)).fetchone()[0]
    ys = db().execute("SELECT * FROM year_settings WHERE academic_year=?", (y,)).fetchone()
    missing = missing_settings(ys)
    steps = [
        dict(title="Check the college details", done=not missing,
             status="All filled in" if not missing else f"{len(missing)} missing: " + ", ".join(missing[:3]) + ("…" if len(missing) > 3 else ""),
             why="Principal, programme officer, college totals and dates are printed on the forms.",
             link=url_for("settings"), button="Open college details"),
        dict(title="Fix student records with mistakes", done=not problems,
             status="Nothing to fix" if not problems else f"{len(problems)} to fix",
             why="Wrong email, impossible date of birth, or a name not written as SURNAME FIRST FATHER MOTHER.",
             link=url_for("students", fix=1), button="Show records to fix"),
        dict(title="Fill in blood groups", done=not missing_bg,
             status="All filled in" if not missing_bg else f"{missing_bg} of {tot['total']} missing",
             why="The Proforma IV list has a blood group column. You can fill a whole class on one page.",
             link=url_for("blood_groups"), button="Fill blood groups"),
        dict(title="Print Proforma III and IV", done=False, status="When the steps above are done",
             why="Open each form and choose Print → Save as PDF (Landscape). That PDF is what you submit.",
             link=url_for("print_hub"), button="Go to print forms"),
    ]
    return render_template("dashboard.html", p3=p3, tot=tot, problems=problems, missing_bg=missing_bg, steps=steps)


def missing_settings(row):
    """Labels of college details that the forms need but are empty or still a placeholder."""
    out = []
    for col, label, _t, _h, needed, _sec in SETTING_FIELDS:
        v = row[col] if row else None
        if needed and (v is None or str(v).strip() in ("", "XXX")):
            out.append(label)
    return out


@app.route("/students/blood-groups", methods=["GET", "POST"])
@need_year
def blood_groups():
    y = current_year()
    if request.method == "POST":
        if not can("editor"):
            abort(403)
        changed = 0
        with db():
            for key, val in request.form.items():
                if key.startswith("bg__") and key[4:].isdigit():
                    val = val if val in BLOOD_GROUPS else None
                    cur = db().execute("UPDATE students SET blood_group=? WHERE id=? AND academic_year=? AND blood_group IS NOT ?",
                                       (val, int(key[4:]), y, val))
                    changed += cur.rowcount
        audit("fill blood groups", f"{y}: {changed} changed ({request.form.get('class', 'all classes')})")
        flash(f"Saved. {changed} blood group{'s' if changed != 1 else ''} updated.", "ok")
        return redirect(url_for("blood_groups", **{"class": request.form.get("class", "")}))
    classes = [r["class"] for r in db().execute(
        "SELECT class FROM v_students WHERE academic_year=? GROUP BY class ORDER BY MIN(year_order), MIN(branch_order)", (y,))]
    cls = request.args.get("class") or (classes[0] if classes else "")
    rows = db().execute("SELECT id, name, blood_group FROM v_students WHERE academic_year=? AND class=? ORDER BY upper(name)",
                        (y, cls)).fetchall()
    left = {r["class"]: r["n"] for r in db().execute(
        "SELECT class, SUM(blood_group IS NULL) AS n FROM v_students WHERE academic_year=? GROUP BY class", (y,))}
    return render_template("blood_groups.html", rows=rows, classes=classes, cls=cls, left=left, blood_groups=BLOOD_GROUPS)


@app.get("/students")
@need_year
def students():
    y = current_year()
    cls, q = request.args.get("class", ""), request.args.get("q", "").strip()
    fix, nobg = bool(request.args.get("fix")), bool(request.args.get("nobg"))
    sql = "SELECT * FROM v_students WHERE academic_year=?"
    args = [y]
    if cls:
        sql += " AND class=?"; args.append(cls)
    if fix:
        sql += " AND remarks <> ''"
    if nobg:
        sql += " AND blood_group IS NULL"
    if q:
        sql += " AND (name LIKE ? OR email LIKE ? OR mobile LIKE ? OR vec_no LIKE ?)"; args += [f"%{q}%"] * 4
    rows = db().execute(sql + " ORDER BY year_order, branch_order, upper(name)", args).fetchall()
    classes = [r["class"] for r in db().execute(
        "SELECT class FROM v_students WHERE academic_year=? GROUP BY class ORDER BY MIN(year_order), MIN(branch_order)", (y,))]
    return render_template("students.html", rows=rows, classes=classes, cls=cls, q=q, fix=fix, nobg=nobg)


def student_form_data():
    d = {f: (request.form.get(f, "").strip() or None) for f in STUDENT_FIELDS}
    if d["name"]:
        d["name"] = " ".join(d["name"].split())
    if d["email"]:
        d["email"] = d["email"].lower()
    return d


def form_options():
    con = db()
    return dict(study_years=[r["code"] for r in con.execute("SELECT code FROM study_years ORDER BY sort_order")],
                branches=[r["name"] for r in con.execute("SELECT name FROM branches ORDER BY sort_order")],
                categories=[r["source"] for r in con.execute("SELECT source FROM category_map ORDER BY rowid")],
                blood_groups=BLOOD_GROUPS)


@app.route("/students/new", methods=["GET", "POST"])
@need_year
@need_role("editor")
def student_new():
    y = current_year()
    s = {"yoj": y, "my_bharat": "YES"}
    if request.method == "POST":
        s = student_form_data()
        try:
            with db():
                seq = db().execute("SELECT COALESCE(MAX(seq),0)+1 FROM students WHERE academic_year=?", (y,)).fetchone()[0]
                cols = ["academic_year", "seq"] + STUDENT_FIELDS
                db().execute(f"INSERT INTO students ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                             [y, seq] + [s[f] for f in STUDENT_FIELDS])
            audit("add student", f"{y} seq {seq}: {s['name']}")
            flash(f"Added {s['name']} (running number {seq}).", "ok")
            return redirect(url_for("students"))
        except sqlite3.IntegrityError as e:
            flash(f"Not saved: {e}", "error")
    return render_template("student_form.html", s=s, new=True, **form_options())


@app.route("/students/<int:sid>", methods=["GET", "POST"])
@need_year
def student_edit(sid):
    row = db().execute("SELECT * FROM v_students WHERE id=?", (sid,)).fetchone() or abort(404)
    s = dict(row)
    if request.method == "POST":
        if not can("editor"):
            abort(403)
        s.update(student_form_data())
        try:
            with db():
                db().execute(f"UPDATE students SET {', '.join(f + '=?' for f in STUDENT_FIELDS)} WHERE id=?",
                             [s[f] for f in STUDENT_FIELDS] + [sid])
            audit("edit student", f"id {sid}: " + ", ".join(f"{f}={s[f]}" for f in STUDENT_FIELDS))
            flash(f"Saved {s['name']}.", "ok")
            return redirect(url_for("students", **{"class": request.args.get("back_class", "")}))
        except sqlite3.IntegrityError as e:
            flash(f"Not saved: {e}", "error")
    return render_template("student_form.html", s=s, new=False, **form_options())


@app.post("/students/<int:sid>/delete")
@need_role("editor")
def student_delete(sid):
    row = db().execute("SELECT name FROM students WHERE id=?", (sid,)).fetchone() or abort(404)
    with db():
        db().execute("DELETE FROM students WHERE id=?", (sid,))
    audit("remove student", f"id {sid}: {row['name']}")
    flash(f"Removed {row['name']}. Other students keep their VEC numbers.", "ok")
    return redirect(url_for("students"))


@app.route("/settings", methods=["GET", "POST"])
@need_year
def settings():
    y = current_year()
    if request.method == "POST":
        if not can("editor"):
            abort(403)
        vals = {}
        for col, _label, typ, *_ in SETTING_FIELDS:
            v = request.form.get(col, "").strip()
            vals[col] = (int(v) if v.isdigit() else None) if typ == "number" else (v or None if typ == "date" else v)
        try:
            with db():
                db().execute(f"UPDATE year_settings SET {', '.join(c + '=?' for c in vals)} WHERE academic_year=?",
                             list(vals.values()) + [y])
            audit("edit settings", f"{y}: {vals}")
            flash("College details saved.", "ok")
        except sqlite3.IntegrityError as e:
            flash(f"Not saved: {e}", "error")
        return redirect(url_for("settings"))
    row = db().execute("SELECT * FROM year_settings WHERE academic_year=?", (y,)).fetchone()
    sections = {}
    for f in SETTING_FIELDS:
        sections.setdefault(f[5], []).append(f)
    return render_template("settings.html", row=row, sections=sections, missing=missing_settings(row))


@app.route("/categories", methods=["GET", "POST"])
def categories():
    if request.method == "POST":
        if not can("editor"):
            abort(403)
        try:
            with db():
                for r in db().execute("SELECT source FROM category_map").fetchall():
                    c = request.form.get(f"caste__{r['source']}")
                    if c in CASTES:
                        db().execute("UPDATE category_map SET caste=? WHERE source=?", (c, r["source"]))
                new, newc = request.form.get("new_source", "").strip(), request.form.get("new_caste")
                if new and newc in CASTES:
                    db().execute("INSERT INTO category_map (source, caste, note) VALUES (?,?,?)",
                                 (new, newc, request.form.get("new_note", "").strip()))
            audit("edit categories", str(dict(request.form)))
            flash("Category mapping saved.", "ok")
        except sqlite3.IntegrityError as e:
            flash(f"Not saved: {e}", "error")
        return redirect(url_for("categories"))
    rows = db().execute("""SELECT c.*, (SELECT COUNT(*) FROM students s WHERE trim(s.source_category)=c.source
                           COLLATE NOCASE) AS used FROM category_map c ORDER BY rowid""").fetchall()
    unmapped = db().execute("""SELECT DISTINCT source_category FROM v_students WHERE caste='CHECK'""").fetchall()
    return render_template("categories.html", rows=rows, castes=CASTES, unmapped=unmapped)


# ---------------------------------------------------------------- printable proformas
def proforma_classes(y):
    """Every year-of-study present this year x every branch, in form order (zero rows included)."""
    con = db()
    yrs = [r["code"] for r in con.execute("""SELECT DISTINCT y.code FROM students s JOIN study_years y
                                             ON y.code=s.year_of_study WHERE s.academic_year=? ORDER BY y.sort_order""", (y,))]
    brs = con.execute("SELECT short FROM branches ORDER BY sort_order").fetchall()
    counts = {r["class"]: r for r in con.execute("SELECT * FROM v_proforma3 WHERE academic_year=?", (y,))}
    out = []
    for yc in yrs:
        for b in brs:
            cls = f"{yc} {b['short']}"
            out.append(dict(cls=cls, label=f"{YEAR_LABEL.get(yc, yc)} {BRANCH_LABEL.get(b['short'], b['short'])}",
                            c=counts.get(cls)))
    return out


def fmt_date(iso, fmt="%d/%m/%Y"):
    return datetime.date.fromisoformat(iso).strftime(fmt) if iso else "__________"


@app.get("/help")
def help_page():
    return render_template("help.html")


@app.get("/print")
@need_year
def print_hub():
    y = current_year()
    p3 = db().execute("SELECT * FROM v_proforma3 WHERE academic_year=?", (y,)).fetchall()
    return render_template("print_hub.html", p3=p3)


@app.get("/admin")
@need_role("admin")
def admin_hub():
    n_users = db().execute("SELECT COUNT(*) FROM users WHERE active=1").fetchone()[0]
    return render_template("admin.html", n_users=n_users)


@app.get("/print/proforma3")
@need_year
def print_p3():
    y = current_year()
    rows = proforma_classes(y)
    keys = ["m_sc", "m_st", "m_obc", "m_min", "m_gen", "m_total", "f_sc", "f_st", "f_obc", "f_min", "f_gen",
            "f_total", "sc", "st", "obc", "min", "gen", "total"]
    totals = {k: sum((r["c"][k] if r["c"] else 0) for r in rows) for k in keys}
    ys = db().execute("SELECT * FROM year_settings WHERE academic_year=?", (y,)).fetchone()
    return render_template("print_p3.html", rows=rows, keys=keys, t=totals, ys=ys,
                           year_label=y.replace("-", " - "), notice=fmt_date(ys["notice_board_date"]))


@app.get("/print/proforma4")
@need_year
def print_p4():
    y = current_year()
    only = request.args.get("class")
    rows = db().execute("SELECT * FROM v_proforma4 WHERE academic_year=? ORDER BY year_order, branch_order, sr_no",
                        (y,)).fetchall()
    blocks = {}
    for r in rows:
        if not only or r["class"] == only:
            blocks.setdefault(r["class"], []).append(r)
    counts = {r["class"]: r for r in db().execute("SELECT * FROM v_proforma3 WHERE academic_year=?", (y,))}
    ys = db().execute("SELECT * FROM year_settings WHERE academic_year=?", (y,)).fetchone()
    return render_template("print_p4.html", blocks=blocks, counts=counts, ys=ys, year_label=y.replace("-", " - "),
                           notice=fmt_date(ys["notice_board_date"], "%d/%m/%y"))


# ---------------------------------------------------------------- import / export
@app.route("/import", methods=["GET", "POST"])
@need_role("admin")
def import_list():
    if request.method == "POST":
        f, y = request.files.get("file"), request.form.get("year", "").strip()
        if not f or not f.filename.lower().endswith(".xlsx"):
            flash("Choose the volunteer list as an .xlsx file.", "error")
        elif len(y) != 9 or y[4] != "-" or not (y[:4] + y[5:]).isdigit():
            flash("Academic year must look like 2026-2027.", "error")
        else:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "list.xlsx"); f.save(path)
                try:
                    have = db().execute("SELECT COUNT(*) FROM students WHERE academic_year=?", (y,)).fetchone()[0]
                    if have and not request.form.get("replace"):
                        raise ValueError(f"{y} already has {have} students. Tick 'replace' to import again.")
                    n = nss_db.import_list(db(), path, y, replace=bool(request.form.get("replace")))
                    session["year"] = y
                    audit("import list", f"{y}: {n} students from {f.filename}")
                    flash(f"Imported {n} students for {y}. Check Settings for this year.", "ok")
                    return redirect(url_for("dashboard"))
                except (ValueError, SystemExit, sqlite3.Error, KeyError, IndexError) as e:
                    db().rollback()
                    flash(f"Import failed: {e}", "error")
    return render_template("import.html")


@app.get("/download/excel")
@need_year
def download_excel():
    y = current_year()
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "proforma.xlsx")
        r = subprocess.run([sys.executable, os.path.join(HERE, "build_proforma.py"), DB_PATH, y, out],
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            flash("Could not build the Excel file: " + (r.stderr.strip().splitlines() or ["unknown error"])[-1], "error")
            return redirect(url_for("dashboard"))
        data = io.BytesIO(open(out, "rb").read())
    return send_file(data, as_attachment=True, download_name=f"PROFORMA 3 AND 4 {y}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/download/csv")
@need_year
def download_csv():
    y = current_year()
    cur = db().execute("""SELECT seq, vec_no, class, name, gender, caste, source_category, dob, dob_raw, mobile, email,
                          blood_group, my_bharat, yoj, remarks FROM v_students WHERE academic_year=?
                          ORDER BY year_order, branch_order, upper(name)""", (y,))
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow([d[0] for d in cur.description]); w.writerows(cur.fetchall())
    return send_file(io.BytesIO(buf.getvalue().encode("utf-8-sig")), as_attachment=True,
                     download_name=f"NSS volunteers {y}.csv", mimetype="text/csv")


@app.get("/download/database")
@need_role("admin")
def download_database():
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "nss.db")
        dst = sqlite3.connect(out); db().backup(dst); dst.close()   # consistent copy even while in use
        data = io.BytesIO(open(out, "rb").read())
    return send_file(data, as_attachment=True, mimetype="application/x-sqlite3",
                     download_name=f"nss-backup-{datetime.date.today().isoformat()}.db")


@app.post("/restore")
@need_role("admin")
def restore_database():
    f = request.files.get("file")
    if not f or not request.form.get("confirm"):
        flash("Choose a .db file and tick the confirmation box.", "error")
        return redirect(url_for("import_list"))
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "upload.db"); f.save(path)
        try:
            src = sqlite3.connect(path)
            n = src.execute("SELECT COUNT(*) FROM students").fetchone()[0]
            src.execute("SELECT academic_year FROM year_settings").fetchall()
        except sqlite3.Error:
            flash("That file is not an NSS database.", "error")
            return redirect(url_for("import_list"))
        con = g.pop("db", None)
        if con is not None:
            con.close()
        dst = sqlite3.connect(DB_PATH); src.backup(dst); dst.close(); src.close()
    nss_db.init(db()); g.pop("user", None)
    bootstrap_admin()          # a backup without users would otherwise lock everyone out
    flash(f"Database replaced from the uploaded file ({n} student rows).", "ok")
    return redirect(url_for("dashboard"))


# ---------------------------------------------------------------- SQL console
SQL_ROW_LIMIT = 1000
SQL_TIME_LIMIT = 10          # seconds
BACKUPS_KEPT = 50
# SQLite authorizer action codes (fixed by SQLite itself; spelled out so any Python 3.8+ works)
SQLITE_OK, SQLITE_DENY, SQLITE_IGNORE = 0, 1, 2
OP = dict(CREATE_INDEX=1, CREATE_TABLE=2, CREATE_TEMP_INDEX=3, CREATE_TEMP_TABLE=4, CREATE_TEMP_TRIGGER=5,
          CREATE_TEMP_VIEW=6, CREATE_TRIGGER=7, CREATE_VIEW=8, DELETE=9, DROP_INDEX=10, DROP_TABLE=11,
          DROP_TEMP_INDEX=12, DROP_TEMP_TABLE=13, DROP_TEMP_TRIGGER=14, DROP_TEMP_VIEW=15, DROP_TRIGGER=16,
          DROP_VIEW=17, INSERT=18, PRAGMA=19, READ=20, TRANSACTION=22, UPDATE=23, ATTACH=24, DETACH=25,
          ALTER_TABLE=26, REINDEX=27, ANALYZE=28, CREATE_VTABLE=29, DROP_VTABLE=30, SAVEPOINT=32)
WRITE_OPS = {OP["INSERT"], OP["UPDATE"], OP["DELETE"]}
DDL_OPS = {v for k, v in OP.items() if k.startswith(("CREATE_", "DROP_")) or k in ("ALTER_TABLE", "REINDEX", "ANALYZE")}
NEVER_OPS = {OP["ATTACH"], OP["DETACH"], OP["TRANSACTION"], OP["SAVEPOINT"]}
SAFE_PRAGMAS = {"table_info", "table_xinfo", "table_list", "index_list", "index_info", "foreign_key_list"}
PROTECTED_TABLES = {"users", "audit_log", "saved_queries"}  # changed only through the app pages


class SqlRefused(Exception):
    pass


def allow_all(*_args):
    """Used instead of set_authorizer(None), which Python 3.10 (PythonAnywhere) does not support."""
    return SQLITE_OK


def make_authorizer(role, found):
    def auth(op, a1, a2, _dbname, _trigger):
        if op in NEVER_OPS:
            found.add("never"); return SQLITE_DENY
        if op == OP["PRAGMA"]:
            if (a1 or "").lower() in SAFE_PRAGMAS:
                return SQLITE_OK
            found.add("never"); return SQLITE_DENY
        if op == OP["READ"] and (a1 or "").lower() == "users" and (a2 or "").lower() == "password_hash":
            return SQLITE_IGNORE                      # the column reads as NULL
        if op in WRITE_OPS:
            if (a1 or "").lower() in PROTECTED_TABLES:
                found.add("protected"); return SQLITE_DENY
            found.add("write")
            return SQLITE_OK if ROLE_RANK[role] >= ROLE_RANK["editor"] else SQLITE_DENY
        if op in DDL_OPS:
            if (a1 or "").lower() in PROTECTED_TABLES:
                found.add("protected"); return SQLITE_DENY
            found.add("ddl")
            return SQLITE_OK if role == "admin" else SQLITE_DENY
        return SQLITE_OK
    return auth


def snapshot_db(reason):
    folder = os.path.join(os.path.dirname(os.path.abspath(DB_PATH)), "backups")
    os.makedirs(folder, exist_ok=True)
    name = os.path.join(folder, f"nss-{datetime.datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}.db")
    dst = sqlite3.connect(name); db().backup(dst); dst.close()
    old = sorted(f for f in os.listdir(folder) if f.endswith(".db"))
    for f in old[:-BACKUPS_KEPT]:
        os.remove(os.path.join(folder, f))
    return os.path.basename(name)


def run_sql(sql, role):
    """Run ONE statement. Returns (columns, rows, truncated, changed_rows, kind)."""
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise SqlRefused("Write a query first.")
    found = set()
    # 1. Check what the statement would do, without running it (EXPLAIN only prepares it)
    probe = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    probe.set_authorizer(make_authorizer("admin", found))
    try:
        probe.execute("EXPLAIN " + sql)
    except sqlite3.Error as e:
        if "never" in found:
            raise SqlRefused("ATTACH, PRAGMA (other than table_info/table_list...), BEGIN/COMMIT and SAVEPOINT are not allowed here.")
        if "protected" in found:
            raise SqlRefused("users, audit_log and saved_queries can only be changed through the app's own pages.")
        raise
    finally:
        probe.close()
    kind = "ddl" if "ddl" in found else "write" if "write" in found else "read"
    if kind == "write" and not can("editor"):
        raise SqlRefused("Your role is viewer: you can run SELECT queries only. Ask an admin for editor access to change data.")
    if kind == "ddl" and not can("admin"):
        raise SqlRefused("Only admins can create, drop or alter tables, views or indexes.")
    # 2. Run it
    if kind == "read":
        con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, isolation_level=None)
        con.execute("PRAGMA query_only = ON")
    else:
        snapshot_db(kind)
        con = sqlite3.connect(DB_PATH, isolation_level=None)   # we control the transaction ourselves
        con.execute("PRAGMA foreign_keys = ON")
    con.execute("BEGIN")
    con.set_authorizer(make_authorizer(role, set()))
    deadline = datetime.datetime.now() + datetime.timedelta(seconds=SQL_TIME_LIMIT)
    con.set_progress_handler(lambda: 1 if datetime.datetime.now() > deadline else 0, 20000)
    try:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = cur.fetchmany(SQL_ROW_LIMIT + 1) if cols else []
        changed = con.total_changes if kind != "read" else 0
        con.set_authorizer(allow_all); con.execute("COMMIT")
    except sqlite3.Error as e:
        con.set_authorizer(allow_all); con.execute("ROLLBACK")
        if "interrupted" in str(e):
            raise SqlRefused(f"The query took longer than {SQL_TIME_LIMIT} seconds and was stopped.")
        raise
    finally:
        con.close()
    return cols, rows[:SQL_ROW_LIMIT], len(rows) > SQL_ROW_LIMIT, changed, kind


def schema_info():
    out = []
    for r in db().execute("SELECT name, type FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY type DESC, name"):
        cols = [c["name"] for c in db().execute(f'PRAGMA table_info("{r["name"]}")')]
        if r["name"] == "users":
            cols = [c for c in cols if c != "password_hash"]
        out.append(dict(name=r["name"], type=r["type"], cols=cols))
    return out


@app.route("/sql", methods=["GET", "POST"])
def sql_console():
    sql = request.values.get("sql", "")
    result, title = None, ""
    if request.method == "GET" and request.args.get("saved"):
        q = db().execute("SELECT * FROM saved_queries WHERE id=?", (request.args["saved"],)).fetchone()
        sql, title = (q["sql"], q["title"]) if q else ("", "")
        # One click runs a report straight away - but only if it just reads data.
        if q and sql.lstrip().upper().startswith(("SELECT", "PRAGMA")):
            try:
                cols, rows, truncated, changed, kind = run_sql(sql, "viewer")
                audit("sql read", sql + f"  -- {len(rows)} row(s)")
                result = dict(cols=cols, rows=rows, truncated=truncated, changed=0, kind="read")
            except SqlRefused as e:
                result = dict(error=str(e))
            except sqlite3.Error as e:
                result = dict(error=f"SQL error: {e}")
    action = request.form.get("action")
    if request.method == "POST" and action == "save":
        title = request.form.get("title", "").strip()
        if title and sql.strip():
            db().execute("INSERT INTO saved_queries (title, sql, created_by) VALUES (?,?,?)", (title, sql.strip(), me()["username"]))
            db().commit(); audit("save query", title); flash(f"Saved “{title}” for everyone.", "ok")
        else:
            flash("Give the query a title to save it.", "error")
    elif request.method == "POST" and action == "delete_saved":
        q = db().execute("SELECT * FROM saved_queries WHERE id=?", (request.form.get("id"),)).fetchone()
        if q and (q["created_by"] == me()["username"] or can("admin")):
            db().execute("DELETE FROM saved_queries WHERE id=?", (q["id"],)); db().commit()
            audit("delete saved query", q["title"]); flash("Saved query removed.", "ok")
        else:
            flash("You can only remove queries you saved (admins can remove any).", "error")
    elif request.method == "POST" and action in ("run", "csv"):
        try:
            cols, rows, truncated, changed, kind = run_sql(sql, me()["role"])
            audit("sql " + kind, sql + (f"  -- {changed} row(s) changed" if kind != "read" else f"  -- {len(rows)} row(s)"))
            if action == "csv" and cols:
                buf = io.StringIO(); w = csv.writer(buf); w.writerow(cols); w.writerows(rows)
                return send_file(io.BytesIO(buf.getvalue().encode("utf-8-sig")), as_attachment=True,
                                 download_name=f"query-{datetime.datetime.now():%Y%m%d-%H%M}.csv", mimetype="text/csv")
            result = dict(cols=cols, rows=rows, truncated=truncated, changed=changed, kind=kind)
        except SqlRefused as e:
            result = dict(error=str(e))
        except sqlite3.Error as e:
            result = dict(error=f"SQL error: {e}")
    saved = db().execute("SELECT * FROM saved_queries ORDER BY title").fetchall()
    return render_template("sql.html", sql=sql, result=result, saved=saved, schema=schema_info(), title=title,
                           limit=SQL_ROW_LIMIT, time_limit=SQL_TIME_LIMIT)


# ---------------------------------------------------------------- users & audit (admin)
@app.route("/users", methods=["GET", "POST"])
@need_role("admin")
def users():
    if request.method == "POST":
        f = request.form
        try:
            if f.get("action") == "add":
                uname, pw = f.get("username", "").strip(), f.get("password", "")
                if not uname or len(pw) < 8:
                    raise ValueError("Username is required and the password needs at least 8 characters.")
                db().execute("INSERT INTO users (username, full_name, department, role, password_hash) VALUES (?,?,?,?,?)",
                             (uname, f.get("full_name", "").strip(), f.get("department", "").strip(), f.get("role"),
                              generate_password_hash(pw)))
                audit("add user", f"{uname} ({f.get('role')}, {f.get('department', '')})")
                flash(f"Added {uname}. Give them their password in person, not by email.", "ok")
            elif f.get("action") == "update":
                uid = int(f.get("id")); role, active = f.get("role"), 1 if f.get("active") else 0
                admins = db().execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1 AND id<>?", (uid,)).fetchone()[0]
                if admins == 0 and (role != "admin" or not active):
                    raise ValueError("Keep at least one active admin.")
                db().execute("UPDATE users SET full_name=?, department=?, role=?, active=? WHERE id=?",
                             (f.get("full_name", "").strip(), f.get("department", "").strip(), role, active, uid))
                if f.get("password"):
                    if len(f["password"]) < 8:
                        raise ValueError("The new password needs at least 8 characters.")
                    db().execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(f["password"]), uid))
                audit("update user", f"id {uid}: role={role} active={active}" + (" password reset" if f.get("password") else ""))
                flash("User updated.", "ok")
            db().commit()
        except (ValueError, sqlite3.IntegrityError) as e:
            db().rollback(); flash(f"Not saved: {e}", "error")
        return redirect(url_for("users"))
    rows = db().execute("SELECT id, username, full_name, department, role, active, created_at FROM users ORDER BY active DESC, department, username").fetchall()
    return render_template("users.html", rows=rows)


@app.route("/account", methods=["GET", "POST"])
def account():
    if request.method == "POST":
        if not check_password_hash(me()["password_hash"], request.form.get("current", "")):
            flash("Current password is wrong.", "error")
        elif len(request.form.get("new", "")) < 8:
            flash("The new password needs at least 8 characters.", "error")
        else:
            db().execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(request.form["new"]), me()["id"]))
            db().commit(); audit("change own password"); flash("Password changed.", "ok")
        return redirect(url_for("account"))
    return render_template("account.html")


@app.get("/audit")
@need_role("admin")
def audit_page():
    who = request.args.get("user", "")
    rows = db().execute("SELECT * FROM audit_log WHERE (?='' OR username=?) ORDER BY id DESC LIMIT 500", (who, who)).fetchall()
    names = [r["username"] for r in db().execute("SELECT DISTINCT username FROM audit_log ORDER BY 1")]
    return render_template("audit.html", rows=rows, names=names, who=who)


@app.template_filter("dmy")
def dmy(iso):
    return datetime.date.fromisoformat(iso).strftime("%d/%m/%Y") if iso else ""


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", port=int(os.environ.get("PORT", 5000)))
