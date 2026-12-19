import os
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import psycopg
from psycopg.rows import dict_row

app = FastAPI(title="MIREA Debts Analytics")

app.mount("/static", StaticFiles(directory="app/static"), name="static")


def get_conn():
    db_url = os.environ.get("DATABASE_URL")
    if not db_url:
        raise RuntimeError("DATABASE_URL is not set")
    if "sslmode=" not in db_url:
        sep = "&" if "?" in db_url else "?"
        db_url = f"{db_url}{sep}sslmode=require"
    return psycopg.connect(db_url, row_factory=dict_row, connect_timeout=10)


@app.get("/")
def index():
    return FileResponse("app/static/index.html")


@app.get("/health")
def health():
    try:
        with get_conn() as conn:
            conn.execute("SELECT 1").fetchone()
        return {"status": "ok"}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/api/overview")
def overview():
    sql = """
    SELECT
        (SELECT COUNT(*) FROM students) AS total_students,
        (SELECT COUNT(*) FROM courses) AS total_courses,
        (SELECT COUNT(*) FROM student_access) AS total_records,
        (SELECT COUNT(*) FROM student_access WHERE debt_status = 'open') AS open_debts,
        (SELECT COUNT(DISTINCT student_id) FROM student_access WHERE debt_status = 'open') AS students_with_debts,
        (SELECT label FROM semesters WHERE is_current = TRUE LIMIT 1) AS current_semester
    """
    with get_conn() as conn:
        row = conn.execute(sql).fetchone()
    return row


# 1. Все записи доступа по группе РСБО-01-24
@app.get("/api/group-records")
def group_records():
    sql = """
    SELECT
        sg.code AS group_code,
        s.student_id,
        s.full_name,
        sem.label AS semester_label,
        c.title AS course_title,
        sa.access_status,
        sa.debt_status,
        sa.updated_at
    FROM student_access sa
    JOIN students s ON s.student_id = sa.student_id
    JOIN study_groups sg ON sg.group_id = s.group_id
    JOIN courses c ON c.course_id = sa.course_id
    JOIN semesters sem ON sem.semester_id = c.semester_id
    WHERE sg.code = 'РСБО-01-24'
    ORDER BY s.full_name, sem.seq_num, c.title
    """
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    return {"items": rows}


# 2. Все открытые долги по семестрам и курсам
@app.get("/api/debts")
def open_debts():
    sql = """
    SELECT
        s.student_id,
        s.full_name,
        sem.label AS semester_label,
        c.title AS course_title,
        sa.access_status,
        sa.updated_at
    FROM student_access sa
    JOIN students s ON s.student_id = sa.student_id
    JOIN courses c ON c.course_id = sa.course_id
    JOIN semesters sem ON sem.semester_id = c.semester_id
    WHERE sa.debt_status = 'open'
    ORDER BY sem.seq_num, s.full_name, c.title
    """
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    return {"items": rows}


# 3. Студенты без записей в student_access
@app.get("/api/students-no-access")
def students_no_access():
    sql = """
    SELECT
        s.student_id,
        s.full_name,
        s.is_active
    FROM students s
    LEFT JOIN student_access sa ON sa.student_id = s.student_id
    WHERE sa.access_id IS NULL
    ORDER BY s.full_name
    """
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    return {"items": rows}


# 4, 8, 11. Сводка, процент долгов, DENSE_RANK и RANK
@app.get("/api/ranking")
def ranking():
    sql = """
    WITH stats AS (
        SELECT
            s.student_id,
            s.full_name,
            COUNT(sa.access_id) AS total_cnt,
            COUNT(*) FILTER (WHERE sa.debt_status = 'open') AS open_cnt,
            COUNT(*) FILTER (WHERE sa.debt_status = 'cleared') AS cleared_cnt,
            COUNT(*) FILTER (WHERE sa.debt_status = 'none') AS no_debt_cnt
        FROM students s
        LEFT JOIN student_access sa ON sa.student_id = s.student_id
        GROUP BY s.student_id, s.full_name
    )
    SELECT
        DENSE_RANK() OVER (ORDER BY open_cnt DESC) AS dense_rank_pos,
        RANK() OVER (ORDER BY open_cnt DESC) AS rank_pos,
        student_id,
        full_name,
        open_cnt,
        cleared_cnt,
        no_debt_cnt,
        total_cnt,
        CASE
            WHEN total_cnt = 0 THEN 0
            ELSE ROUND(100.0 * open_cnt / total_cnt, 1)
        END AS open_debt_pct
    FROM stats
    ORDER BY open_cnt DESC, open_debt_pct DESC, full_name
    """
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    return {"items": rows}


# 5. Проблемные курсы (2+ открытых долга)
@app.get("/api/problem-courses")
def problem_courses():
    sql = """
    SELECT
        sem.label AS semester_label,
        c.title AS course_title,
        COUNT(*) FILTER (WHERE sa.debt_status = 'open') AS open_debts,
        COUNT(sa.access_id) AS enrolled_students
    FROM courses c
    JOIN semesters sem ON sem.semester_id = c.semester_id
    LEFT JOIN student_access sa ON sa.course_id = c.course_id
    GROUP BY c.course_id, sem.seq_num, sem.label, c.title
    HAVING COUNT(*) FILTER (WHERE sa.debt_status = 'open') >= 2
    ORDER BY open_debts DESC, sem.seq_num, c.title
    """
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    return {"items": rows}


# 6, 12. Семестры: курсы, записи, долги, накопительный итог и доля %
@app.get("/api/semesters")
def semesters_analytics():
    sql = """
    WITH sem_debts AS (
        SELECT
            sem.seq_num,
            sem.label AS semester_label,
            sem.is_current,
            COUNT(DISTINCT c.course_id) AS courses_cnt,
            COUNT(sa.access_id) AS access_rows,
            COUNT(*) FILTER (WHERE sa.debt_status = 'open') AS open_debts
        FROM semesters sem
        LEFT JOIN courses c ON c.semester_id = sem.semester_id
        LEFT JOIN student_access sa ON sa.course_id = c.course_id
        GROUP BY sem.semester_id, sem.seq_num, sem.label, sem.is_current
    )
    SELECT
        semester_label,
        is_current,
        courses_cnt,
        access_rows,
        open_debts,
        SUM(open_debts) OVER (ORDER BY seq_num) AS cumulative_open_debts,
        COALESCE(ROUND(100.0 * open_debts / NULLIF(SUM(open_debts) OVER (), 0), 1), 0) AS share_of_all_debts_pct
    FROM sem_debts
    ORDER BY seq_num
    """
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    return {"items": rows}


# 7. Матрица статусов access_status x debt_status
@app.get("/api/status-matrix")
def status_matrix():
    sql = """
    SELECT
        access_status,
        debt_status,
        COUNT(*) AS rows_cnt
    FROM student_access
    GROUP BY access_status, debt_status
    ORDER BY access_status, debt_status
    """
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    return {"items": rows}


# 9. Группа риска (3+ открытых долга, STRING_AGG семестров)
@app.get("/api/risk-students")
def risk_students():
    sql = """
    WITH open_by_student AS (
        SELECT
            sa.student_id,
            COUNT(*) AS open_cnt,
            STRING_AGG(DISTINCT sem.label, ', ' ORDER BY sem.label) AS semesters_with_debts
        FROM student_access sa
        JOIN courses c ON c.course_id = sa.course_id
        JOIN semesters sem ON sem.semester_id = c.semester_id
        WHERE sa.debt_status = 'open'
        GROUP BY sa.student_id
    )
    SELECT
        s.student_id,
        s.full_name,
        o.open_cnt,
        o.semesters_with_debts
    FROM open_by_student o
    JOIN students s ON s.student_id = o.student_id
    WHERE o.open_cnt >= 3
    ORDER BY o.open_cnt DESC, s.full_name
    """
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    return {"items": rows}


# 10. Курсы текущего семестра без записей доступа (NOT EXISTS)
@app.get("/api/empty-current-courses")
def empty_current_courses():
    sql = """
    WITH current_sem AS (
        SELECT semester_id, label
        FROM semesters
        WHERE is_current = TRUE
    )
    SELECT
        cs.label AS current_semester,
        c.course_id,
        c.title
    FROM courses c
    JOIN current_sem cs ON cs.semester_id = c.semester_id
    WHERE NOT EXISTS (
        SELECT 1
        FROM student_access sa
        WHERE sa.course_id = c.course_id
    )
    ORDER BY c.title
    """
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    return {"items": rows}


# 13. Главный курс-должник в каждом семестре (ROW_NUMBER)
@app.get("/api/top-course-by-semester")
def top_course_by_semester():
    sql = """
    WITH course_debts AS (
        SELECT
            sem.seq_num,
            sem.label AS semester_label,
            c.title AS course_title,
            COUNT(*) FILTER (WHERE sa.debt_status = 'open') AS open_debts,
            ROW_NUMBER() OVER (
                PARTITION BY sem.semester_id
                ORDER BY COUNT(*) FILTER (WHERE sa.debt_status = 'open') DESC, c.title
            ) AS rn
        FROM courses c
        JOIN semesters sem ON sem.semester_id = c.semester_id
        LEFT JOIN student_access sa ON sa.course_id = c.course_id
        GROUP BY sem.semester_id, sem.seq_num, sem.label, c.course_id, c.title
    )
    SELECT
        semester_label,
        course_title,
        open_debts
    FROM course_debts
    WHERE rn = 1 AND open_debts > 0
    ORDER BY seq_num
    """
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    return {"items": rows}


# 14. Чтение напрямую из VIEW v_student_debt_summary
@app.get("/api/view-summary")
def view_summary():
    sql = """
    SELECT
        group_code,
        student_id,
        full_name,
        is_active,
        tracked_courses,
        open_debts,
        cleared_debts,
        last_synced_at
    FROM v_student_debt_summary
    ORDER BY open_debts DESC, full_name
    """
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    return {"items": rows}
