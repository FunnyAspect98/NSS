import sys, re, datetime
import openpyxl
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.formatting.rule import FormulaRule
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.comments import Comment

import sqlite3
DB, YEAR, OUT = sys.argv[1], sys.argv[2], sys.argv[3]   # database file, academic year (e.g. 2026-2027), output .xlsx

con = sqlite3.connect(DB); con.row_factory = sqlite3.Row
ys = con.execute("SELECT * FROM year_settings WHERE academic_year=?", (YEAR,)).fetchone()
if ys is None:
    sys.exit(f"No settings for {YEAR} in {DB}")
rows = []
for r in con.execute("""SELECT * FROM v_students WHERE academic_year=?
                        ORDER BY year_order, branch_order, upper(name)""", (YEAR,)):
    dob = datetime.date.fromisoformat(r["dob"]) if r["dob"] and r["dob"] <= "2012-12-31" else (r["dob_raw"] or "")
    mob = r["mobile"] or ""
    rows.append(dict(seq=r["seq"], orig=r["original_sr"], name=r["name"], gender=r["gender"], dob=dob,
                     year=r["year_of_study"], branch=r["branch"], email=r["email"] or "",
                     mobile=int(mob) if mob.isdigit() else (mob or None), cat=r["source_category"],
                     bg=r["blood_group"], my_bharat=r["my_bharat"], yoj=r["yoj"], remarks=r["remarks"]))
if not rows:
    sys.exit(f"No students for {YEAR} in {DB}")
BRANCHES = [(r["name"], r["short"]) for r in con.execute("SELECT * FROM branches ORDER BY sort_order")]
BR_SHORT = dict(BRANCHES)
cat_map = [(r["source"], r["caste"], r["note"] or "") for r in con.execute("SELECT * FROM category_map ORDER BY rowid")]

# ---------- styles ----------
F = "Times New Roman"
def font(b=False, sz=10, color=None): return Font(name=F, bold=b, size=sz, color=color)
thin = Side(style="thin"); med = Side(style="medium")
BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
HEAD_FILL = PatternFill("solid", fgColor="D9E1F2")
INPUT_FILL = PatternFill("solid", fgColor="FFFF00")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center")
BLUE = "0000FF"

wb = openpyxl.Workbook()

# ---------- Settings ----------
st = wb.active; st.title = "Settings"
st["A1"] = "PROFORMA IV – SETTINGS"; st["A1"].font = font(True, 14)
st["A2"] = f"Generated from the NSS database ({YEAR}). Edits made in this workbook are lost on the next rebuild: change the database instead."
st["A2"].font = font(sz=10, color="808080")
ND = "Change it in the database (year_settings), not here."
settings = [
    ("College Name", ys["college_name"], ND),
    ("College File No", ys["college_file_no"], "Blank on purpose - the File No is written by hand."),
    ("VEC Prefix (State + District)", ys["vec_prefix"], ND),
    ("College Code (in VEC No)", ys["college_code"], ND),
    ("Academic Year", YEAR.replace("-", " - "), ""),
    ("Displayed on Notice Board", datetime.date.fromisoformat(ys["notice_board_date"]) if ys["notice_board_date"] else None, ND),
    ("Principal Name", ys["principal"], ND),
    ("NSS Programme Officer", ys["programme_officer"], ND),
    ("Female shown in M/F column as", ys["female_symbol"], ND),
    ("Total Students in College – Male", ys["total_male"], ND),
    ("Total Students in College – Female", ys["total_female"], ND),
    ("No. of NSS Units allocated", ys["nss_units"], ND),
    ("Programme Officer 2", ys["programme_officer_2"], ND),
    ("Programme Officer 3", ys["programme_officer_3"], ND),
    ("Place", ys["place"], ND),
]
for i, (k, v, note) in enumerate(settings, start=4):
    st.cell(i, 1, k).font = font(True)
    c = st.cell(i, 2, v); c.font = font(color=BLUE); c.fill = INPUT_FILL; c.border = BOX
    if isinstance(v, datetime.date): c.number_format = r"dd\/mm\/yyyy"
    st.cell(i, 3, note).font = font(sz=9, color="808080")
S = {k: f"Settings!$B${i}" for i, (k, _, _) in enumerate(settings, start=4)}
st.column_dimensions["A"].width = 32; st.column_dimensions["B"].width = 40; st.column_dimensions["C"].width = 75
r0 = 4 + len(settings) + 1
st.cell(r0, 1, "HOW IT WORKS").font = font(True, 12)
for j, t in enumerate([
    "1. The master data is the SQLite database nss.db (tables: students, year_settings, category_map, branches).",
    "2. This workbook is GENERATED from it. Download it again from the NSS web app (or run the Windows scripts) after changing the database.",
    "3. 'Database' sheet = the students of this year as stored in the database, with Proforma castes and VEC numbers worked out.",
    "4. 'Proforma IV' holds every class one below the other (each prints on its own page).",
    "5. VEC No = Prefix + College Code + joining year (from Y.O.J) + the student's running number (seq) in the database.",
    "6. 'Proforma III' is the University consolidated report, with a check against the submitted .docx below it.",
    "7. Rows with a note in 'Remarks' have data problems to fix in the database before submission.",
], start=r0 + 1):
    st.cell(j, 1, t).font = font()

# ---------- Lists ----------
ls = wb.create_sheet("Lists")
ls["A1"] = "Source Category"; ls["B1"] = "Proforma Caste"; ls["C1"] = "Note"
for i, (a, b, n) in enumerate(cat_map, start=2):
    ls.cell(i, 1, a); c = ls.cell(i, 2, b); c.font = font(color=BLUE); c.fill = INPUT_FILL; ls.cell(i, 3, n)
CAT_RANGE = f"Lists!$A$2:$B${1 + len(cat_map) + 10}"  # room for 10 more
ls["E1"] = "Branch (source)"; ls["F1"] = "Short"
for i, (b, s) in enumerate(BRANCHES, start=2):
    ls.cell(i, 5, b); c = ls.cell(i, 6, s); c.font = font(color=BLUE); c.fill = INPUT_FILL
BR_RANGE = f"Lists!$E$2:$F${1 + len(BRANCHES) + 6}"
for c in ("A1", "B1", "C1", "E1", "F1"):
    ls[c].font = font(True); ls[c].fill = HEAD_FILL
for col, w in zip("ABCDEF", (18, 16, 45, 3, 40, 10)):
    ls.column_dimensions[col].width = w

# ---------- Database ----------
db = wb.create_sheet("Database", 1)
heads = ["Seq", "VEC No", "Class", "Year", "Branch", "Name (SURNAME FIRST FATHER MOTHER)", "Gender (M/F)",
         "Source Category", "Proforma Caste", "Date of Birth", "Mobile No", "Email", "Blood Group",
         "Registered on MY BHARAT (YES/NO)", "Y.O.J NSS", "Original Sr", "Remarks", "Class Rank", "Key"]
for j, h in enumerate(heads, 1):
    c = db.cell(1, j, h); c.font = font(True); c.fill = HEAD_FILL; c.alignment = CENTER; c.border = BOX
for col in (13, 14, 15):
    db.cell(1, col).fill = INPUT_FILL
for i, d in enumerate(rows, start=2):
    remarks = [x for x in d["remarks"].split("; ") if x]
    vals = [d["seq"],
            f'=IF(F{i}="","",{S["VEC Prefix (State + District)"]}&" "&{S["College Code (in VEC No)"]}&" "&MID(O{i},3,2)&" "&TEXT(A{i},"000"))',
            f'=IF(F{i}="","",D{i}&" "&IFERROR(VLOOKUP(E{i},{BR_RANGE},2,FALSE),E{i}))',
            d["year"], d["branch"], d["name"], d["gender"], d["cat"],
            f'=IF(H{i}="","",IFERROR(VLOOKUP(TRIM(H{i}),{CAT_RANGE},2,FALSE),"CHECK"))',
            d["dob"], d["mobile"], d["email"].upper(), d["bg"], d["my_bharat"], d["yoj"],
            d["orig"], "; ".join(remarks),
            f'=IF(C{i}="","",COUNTIF(C$2:C{i},C{i}))',
            f'=IF(C{i}="","",C{i}&"#"&R{i})']
    for j, v in enumerate(vals, 1):
        c = db.cell(i, j, v); c.font = font(); c.border = BOX
    db.cell(i, 10).number_format = r"dd\/mm\/yyyy"
    db.cell(i, 11).number_format = "0"
    for col in (13, 14, 15):
        db.cell(i, col).fill = INPUT_FILL; db.cell(i, col).font = font(color=BLUE)
    if remarks:
        db.cell(i, 17).font = font(True, color="C00000")
N = len(rows); LAST = N + 1
dv_bg = DataValidation(type="list", formula1='"A+,A-,B+,B-,O+,O-,AB+,AB-"', allow_blank=True)
dv_yn = DataValidation(type="list", formula1='"YES,NO"', allow_blank=True)
dv_g = DataValidation(type="list", formula1='"M,F"', allow_blank=True)
for dv, rng in ((dv_bg, f"M2:M{LAST + 200}"), (dv_yn, f"N2:N{LAST + 200}"), (dv_g, f"G2:G{LAST + 200}")):
    db.add_data_validation(dv); dv.add(rng)
db.freeze_panes = "C2"
db.auto_filter.ref = f"A1:S{LAST}"
for col, w in zip("ABCDEFGHIJKLMNOPQRS", (5, 18, 11, 5, 34, 40, 8, 13, 9, 12, 12, 36, 7, 12, 10, 8, 40, 7, 12)):
    db.column_dimensions[col].width = w
db.row_dimensions[1].height = 42
db["S1"].comment = Comment("Helper: Class#Rank, used by the P4 sheets to find each row.", "Builder")

DBR = lambda col: f"Database!${col}$2:${col}${LAST + 200}"

# ---------- Class list ----------
classes = []
for d in rows:
    cl = f'{d["year"]} {BR_SHORT[d["branch"]]}'
    if cl not in classes: classes.append(cl)
count = {c: sum(1 for d in rows if f'{d["year"]} {BR_SHORT[d["branch"]]}' == c) for c in classes}

def zone(ws, rng, value):
    ws.merge_cells(rng)
    c = ws[rng.split(":")[0]]
    c.value = value; c.font = font(True)
    c.alignment = Alignment(horizontal="center", vertical="center", shrink_to_fit=True)

# ---------- Proforma III (University consolidated report) ----------
L = openpyxl.utils.get_column_letter
CATS = ["SC", "ST", "OBC", "MIN", "GEN"]
P3_CLASSES = [("S.Y. Comp. Engg.", "SY COMP"), ("S.Y. I.T.", "SY IT"), ("S.Y. AI & DS", "SY AI&DS"), ("S.Y. EXTC", "SY EXTC"),
              ("T.Y. Comp. Engg.", "TY COMP"), ("T.Y. I.T.", "TY IT"), ("T.Y. AI & DS", "TY AI&DS"), ("T.Y. EXTC", "TY EXTC"),
              ("L.Y. Comp. Engg.", "LY COMP"), ("L.Y. I.T.", "LY IT"), ("L.Y. AI & DS", "LY AI&DS"), ("L.Y. EXTC", "LY EXTC")]
# Figures typed in "3. Performa III Enrollment Consolidated Report (2).docx" (user's file), for the verification block
DOC = [[0,0,1,0,5,6, 0,0,1,2,4,7], [0,1,0,0,2,3, 0,0,0,0,0,0], [0,0,0,2,5,7, 0,0,1,2,8,11], [1,0,2,0,9,12, 1,0,4,1,7,13],
       [0,0,0,1,3,4, 0,0,0,0,1,1], [0,0,2,2,2,6, 0,0,0,0,3,3], [0,0,2,1,5,8, 0,0,2,1,4,7], [0,0,2,0,4,6, 0,0,3,0,1,4],
       [0]*12, [0]*12, [0]*12, [1,0,0,0,1,2, 0,0,0,0,0,0]]
DOC = [r + [r[i] + r[i + 6] for i in range(6)] for r in DOC]

p3 = wb.create_sheet("Proforma III", 2)
def cell(ref, v, b=False, sz=10, al=None):
    p3[ref] = v; p3[ref].font = font(b, sz)
    if al: p3[ref].alignment = al
def blank(key, w=8):
    return f'IF({S[key]}="","{"_" * w}",{S[key]})'
cell("T1", f'="College File No:- "&{S["College File No"]}', True, al=Alignment(horizontal="right"))
for r, t in [(2, "PROFORMA - III"), (3, "UNIVERSITY OF MUMBAI, NATIONAL SERVICE SCHEME"),
             (4, "CONSOLIDATED REPORT OF THE ENROLLMENT"), (5, f'="DURING THE YEAR "&{S["Academic Year"]}')]:
    p3.merge_cells(f"A{r}:T{r}"); cell(f"A{r}", t, True, 13 if r == 2 else 11, Alignment(horizontal="center"))
p3.merge_cells("A6:T6"); cell("A6", f'="Name of the College:- "&{S["College Name"]}', True)
p3.merge_cells("A7:T7")
cell("A7", f'="Total no. of Students in Degree College :- Male "&{blank("Total Students in College – Male")}'
           f'&"   Female "&{blank("Total Students in College – Female")}'
           f'&"   Total "&IF(OR({S["Total Students in College – Male"]}="",{S["Total Students in College – Female"]}=""),"________",'
           f'{S["Total Students in College – Male"]}+{S["Total Students in College – Female"]})', True)
p3.merge_cells("A8:T8")
cell("A8", f'="Number of allocated NSS Unit(s) :- "&{blank("No. of NSS Units allocated", 5)}'
           f'&"     The Enrolment list displayed on the notice board on (Date) "&TEXT({S["Displayed on Notice Board"]},"dd/mm/yyyy")', True)
p3.merge_cells("A9:T9")
cell("A9", "Name of the NSS Programme Officer/s- (ONE & TWO UNITS – TWO PO's, and THREE UNITS- THREE PO's- at least One FEMALE PO in UNIT)", True)
p3.merge_cells("A10:T10")
cell("A10", f'="1. "&{S["NSS Programme Officer"]}&"      2. "&{blank("Programme Officer 2", 25)}&"      3. "&{blank("Programme Officer 3", 25)}', True)

H1, H2, F0 = 12, 13, 14
p3.merge_cells(f"A{H1}:A{H2}"); p3.merge_cells(f"B{H1}:B{H2}")
p3[f"A{H1}"] = "Sr."; p3[f"B{H1}"] = "CLASS"
for gi, g in enumerate(["MALE", "FEMALE", "TOTAL"]):
    c0 = 3 + gi * 6
    p3.merge_cells(start_row=H1, start_column=c0, end_row=H1, end_column=c0 + 5); p3.cell(H1, c0, g)
    for k, h in enumerate(["S.C", "S.T.", "OBC", "Minority", "General", "Total"]):
        p3.cell(H2, c0 + k, h)
for r in (H1, H2):
    for j in range(1, 21):
        c = p3.cell(r, j); c.font = font(True, 9); c.alignment = CENTER; c.border = BOX; c.fill = HEAD_FILL
p3.row_dimensions[H2].height = 28

def grid(top, value_fn, title_rows):
    for k, (disp, key) in enumerate(P3_CLASSES):
        r = top + k
        p3.cell(r, 1, k + 1); p3.cell(r, 2, disp); p3.cell(r, 22, key)
        for j in range(3, 21):
            p3.cell(r, j, value_fn(r, j, k))
    tr = top + len(P3_CLASSES)
    p3.merge_cells(f"A{tr}:B{tr}"); p3.cell(tr, 1, "TOTAL")
    for j in range(3, 21):
        p3.cell(tr, j, f"=SUM({L(j)}{top}:{L(j)}{tr - 1})")
    for r in range(top, tr + 1):
        for j in range(1, 21):
            c = p3.cell(r, j); c.border = BOX; c.font = font(r == tr or j in (8, 14, 20), 10)
            c.alignment = Alignment(horizontal="left" if j == 2 else "center", vertical="center")
    return tr

def live(r, j, k):
    gi, ci = divmod(j - 3, 6)
    if gi == 2:
        return f"={L(3 + ci)}{r}+{L(9 + ci)}{r}"
    if ci == 5:
        return f"=SUM({L(j - 5)}{r}:{L(j - 1)}{r})"
    return f'=COUNTIFS({DBR("C")},$V{r},{DBR("G")},"{"MF"[gi]}",{DBR("I")},"{CATS[ci]}")'
TOT = grid(F0, live, None)
p3.column_dimensions["V"].hidden = True

# Classification table
C0 = TOT + 2
p3.merge_cells(f"A{C0}:T{C0}")
cell(f"A{C0}", "CLASSIFICATION OF STUDENTS (Pl ensure the above enrolment is 11.8% S.C., 9.4% S.T. & 78.8% other's category)", True)
ch = C0 + 1
for j, h in enumerate(["", "S.C.", "S.T.", "OBC", "Minority", "General", "Total"]):
    c = p3.cell(ch, 6 + j, h); c.font = font(True); c.alignment = CENTER; c.border = BOX; c.fill = HEAD_FILL
for i, (lab, c0) in enumerate([("Male", 3), ("Female", 9), ("Total", 15)]):
    r = ch + 1 + i
    p3.cell(r, 6, lab)
    for k in range(6):
        p3.cell(r, 7 + k, f"={L(c0 + k)}{TOT}")
for r in range(ch + 1, ch + 4):
    for j in range(6, 13):
        c = p3.cell(r, j); c.border = BOX; c.font = font(j in (6, 12) or r == ch + 3)
        c.alignment = Alignment(horizontal="left" if j == 6 else "center")
sg = ch + 6
# three evenly spaced zones: A:C (date/place) | G:M (programme officer + seal) | Q:T (principal)
zone(p3, f"A{sg}:C{sg}", f'="DATE: "&TEXT({S["Displayed on Notice Board"]},"dd/mm/yyyy")')
zone(p3, f"A{sg + 1}:C{sg + 1}", f'="PLACE: "&{S["Place"]}')
zone(p3, f"G{sg}:M{sg}", f"={S['NSS Programme Officer']}")
zone(p3, f"G{sg + 1}:M{sg + 1}", "Signature of the Programme Officer(s)")
zone(p3, f"G{sg + 2}:M{sg + 2}", "(Seal of the College)")
zone(p3, f"Q{sg}:T{sg}", f"={S['Principal Name']}")
zone(p3, f"Q{sg + 1}:T{sg + 1}", "Signature of the Principal")
ps = p3.page_setup; ps.orientation = "landscape"; ps.paperSize = p3.PAPERSIZE_A4
p3.sheet_properties.pageSetUpPr.fitToPage = True; ps.fitToWidth = 1; ps.fitToHeight = 1
p3.print_area = f"A1:T{sg + 2}"
p3.page_margins.left = p3.page_margins.right = 0.3

# Verification vs the submitted .docx (not printed)
V0 = sg + 5
p3.merge_cells(f"A{V0}:T{V0}")
cell(f"A{V0}", "VERIFICATION – figures typed in '3. Performa III Enrollment Consolidated Report (2).docx' vs live count above (not printed)", True, 11)
vt = V0 + 1
for j in range(1, 21):
    c = p3.cell(vt, j, p3.cell(H2, j).value if j > 2 else ("Sr." if j == 1 else "CLASS (as in .docx)"))
    c.font = font(True, 9); c.alignment = CENTER; c.border = BOX; c.fill = HEAD_FILL
p3.cell(vt, 21, "Status").font = font(True, 9); p3.cell(vt, 21).fill = HEAD_FILL; p3.cell(vt, 21).border = BOX
VTOT = grid(vt + 1, lambda r, j, k: DOC[k][j - 3], None)
for r in range(vt + 1, VTOT + 1):
    if r < VTOT:
        for j in range(3, 21):
            p3.cell(r, j).font = font(j in (8, 14, 20), 10, BLUE)
    live_r = F0 + (r - vt - 1)
    c = p3.cell(r, 21, f'=IF(SUMPRODUCT(ABS(C{r}:T{r}-C{live_r}:T{live_r}))=0,"MATCH","DIFFERS")')
    c.font = font(True); c.border = BOX; c.alignment = CENTER
red = PatternFill("solid", fgColor="FFC7CE"); grn = PatternFill("solid", fgColor="C6EFCE")
p3.conditional_formatting.add(f"U{vt + 1}:U{VTOT}", FormulaRule(formula=[f'U{vt + 1}="DIFFERS"'], fill=red))
p3.conditional_formatting.add(f"U{vt + 1}:U{VTOT}", FormulaRule(formula=[f'U{vt + 1}="MATCH"'], fill=grn))
p3.conditional_formatting.add(f"C{vt + 1}:T{VTOT}", FormulaRule(formula=[f'C{vt + 1}<>C{F0}'], fill=red))
pr = VTOT + 3
p3.cell(pr, 6, "% of Total").font = font(True)
for k in range(6):
    c = p3.cell(pr, 7 + k, f"=IF($L${ch + 3}=0,0,{L(7 + k)}{ch + 3}/$L${ch + 3})"); c.number_format = "0.0%"; c.border = BOX
p3.cell(pr, 14, "← share of each category; the form asks for 11.8% SC / 9.4% ST").font = font(sz=9, color="808080")
p3.cell(VTOT + 1, 1, "Blue numbers are copied from the .docx (user's file). Any cell that disagrees with the live count turns red.").font = font(sz=9, color="808080")

p3.column_dimensions["A"].width = 5; p3.column_dimensions["B"].width = 20; p3.column_dimensions["U"].width = 10
for j in range(3, 21): p3.column_dimensions[L(j)].width = 7.5
p3.freeze_panes = None
p3.sheet_view.showGridLines = False

# ---------- Proforma IV: all classes on one sheet ----------
from openpyxl.worksheet.pagebreak import Break, RowBreak
SPARE = 5
GAP = 3
widths = dict(A=6, B=19, C=5, D=7, E=42, F=12, G=12, H=36, I=5, J=11, K=11)
db_col = dict(B="B", D="I", E="F", F="J", G="K", H="L", I="M", J="N", K="O")
heads4 = ["Sr.No", "VEC No", "M/F", "CASTE",
          "Name of the Student: SURNAME + FIRST NAME + FATHER'S NAME + MOTHER'S NAME",
          "Date of Birth DD/MM/YY", "Mobile No", "Email Address", "B.G",
          "Registered on MY BHARAT (Yes / No)", "Y.O.J NSS"]
ws = wb.create_sheet("Proforma IV", 3)
for k, w in widths.items(): ws.column_dimensions[k].width = w
ws.row_breaks = RowBreak()
o = 1  # top row of the current class block
for bi, cl in enumerate(classes):
    R = lambda d: o + d  # row d (0-based) inside this block
    cls = f"$I${R(3)}"
    ws[f"E{R(0)}"] = "PROFORMA -IV"; ws[f"E{R(0)}"].alignment = Alignment(horizontal="center")
    ws[f"H{R(0)}"] = f'="College File No:- "&{S["College File No"]}'
    ws.merge_cells(f"A{R(1)}:G{R(1)}"); ws[f"A{R(1)}"] = "NSS ENROLLMENT LIST OF COLLEGE NSS UNIT"
    ws.merge_cells(f"A{R(2)}:G{R(2)}"); ws[f"A{R(2)}"] = f'="Name of the College :- "&{S["College Name"]}'
    ws[f"H{R(2)}"] = f'="Year "&{S["Academic Year"]}'
    cnt = lambda cat: f'TEXT(COUNTIFS({DBR("C")},{cls},{DBR("I")},"{cat}"),"00")'
    ws.merge_cells(f"A{R(3)}:G{R(3)}")
    ws[f"A{R(3)}"] = (f'="No of Students Enrolled in This Class :- S.C:- "&{cnt("SC")}&" /S.T:- "&{cnt("ST")}'
                      f'&" /OBC:- "&{cnt("OBC")}&" /Min:- "&{cnt("MIN")}&" /Gen:- "&{cnt("GEN")}'
                      f'&" /TOTAL:- "&TEXT(COUNTIF({DBR("C")},{cls}),"00")')
    ws[f"H{R(3)}"] = "Class:-"; ws[f"H{R(3)}"].alignment = Alignment(horizontal="right")
    ws.merge_cells(f"I{R(3)}:K{R(3)}"); ws[f"I{R(3)}"] = cl
    ws.merge_cells(f"A{R(4)}:G{R(4)}")
    ws[f"A{R(4)}"] = f'="Enrollment List was displayed on Notice Board on:- "&TEXT({S["Displayed on Notice Board"]},"dd/mm/yy")'
    for c in (f"E{R(0)}", f"H{R(0)}", f"A{R(1)}", f"A{R(2)}", f"H{R(2)}", f"A{R(3)}", f"H{R(3)}", f"I{R(3)}", f"A{R(4)}"):
        ws[c].font = font(True, 11 if c.startswith("E") else 10)
    ws[f"I{R(3)}"].fill = INPUT_FILL
    if bi == 0:
        ws[f"I{R(3)}"].comment = Comment("Class name of each block – must match the Class column in Database. It drives that block.", "Builder")
    hr = R(5)
    for j, h in enumerate(heads4, 1):
        c = ws.cell(hr, j, h); c.font = font(True, 9); c.alignment = CENTER; c.border = BOX
    ws[f"A{hr}"].font = Font(name=F, bold=True, size=9, underline="single")
    ws.row_dimensions[hr].height = 48
    first = hr + 1; last = first + count[cl] + SPARE - 1
    for r in range(first, last + 1):
        n = r - first + 1
        m = f'MATCH({cls}&"#"&{n},{DBR("S")},0)'
        ws.cell(r, 1, f'=IF(ISNA({m}),"",{n})')
        for colL, dcol in db_col.items():
            ws[f"{colL}{r}"] = f'=IFERROR(INDEX({DBR(dcol)},{m})&"","")' if colL != "F" else \
                f'=IFERROR(INDEX({DBR(dcol)},{m}),"")'
        ws[f"C{r}"] = f'=IFERROR(IF(INDEX({DBR("G")},{m})="M","M",{S["Female shown in M/F column as"]}),"")'
        ws[f"E{r}"] = f'=IFERROR(UPPER(INDEX({DBR("F")},{m})),"")'
        ws[f"H{r}"] = f'=IFERROR(UPPER(INDEX({DBR("L")},{m})),"")'
        ws[f"G{r}"] = f'=IFERROR(INDEX({DBR("K")},{m}),"")'
        for j in range(1, 12):
            c = ws.cell(r, j); c.font = font(True, 9)
            c.alignment = Alignment(horizontal="center" if j in (1, 3, 9, 11) else "left", vertical="center")
        ws[f"F{r}"].number_format = r"dd\/mm\/yyyy"; ws[f"G{r}"].number_format = "0"
    ws.conditional_formatting.add(f"A{first}:K{last}", FormulaRule(formula=[f'$A{first}<>""'], border=BOX))
    sg = last + 2
    zone(ws, f"A{sg}:C{sg}", f"={S['Principal Name']}")
    zone(ws, f"A{sg + 1}:C{sg + 1}", "PRINCIPAL")
    zone(ws, f"D{sg + 1}:H{sg + 1}", "SEAL OF COLLEGE")
    zone(ws, f"I{sg}:K{sg}", f"={S['NSS Programme Officer']}")
    zone(ws, f"I{sg + 1}:K{sg + 1}", "NSS PROGRAMME OFFICER")
    end = sg + 1
    if bi < len(classes) - 1:
        ws.row_breaks.append(Break(id=end + GAP))  # each class prints on its own page
    o = end + GAP + 1
ps = ws.page_setup; ps.orientation = "landscape"; ps.paperSize = ws.PAPERSIZE_A4
# zoom is set by the Excel step in "1 - Import New Volunteer List.ps1" so that every class fits on one page
ws.print_area = f"A1:K{end}"
ws.page_margins.left = ws.page_margins.right = 0.3
ws.page_margins.top = ws.page_margins.bottom = 0.35
ws.page_margins.header = ws.page_margins.footer = 0.15
ws.print_options.horizontalCentered = True
ws.sheet_view.showGridLines = False

wb.calculation.fullCalcOnLoad = True   # Excel computes every formula when the file is opened
wb.save(OUT)
print("classes", count, "rows", N)
