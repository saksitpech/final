from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import Flask, abort, flash, redirect, render_template, request, url_for


BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = Path(os.environ.get("COURSE_SCHEDULE_DB", BASE_DIR / "course_schedule.db"))

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "local-course-schedule-demo")

DAY_ORDER = {
    "Monday": 1,
    "Tuesday": 2,
    "Wednesday": 3,
    "Thursday": 4,
    "Friday": 5,
    "Saturday": 6,
    "Sunday": 7,
}
DAY_LABELS = {
    "Monday": "จันทร์",
    "Tuesday": "อังคาร",
    "Wednesday": "พุธ",
    "Thursday": "พฤหัสบดี",
    "Friday": "ศุกร์",
    "Saturday": "เสาร์",
    "Sunday": "อาทิตย์",
}
STATUS_LABELS = {"open": "เปิดรับ", "closed": "ปิดรับ", "full": "เต็มแล้ว"}
ENROLLMENT_LABELS = {"enrolled": "กำลังเรียน", "completed": "เรียนจบแล้ว", "dropped": "ถอนรายวิชา"}


@contextmanager
def database():
    connection = sqlite3.connect(DATABASE_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


@app.context_processor
def template_helpers():
    return {
        "day_labels": DAY_LABELS,
        "status_labels": STATUS_LABELS,
        "enrollment_labels": ENROLLMENT_LABELS,
    }


def term_label(term: sqlite3.Row | dict) -> str:
    semester = int(term["semester_no"])
    semester_name = "ภาคฤดูร้อน" if semester == 3 else f"ภาคเรียนที่ {semester}"
    return f"{semester_name} / {term['academic_year']}"


def fetch_terms(connection: sqlite3.Connection) -> list[sqlite3.Row]:
    return connection.execute(
        """
        SELECT t.term_id, t.academic_year, t.semester_no,
               COUNT(cs.section_id) AS section_count
        FROM Academic_Terms AS t
        LEFT JOIN Course_Sections AS cs ON cs.term_id = t.term_id
        GROUP BY t.term_id
        ORDER BY t.academic_year DESC, t.semester_no DESC
        """
    ).fetchall()


def default_term_id(terms: list[sqlite3.Row]) -> int | None:
    for term in terms:
        if term["section_count"]:
            return int(term["term_id"])
    return int(terms[0]["term_id"]) if terms else None


def section_select_sql() -> str:
    return """
        SELECT cs.section_id, cs.course_id, cs.instructor_id, cs.term_id,
               cs.classroom_id, cs.time_slot_id, cs.section_no,
               cs.max_students, cs.section_status,
               c.course_code, c.course_name, c.credits,
               i.full_name AS instructor_name,
               t.academic_year, t.semester_no,
               cl.room_code, cl.room_type,
               b.building_name, b.building_code,
               ts.day_of_week, ts.start_time, ts.end_time, ts.slot_label,
               COUNT(e.enrollment_id) AS enrolled_count
        FROM Course_Sections AS cs
        JOIN Courses AS c ON c.course_id = cs.course_id
        JOIN Instructors AS i ON i.instructor_id = cs.instructor_id
        JOIN Academic_Terms AS t ON t.term_id = cs.term_id
        JOIN Classrooms AS cl ON cl.classroom_id = cs.classroom_id
        JOIN Buildings AS b ON b.building_id = cl.building_id
        JOIN Time_Slots AS ts ON ts.time_slot_id = cs.time_slot_id
        LEFT JOIN Enrollments AS e
          ON e.section_id = cs.section_id AND e.enrollment_status = 'enrolled'
    """


def section_form_options(connection: sqlite3.Connection) -> dict:
    return {
        "courses": connection.execute(
            "SELECT course_id, course_code, course_name FROM Courses ORDER BY course_code"
        ).fetchall(),
        "instructors": connection.execute(
            "SELECT instructor_id, full_name, instructor_code FROM Instructors ORDER BY full_name"
        ).fetchall(),
        "terms": connection.execute(
            "SELECT term_id, academic_year, semester_no FROM Academic_Terms "
            "ORDER BY academic_year DESC, semester_no DESC"
        ).fetchall(),
        "classrooms": connection.execute(
            """
            SELECT cl.classroom_id, cl.room_code, b.building_name, b.building_code
            FROM Classrooms AS cl
            JOIN Buildings AS b ON b.building_id = cl.building_id
            ORDER BY b.building_code, cl.room_code
            """
        ).fetchall(),
        "time_slots": connection.execute(
            "SELECT time_slot_id, day_of_week, start_time, end_time, slot_label "
            "FROM Time_Slots ORDER BY time_slot_id"
        ).fetchall(),
    }


def render_sections_page(
    connection: sqlite3.Connection,
    *,
    modal: str | None = None,
    editing: sqlite3.Row | None = None,
    form_values: dict | None = None,
    error_message: str | None = None,
):
    search = request.args.get("q", "").strip()
    selected_term = request.args.get("term_id", "").strip()
    where = []
    values: list = []
    if search:
        where.append(
            "(c.course_code LIKE ? OR c.course_name LIKE ? OR i.full_name LIKE ? "
            "OR cl.room_code LIKE ?)"
        )
        pattern = f"%{search}%"
        values.extend([pattern, pattern, pattern, pattern])
    if selected_term.isdigit():
        where.append("cs.term_id = ?")
        values.append(int(selected_term))
    sql = section_select_sql()
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " GROUP BY cs.section_id ORDER BY t.academic_year DESC, t.semester_no DESC, c.course_code, cs.section_no"
    sections = connection.execute(sql, values).fetchall()
    terms = fetch_terms(connection)
    stats = connection.execute(
        """
        SELECT COUNT(*) AS sections,
               SUM(CASE WHEN section_status = 'open' THEN 1 ELSE 0 END) AS open_sections,
               SUM(max_students) AS seats
        FROM Course_Sections
        """
    ).fetchone()
    options = section_form_options(connection)
    return render_template(
        "sections.html",
        active_page="sections",
        sections=sections,
        terms=terms,
        stats=stats,
        search=search,
        selected_term=selected_term,
        modal=modal,
        editing=editing,
        form_values=form_values or {},
        form_options=options,
        error_message=error_message,
    )


@app.get("/")
def schedule():
    with database() as connection:
        terms = fetch_terms(connection)
        if not terms:
            abort(500, description="ยังไม่มีข้อมูลภาคการศึกษาในฐานข้อมูล")
        requested_term = request.args.get("term_id", type=int)
        allowed_ids = {int(term["term_id"]) for term in terms}
        selected_term_id = requested_term if requested_term in allowed_ids else default_term_id(terms)
        selected_term = next(term for term in terms if int(term["term_id"]) == selected_term_id)

        sql = section_select_sql()
        sql += " WHERE cs.term_id = ? GROUP BY cs.section_id"
        sql += " ORDER BY CASE ts.day_of_week "
        sql += "WHEN 'Monday' THEN 1 WHEN 'Tuesday' THEN 2 WHEN 'Wednesday' THEN 3 "
        sql += "WHEN 'Thursday' THEN 4 WHEN 'Friday' THEN 5 WHEN 'Saturday' THEN 6 "
        sql += "ELSE 7 END, ts.start_time"
        classes = connection.execute(sql, (selected_term_id,)).fetchall()

        stats = connection.execute(
            """
            SELECT COUNT(DISTINCT cs.section_id) AS sections,
                   COUNT(DISTINCT cs.course_id) AS courses,
                   COUNT(DISTINCT cs.instructor_id) AS instructors,
                   COALESCE(SUM(CASE WHEN e.enrollment_status = 'enrolled' THEN 1 ELSE 0 END), 0) AS students
            FROM Course_Sections AS cs
            LEFT JOIN Enrollments AS e ON e.section_id = cs.section_id
            WHERE cs.term_id = ?
            """,
            (selected_term_id,),
        ).fetchone()

    return render_template(
        "schedule.html",
        active_page="schedule",
        terms=terms,
        selected_term=selected_term,
        selected_term_id=selected_term_id,
        classes=classes,
        stats=stats,
        days=list(DAY_ORDER.keys()),
        greeting="สวัสดี, นักศึกษา",
    )


@app.route("/sections", methods=["GET", "POST"])
def manage_sections():
    with database() as connection:
        if request.method == "POST":
            action = request.form.get("action", "")
            if action == "delete":
                section_id = request.form.get("section_id", type=int)
                if section_id is None:
                    flash("ไม่พบรหัสกลุ่มเรียนที่ต้องการลบ", "error")
                    return redirect(url_for("manage_sections"))
                enrolled = connection.execute(
                    "SELECT COUNT(*) FROM Enrollments WHERE section_id = ?", (section_id,)
                ).fetchone()[0]
                if enrolled:
                    flash("กลุ่มเรียนนี้มีข้อมูลลงทะเบียนอยู่ จึงลบไม่ได้ ลองเปลี่ยนสถานะเป็นปิดรับแทน", "error")
                else:
                    connection.execute("DELETE FROM Course_Sections WHERE section_id = ?", (section_id,))
                    flash("ลบกลุ่มเรียนแล้ว", "success")
                return redirect(url_for("manage_sections"))

            form_values = request.form.to_dict()
            modal = "edit" if action == "update" else "new"
            required_ids = ["course_id", "instructor_id", "term_id", "classroom_id", "time_slot_id"]
            try:
                values = {name: int(request.form.get(name, "")) for name in required_ids}
                section_no = int(request.form.get("section_no", ""))
                max_students = int(request.form.get("max_students", ""))
            except (TypeError, ValueError):
                return render_sections_page(
                    connection,
                    modal=modal,
                    form_values=form_values,
                    error_message="กรุณาเลือกข้อมูลให้ครบและกรอกเลขกลุ่มกับจำนวนรับเป็นตัวเลข",
                )

            if section_no < 1 or max_students < 1:
                return render_sections_page(
                    connection,
                    modal=modal,
                    form_values=form_values,
                    error_message="เลขกลุ่มและจำนวนรับต้องมากกว่า 0",
                )
            section_status = request.form.get("section_status", "open")
            if section_status not in {"open", "full", "closed"}:
                section_status = "open"

            edit_id = request.form.get("section_id", type=int) if action == "update" else None
            conflict_sql = """
                SELECT cs.section_id, c.course_code
                FROM Course_Sections AS cs
                JOIN Courses AS c ON c.course_id = cs.course_id
                WHERE cs.term_id = ? AND cs.time_slot_id = ?
                  AND (cs.instructor_id = ? OR cs.classroom_id = ?)
            """
            conflict_values = [
                values["term_id"], values["time_slot_id"],
                values["instructor_id"], values["classroom_id"],
            ]
            if edit_id is not None:
                conflict_sql += " AND cs.section_id != ?"
                conflict_values.append(edit_id)
            conflict = connection.execute(conflict_sql + " LIMIT 1", conflict_values).fetchone()
            if conflict:
                return render_sections_page(
                    connection,
                    modal=modal,
                    form_values=form_values,
                    error_message=f"ช่วงเวลานี้มีอาจารย์หรือห้องเรียนถูกใช้แล้ว (รายวิชา {conflict['course_code']})",
                )

            fields = (
                values["course_id"], values["instructor_id"], values["term_id"],
                values["classroom_id"], values["time_slot_id"], section_no,
                max_students, section_status,
            )
            try:
                if action == "update" and edit_id:
                    connection.execute(
                        """
                        UPDATE Course_Sections
                        SET course_id=?, instructor_id=?, term_id=?, classroom_id=?,
                            time_slot_id=?, section_no=?, max_students=?, section_status=?
                        WHERE section_id=?
                        """,
                        fields + (edit_id,),
                    )
                    flash("บันทึกการแก้ไขกลุ่มเรียนแล้ว", "success")
                else:
                    connection.execute(
                        """
                        INSERT INTO Course_Sections
                        (course_id, instructor_id, term_id, classroom_id, time_slot_id,
                         section_no, max_students, section_status)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        fields,
                    )
                    flash("เพิ่มกลุ่มเรียนแล้ว", "success")
                return redirect(url_for("manage_sections"))
            except sqlite3.IntegrityError as exc:
                return render_sections_page(
                    connection,
                    modal=modal,
                    form_values=form_values,
                    error_message=f"บันทึกไม่ได้ ตรวจสอบข้อมูลที่เลือกอีกครั้ง ({exc})",
                )

        modal = request.args.get("modal")
        editing = None
        edit_id = request.args.get("edit", type=int)
        form_values: dict = {}
        if edit_id:
            editing = connection.execute(
                "SELECT * FROM Course_Sections WHERE section_id = ?", (edit_id,)
            ).fetchone()
            if editing is None:
                abort(404)
            modal = "edit"
            form_values = dict(editing)
        elif modal == "new":
            terms = fetch_terms(connection)
            form_values = {
                "section_no": "1",
                "max_students": "30",
                "section_status": "open",
                "term_id": str(default_term_id(terms) or ""),
            }
        return render_sections_page(
            connection,
            modal=modal,
            editing=editing,
            form_values=form_values,
        )


@app.get("/students")
def students():
    selected_section = request.args.get("section_id", type=int)
    search = request.args.get("q", "").strip()
    with database() as connection:
        section_options = connection.execute(
            """
            SELECT cs.section_id, c.course_code, c.course_name, cs.section_no,
                   t.academic_year, t.semester_no
            FROM Course_Sections AS cs
            JOIN Courses AS c ON c.course_id = cs.course_id
            JOIN Academic_Terms AS t ON t.term_id = cs.term_id
            ORDER BY t.academic_year DESC, t.semester_no DESC, c.course_code, cs.section_no
            """
        ).fetchall()
        where = []
        values: list = []
        if selected_section:
            where.append("e.section_id = ?")
            values.append(selected_section)
        if search:
            where.append("(s.student_code LIKE ? OR s.full_name LIKE ? OR d.department_name LIKE ?)")
            pattern = f"%{search}%"
            values.extend([pattern, pattern, pattern])
        sql = """
            SELECT s.student_id, s.student_code, s.full_name, s.email, s.year_level,
                   d.department_code, d.department_name,
                   e.enrolled_at, e.enrollment_status,
                   cs.section_no, c.course_code, c.course_name,
                   t.academic_year, t.semester_no, e.enrollment_id
            FROM Enrollments AS e
            JOIN Students AS s ON s.student_id = e.student_id
            JOIN Departments AS d ON d.department_id = s.department_id
            JOIN Course_Sections AS cs ON cs.section_id = e.section_id
            JOIN Courses AS c ON c.course_id = cs.course_id
            JOIN Academic_Terms AS t ON t.term_id = cs.term_id
        """
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY s.full_name, c.course_code"
        roster = connection.execute(sql, values).fetchall()
        stats = connection.execute(
            """
            SELECT (SELECT COUNT(*) FROM Students) AS students,
                   (SELECT COUNT(*) FROM Enrollments WHERE enrollment_status='enrolled') AS active_enrollments,
                   (SELECT COUNT(DISTINCT department_id) FROM Students) AS departments
            """
        ).fetchone()
        selected_section_info = None
        if selected_section:
            selected_section_info = connection.execute(
                """
                SELECT cs.section_id, cs.section_no, c.course_code, c.course_name,
                       t.academic_year, t.semester_no
                FROM Course_Sections cs
                JOIN Courses c ON c.course_id=cs.course_id
                JOIN Academic_Terms t ON t.term_id=cs.term_id
                WHERE cs.section_id=?
                """,
                (selected_section,),
            ).fetchone()

    return render_template(
        "students.html",
        active_page="students",
        roster=roster,
        section_options=section_options,
        selected_section=selected_section,
        selected_section_info=selected_section_info,
        search=search,
        stats=stats,
    )


if __name__ == "__main__":
    app.run(debug=True)
