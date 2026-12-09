-- Useful example queries for the NSS database (most are also saved queries in the web app)
-- Run them in DB Browser for SQLite ("Execute SQL" tab), or from PowerShell:
--   python nss_db.py sql "SELECT ..."

-- Proforma III counts for a year
SELECT * FROM v_proforma3 WHERE academic_year = '2026-2027';

-- Proforma IV list for one class, in printed order
SELECT sr_no, vec_no, m_f, caste, name, date_of_birth, mobile, email, blood_group, my_bharat, yoj
FROM v_proforma4 WHERE academic_year = '2026-2027' AND class = 'SY EXTC' ORDER BY sr_no;

-- Students whose data needs fixing
SELECT * FROM v_data_problems WHERE academic_year = '2026-2027';

-- Find a student
SELECT seq, class, name, mobile, email FROM v_students WHERE name LIKE '%surname%';

-- Fix a student's details (use the seq number shown above)
UPDATE students SET email = 'correct.address@example.com'
WHERE academic_year = '2026-2027' AND seq = 0;   -- put the student's seq here

-- Fill a blood group
UPDATE students SET blood_group = 'B+' WHERE academic_year = '2026-2027' AND seq = 1;

-- Add a student who joined late (gets the next running number, so nobody else's VEC No changes)
INSERT INTO students (academic_year, seq, year_of_study, branch, name, gender, source_category, dob, mobile, email, my_bharat, yoj)
VALUES ('2026-2027',
        (SELECT MAX(seq) + 1 FROM students WHERE academic_year = '2026-2027'),
        'SY', 'Computer Engineering', 'Surname First Father Mother', 'F', 'Open', '2007-05-01',
        '9876543210', 'someone@example.com', 'YES', '2026-2027');

-- Remove a student who left
DELETE FROM students WHERE academic_year = '2026-2027' AND seq = 99;

-- Change a college setting for the year
UPDATE year_settings SET college_code = 'K12', total_male = 900, total_female = 600, nss_units = 1
WHERE academic_year = '2026-2027';

-- Category share against the 11.8% SC / 9.4% ST guideline
SELECT caste, COUNT(*) AS students, ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS percent
FROM v_students WHERE academic_year = '2026-2027' GROUP BY caste;

-- Across years (once there is more than one): volunteers per branch per year
SELECT academic_year, branch, COUNT(*) FROM students GROUP BY academic_year, branch ORDER BY 1, 2;
