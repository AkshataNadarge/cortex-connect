import os
import random
import re
import secrets
from functools import wraps
from difflib import SequenceMatcher
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session as flask_session,
    send_from_directory
)

from flask_login import (
    login_user,
    logout_user,
    login_required,
    current_user
)

from sqlalchemy import func

from extensions import db, login_manager

from models import (
    User,
    Subject,
    Unit,
    Topic,
    Question,
    VivaSession,
    Answer,
    RevisionTask
)
from datetime import datetime

# ============================================================
# 1. APPLICATION CONFIGURATION
# ============================================================

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

DATA_DIR = os.path.join(BASE_DIR, "data")

os.makedirs(DATA_DIR, exist_ok=True)

DATABASE_PATH = os.path.join(
    DATA_DIR,
    "cortex_connect.db"
)

app = Flask(__name__)

@app.route("/service-worker.js")
def service_worker():
    response = send_from_directory(
        app.static_folder,
        "service-worker.js"
    )

    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"

    return response

# ============================================================
# APPLICATION SECURITY CONFIGURATION
# ============================================================

# Secret key
# Always configure SECRET_KEY as an environment variable
# before deploying the application.

app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY")

if not app.config["SECRET_KEY"]:

    app.config["SECRET_KEY"] = secrets.token_hex(32)

    print(
        "WARNING: Temporary development secret key generated. "
        "Configure SECRET_KEY before deployment."
    )


# Database configuration

DATABASE_URL = os.environ.get("DATABASE_URL")

if DATABASE_URL:
    # Use Neon PostgreSQL in production
    DATABASE_URL = DATABASE_URL.replace(
        "postgresql://",
        "postgresql+psycopg://",
        1
    )

    app.config["SQLALCHEMY_DATABASE_URI"] = DATABASE_URL

else:
    # Use SQLite for local development
    app.config["SQLALCHEMY_DATABASE_URI"] = (
        "sqlite:///" + DATABASE_PATH.replace("\\", "/")
    )

app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False


# Session security

IS_PRODUCTION = (
    os.environ.get("CORTEX_PRODUCTION") == "1"
)

app.config["SESSION_COOKIE_HTTPONLY"] = True

app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

app.config["SESSION_COOKIE_SECURE"] = IS_PRODUCTION

app.config["PERMANENT_SESSION_LIFETIME"] = 1800


# ============================================================
# CSRF PROTECTION
# ============================================================

csrf = CSRFProtect(app)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[]
)

# ============================================================
# INITIALIZE EXTENSIONS
# ============================================================

db.init_app(app)

login_manager.init_app(app)

login_manager.login_view = "student_login"


# ============================================================
# 2. LOGIN MANAGER
# ============================================================

@login_manager.user_loader
def load_user(user_id):

    try:
        return db.session.get(User, int(user_id))

    except (TypeError, ValueError):
        return None


# ============================================================
# 3. ROLE PROTECTION
# ============================================================

def teacher_required(function):

    @wraps(function)
    def decorated_function(*args, **kwargs):

        if not current_user.is_authenticated:

            return redirect(
                url_for("teacher_login")
            )

        if current_user.role != "teacher":

            flash(
                "You are not authorized to access the teacher portal.",
                "danger"
            )

            return redirect(
                url_for("home")
            )

        return function(*args, **kwargs)

    return decorated_function


def student_required(function):

    @wraps(function)
    def decorated_function(*args, **kwargs):

        if not current_user.is_authenticated:

            return redirect(
                url_for("student_login")
            )

        if current_user.role != "student":

            flash(
                "You are not authorized to access the student portal.",
                "danger"
            )

            return redirect(
                url_for("home")
            )

        return function(*args, **kwargs)

    return decorated_function


# ============================================================
# 4. ANSWER EVALUATION FUNCTIONS — PHASE 6
# ============================================================

STOP_WORDS = {
    "a", "an", "the", "is", "are", "was", "were",
    "be", "been", "being", "to", "of", "in", "on",
    "at", "for", "from", "by", "with", "and", "or",
    "but", "as", "it", "this", "that", "these",
    "those", "we", "they", "he", "she", "you",
    "i", "their", "there", "which", "what", "when",
    "where", "who", "why", "how", "can", "could",
    "should", "would", "will", "may", "might",
    "do", "does", "did", "has", "have", "had",
    "not", "than", "then", "also", "such", "using",
    "used"
}


def clean_text(text):

    text = (text or "").lower()

    text = re.sub(
        r"[^a-z0-9+#.\s]",
        " ",
        text
    )

    text = re.sub(
        r"\s+",
        " ",
        text
    )

    return text.strip()


def get_meaningful_words(text):

    words = re.findall(
        r"[a-z0-9+#.]+",
        clean_text(text)
    )

    return {
        word
        for word in words
        if len(word) > 1 and word not in STOP_WORDS
    }


def get_keywords(keyword_text):

    return [
        item.strip().lower()
        for item in re.split(
            r"[|,;\n]",
            keyword_text or ""
        )
        if item.strip()
    ]


def calculate_similarity(student_answer, model_answer):

    student_words = get_meaningful_words(student_answer)

    model_words = get_meaningful_words(model_answer)

    if not student_words or not model_words:

        return 0.0

    overlap = (
        len(student_words.intersection(model_words))
        / len(model_words)
    )

    sequence_similarity = SequenceMatcher(
        None,
        clean_text(student_answer),
        clean_text(model_answer)
    ).ratio()

    similarity = (
        0.75 * overlap
        +
        0.25 * sequence_similarity
    )

    return max(
        0.0,
        min(1.0, similarity)
    )


def evaluate_descriptive_answer(question, student_answer):

    model_answer = question.model_answer or ""

    keywords = get_keywords(
        question.keywords
    )

    normalized_answer = clean_text(
        student_answer
    )

    matched_keywords = []

    for keyword in keywords:

        if clean_text(keyword) in normalized_answer:

            matched_keywords.append(keyword)

    if keywords:

        keyword_score = (
            len(matched_keywords)
            / len(keywords)
        )

    else:

        keyword_score = None

    similarity = calculate_similarity(
        student_answer,
        model_answer
    )

    if keyword_score is not None:

        combined_score = (
            0.55 * keyword_score
            +
            0.45 * similarity
        )

    else:

        combined_score = similarity

    combined_score = max(
        0.0,
        min(1.0, combined_score)
    )

    marks = round(
        combined_score * 4,
        2
    )

    if combined_score >= 0.80:

        level = "Excellent"

        advice = (
            "Your answer covers the main concepts. "
            "Keep practising for clear explanations."
        )

    elif combined_score >= 0.60:

        level = "Good"

        advice = (
            "Good attempt. Add the missing concepts "
            "and explain them more clearly."
        )

    elif combined_score >= 0.35:

        level = "Developing"

        advice = (
            "Your answer is partially correct. "
            "Review the model answer and include more key points."
        )

    else:

        level = "Needs Improvement"

        advice = (
            "Revise this topic and try answering again "
            "using the important concepts."
        )

    if keywords:

        keyword_feedback = (
            f"Matched {len(matched_keywords)} "
            f"out of {len(keywords)} important keywords."
        )

    else:

        keyword_feedback = (
            "No teacher-defined keywords were provided. "
            "Model-answer comparison was used."
        )

    feedback = (
        f"{level} — {marks}/4. "
        f"{keyword_feedback} "
        f"{advice}"
    )

    return marks, feedback


def evaluate_answer(question, submitted_answer):

    if question.qtype == "mcq":

        submitted = (
            submitted_answer or ""
        ).strip().upper()

        correct = (
            question.correct or ""
        ).strip().upper()

        if submitted == correct:

            return (
                1.0,
                "Correct answer! Well done.",
                1.0
            )

        return (
            0.0,
            f"Incorrect answer. Correct option: {correct or 'Not set'}.",
            1.0
        )

    marks, feedback = evaluate_descriptive_answer(
        question,
        submitted_answer
    )

    return (
        marks,
        feedback,
        4.0
    )


# ============================================================
# 5. HELPER FUNCTIONS
# ============================================================

def get_subject_question_query(
    subject_id,
    question_type="mixed"
):

    query = Question.query.join(
        Topic
    ).join(
        Unit
    ).filter(
        Unit.subject_id == subject_id
    )

    if question_type in ["mcq", "descriptive"]:

        query = query.filter(
            Question.qtype == question_type
        )

    return query


def get_teacher_topics():

    return Topic.query.join(
        Unit
    ).join(
        Subject
    ).order_by(
        Subject.name,
        Unit.unit_no,
        Topic.name
    ).all()


def get_viva_question_ids():

    question_ids = flask_session.get(
        "viva_question_ids",
        []
    )

    if not isinstance(question_ids, list):

        return []

    return question_ids


def calculate_viva_result(viva):

    answers = Answer.query.filter_by(
        session_id=viva.id
    ).all()

    total_marks = sum(
        float(answer.marks or 0)
        for answer in answers
    )

    maximum_marks = sum(
        1.0
        if answer.question and answer.question.qtype == "mcq"
        else 4.0
        for answer in answers
    )

    percentage = (
        total_marks / maximum_marks * 100
        if maximum_marks > 0
        else 0
    )

    return (
        answers,
        round(total_marks, 2),
        round(maximum_marks, 2),
        round(percentage, 2)
    )


# ============================================================
# 6. HOME PAGE
# ============================================================

@app.route("/")
def home():

    return render_template(
        "index.html"
    )


# ============================================================
# 7. STUDENT REGISTRATION
# ============================================================

@app.route(
    "/student-register",
    methods=["GET", "POST"]
)
def student_register():

    if current_user.is_authenticated:

        if current_user.role == "student":

            return redirect(
                url_for("student_dashboard")
            )

        return redirect(
            url_for("teacher_dashboard")
        )

    if request.method == "POST":

        name = request.form.get(
            "name",
            ""
        ).strip()

        roll_no = request.form.get(
            "roll_no",
            ""
        ).strip()

        email = request.form.get(
            "email",
            ""
        ).strip().lower()

        password = request.form.get(
            "password",
            ""
        )

        confirm_password = request.form.get(
            "confirm_password",
            ""
        )

        if not all([
            name,
            roll_no,
            email,
            password,
            confirm_password
        ]):

            flash(
                "Please fill in all fields.",
                "danger"
            )

        elif "@" not in email:

            flash(
                "Enter a valid email address.",
                "danger"
            )

        elif len(password) < 8:

            flash(
                "Password must contain at least 8 characters.",
                "danger"
            )

        elif password != confirm_password:

            flash(
                "Passwords do not match.",
                "danger"
            )

        elif User.query.filter_by(
            email=email
        ).first():

            flash(
                "Email is already registered.",
                "danger"
            )

        elif User.query.filter_by(
            roll_no=roll_no
        ).first():

            flash(
                "Roll number is already registered.",
                "danger"
            )

        else:

            student = User(
                name=name,
                roll_no=roll_no,
                email=email,
                role="student"
            )

            student.set_password(password)

            try:

                db.session.add(student)

                db.session.commit()

                flash(
                    "Registration successful! Please log in.",
                    "success"
                )

                return redirect(
                    url_for("student_login")
                )

            except Exception:

                db.session.rollback()

                flash(
                    "Registration failed. Please try again.",
                    "danger"
                )

    return render_template(
        "student_register.html"
    )


# ============================================================
# 8. STUDENT LOGIN
# ============================================================

@app.route(
    "/student-login",
    methods=["GET", "POST"]
)
@limiter.limit("5 per minute", methods=["POST"])
def student_login():

    if current_user.is_authenticated:

        if current_user.role == "student":

            return redirect(
                url_for("student_dashboard")
            )

        return redirect(
            url_for("teacher_dashboard")
        )

    if request.method == "POST":

        email = request.form.get(
            "email",
            ""
        ).strip().lower()

        password = request.form.get(
            "password",
            ""
        )

        student = User.query.filter_by(
            email=email,
            role="student"
        ).first()

        if student and student.check_password(password):

            login_user(student)

            flash(
                "Login successful!",
                "success"
            )

            return redirect(
                url_for("student_dashboard")
            )

        flash(
            "Invalid student email or password.",
            "danger"
        )

    return render_template(
        "student_login.html"
    )


# ============================================================
# 9. STUDENT DASHBOARD
# ============================================================

@app.route("/student-dashboard")
@student_required
def student_dashboard():

    student = current_user

    total_sessions = VivaSession.query.filter_by(
        user_id=student.id
    ).count()

    completed_sessions = VivaSession.query.filter(
        VivaSession.user_id == student.id,
        VivaSession.finished_at.isnot(None)
    ).count()

    average_score = db.session.query(
        func.avg(VivaSession.percent)
    ).filter(
        VivaSession.user_id == student.id,
        VivaSession.finished_at.isnot(None)
    ).scalar() or 0

    recent_sessions = VivaSession.query.filter_by(
        user_id=student.id
    ).order_by(
        VivaSession.started_at.desc()
    ).limit(5).all()

    subjects = Subject.query.order_by(
        Subject.name
    ).all()

    subject_data = []

    for subject in subjects:

        mcq_count = Question.query.join(
            Topic
        ).join(
            Unit
        ).filter(
            Unit.subject_id == subject.id,
            Question.qtype == "mcq"
        ).count()

        desc_count = Question.query.join(
            Topic
        ).join(
            Unit
        ).filter(
            Unit.subject_id == subject.id,
            Question.qtype == "descriptive"
        ).count()

        subject_data.append({

            "subject": subject,

            "name": subject.name,

            "mcq": mcq_count,

            "descriptive": desc_count,

            "total": mcq_count + desc_count

        })

    return render_template(
        "student_dashboard.html",

        student=student,

        subjects=subjects,

        subject_data=subject_data,

        total_sessions=total_sessions,

        completed_sessions=completed_sessions,

        average_score=round(
            float(average_score),
            2
        ),

        recent_sessions=recent_sessions
    )


# ============================================================
# 10. TEACHER LOGIN
# ============================================================

@app.route(
    "/teacher-login",
    methods=["GET", "POST"]
)
@limiter.limit("5 per minute", methods=["POST"])
def teacher_login():

    if current_user.is_authenticated:

        if current_user.role == "teacher":

            return redirect(
                url_for("teacher_dashboard")
            )

        logout_user()

        flash(
            "Please log in with your teacher account.",
            "info"
        )

    if request.method == "POST":

        email = request.form.get(
            "email",
            ""
        ).strip().lower()

        password = request.form.get(
            "password",
            ""
        )

        teacher = User.query.filter_by(
            email=email,
            role="teacher"
        ).first()

        if teacher and teacher.check_password(password):

            login_user(teacher)

            flash(
                "Welcome to the Teacher Portal!",
                "success"
            )

            return redirect(
                url_for("teacher_dashboard")
            )

        flash(
            "Invalid teacher email or password.",
            "danger"
        )

    return render_template(
        "teacher_login.html"
    )

@app.route(
    "/teacher-register",
    methods=["GET", "POST"]
)
@limiter.limit("5 per minute", methods=["POST"])
def teacher_register():

    if current_user.is_authenticated:

        if current_user.role == "teacher":
            return redirect(
                url_for("teacher_dashboard")
            )

        logout_user()

    if request.method == "POST":

        name = request.form.get(
            "name", ""
        ).strip()

        email = request.form.get(
            "email", ""
        ).strip().lower()

        password = request.form.get(
            "password", ""
        )

        confirm_password = request.form.get(
            "confirm_password", ""
        )

        access_code = request.form.get(
            "access_code", ""
        ).strip()

        correct_access_code = os.environ.get(
            "TEACHER_ACCESS_CODE"
        )

        # Validate required fields
        if not all([
            name,
            email,
            password,
            confirm_password,
            access_code
        ]):
            flash(
                "Please fill in all fields.",
                "danger"
            )

            return redirect(
                url_for("teacher_register")
            )

        # Validate email
        if "@" not in email or "." not in email:
            flash(
                "Please enter a valid email address.",
                "danger"
            )

            return redirect(
                url_for("teacher_register")
            )

        # Check password length
        if len(password) < 8:
            flash(
                "Password must contain at least 8 characters.",
                "danger"
            )

            return redirect(
                url_for("teacher_register")
            )

        # Check password confirmation
        if password != confirm_password:
            flash(
                "Passwords do not match.",
                "danger"
            )

            return redirect(
                url_for("teacher_register")
            )

        # Verify teacher access code
        if not correct_access_code:
            flash(
                "Teacher registration is currently unavailable.",
                "danger"
            )

            return redirect(
                url_for("teacher_register")
            )

        if access_code != correct_access_code:
            flash(
                "Invalid teacher access code.",
                "danger"
            )

            return redirect(
                url_for("teacher_register")
            )

        # Check duplicate email
        existing_user = User.query.filter_by(
            email=email
        ).first()

        if existing_user:
            flash(
                "An account with this email already exists.",
                "danger"
            )

            return redirect(
                url_for("teacher_register")
            )

        # Create teacher account
        teacher = User(
            name=name,
            email=email,
            role="teacher"
        )

        teacher.set_password(password)

        db.session.add(teacher)
        db.session.commit()

        flash(
            "Teacher account created successfully. Please log in.",
            "success"
        )

        return redirect(
            url_for("teacher_login")
        )

    return render_template(
        "teacher_register.html"
    )


# ============================================================
# 11. TEACHER DASHBOARD
# ============================================================

@app.route("/teacher-dashboard")
@teacher_required
def teacher_dashboard():

    total_students = User.query.filter_by(
        role="student"
    ).count()

    total_subjects = Subject.query.count()

    total_questions = Question.query.count()

    total_sessions = VivaSession.query.count()

    subjects = Subject.query.order_by(
        Subject.name
    ).all()

    subject_data = []

    for subject in subjects:

        mcq_count = Question.query.join(
            Topic
        ).join(
            Unit
        ).filter(
            Unit.subject_id == subject.id,
            Question.qtype == "mcq"
        ).count()

        desc_count = Question.query.join(
            Topic
        ).join(
            Unit
        ).filter(
            Unit.subject_id == subject.id,
            Question.qtype == "descriptive"
        ).count()

        subject_data.append({

            "name": subject.name,

            "mcq": mcq_count,

            "desc": desc_count,

            "total": mcq_count + desc_count

        })

    recent_sessions = VivaSession.query.order_by(
        VivaSession.started_at.desc()
    ).limit(10).all()

    return render_template(
        "teacher_dashboard.html",

        total_students=total_students,

        total_subjects=total_subjects,

        total_questions=total_questions,

        total_sessions=total_sessions,

        subject_data=subject_data,

        recent_sessions=recent_sessions
    )


# ============================================================
# 12. TEACHER QUESTION BANK
# ============================================================

@app.route("/teacher-questions")
@teacher_required
def teacher_questions():

    selected_subject = request.args.get(
        "subject_id",
        type=int
    )

    subjects = Subject.query.order_by(
        Subject.name
    ).all()

    query = Question.query.join(
        Topic
    ).join(
        Unit
    ).order_by(
        Question.id.desc()
    )

    if selected_subject:

        query = query.filter(
            Unit.subject_id == selected_subject
        )

    questions = query.limit(500).all()

    return render_template(
        "teacher_questions.html",

        questions=questions,

        subjects=subjects,

        selected_subject=selected_subject
    )


# ============================================================
# 13. VALIDATE QUESTION FORM
# ============================================================

def validate_question_form():

    topic_id = request.form.get(
        "topic_id",
        type=int
    )

    qtype = request.form.get(
        "qtype",
        ""
    ).strip()

    text = request.form.get(
        "text",
        ""
    ).strip()

    options = request.form.get(
        "options",
        ""
    ).strip()

    correct = request.form.get(
        "correct",
        ""
    ).strip().upper()

    model_answer = request.form.get(
        "model_answer",
        ""
    ).strip()

    keywords = request.form.get(
        "keywords",
        ""
    ).strip()

    important = request.form.get(
        "important"
    ) == "yes"

    topic = (
        db.session.get(Topic, topic_id)
        if topic_id
        else None
    )

    if not topic:

        return None, "Please select a valid topic."

    if qtype not in ["mcq", "descriptive"]:

        return None, "Invalid question type."

    if not text:

        return None, "Question text is required."

    if qtype == "mcq":

        if not options or correct not in ["A", "B", "C", "D"]:

            return None, (
                "MCQ requires options and a correct answer "
                "(A, B, C or D)."
            )

        option_lines = [
            line.strip()
            for line in options.split("|")
            if line.strip()
        ]

        if len(option_lines) < 2:

            return None, (
                "Please provide at least two options "
                "separated by |."
            )

    elif qtype == "descriptive":

        if not model_answer:

            return None, (
                "Model answer is required for descriptive questions."
            )

    data = {

        "topic_id": topic.id,

        "qtype": qtype,

        "text": text,

        "options": options if qtype == "mcq" else None,

        "correct": correct if qtype == "mcq" else None,

        "model_answer": (
            model_answer
            if qtype == "descriptive"
            else None
        ),

        "keywords": (
            keywords
            if qtype == "descriptive"
            else None
        ),

        "important": important

    }

    return data, None


# ============================================================
# 14. ADD QUESTION
# ============================================================

@app.route(
    "/teacher-add-question",
    methods=["GET", "POST"]
)
@teacher_required
def teacher_add_question():

    topics = get_teacher_topics()

    if request.method == "POST":

        data, error = validate_question_form()

        if error:

            flash(
                error,
                "danger"
            )

        else:

            try:

                question = Question(**data)

                db.session.add(question)

                db.session.commit()

                flash(
                    "Question added successfully!",
                    "success"
                )

                return redirect(
                    url_for("teacher_questions")
                )

            except Exception:

                db.session.rollback()

                flash(
                    "Unable to add question.",
                    "danger"
                )

    return render_template(
        "teacher_question_form.html",

        topics=topics,

        question=None,

        page_title="Add New Question",

        button_text="Save Question"
    )


# ============================================================
# 15. EDIT QUESTION
# ============================================================

@app.route(
    "/teacher-edit-question/<int:question_id>",
    methods=["GET", "POST"]
)
@teacher_required
def teacher_edit_question(question_id):

    question = db.get_or_404(
        Question,
        question_id
    )

    topics = get_teacher_topics()

    if request.method == "POST":

        data, error = validate_question_form()

        if error:

            flash(
                error,
                "danger"
            )

        else:

            try:

                for key, value in data.items():

                    setattr(
                        question,
                        key,
                        value
                    )

                db.session.commit()

                flash(
                    "Question updated successfully!",
                    "success"
                )

                return redirect(
                    url_for("teacher_questions")
                )

            except Exception:

                db.session.rollback()

                flash(
                    "Unable to update question.",
                    "danger"
                )

    return render_template(
        "teacher_question_form.html",

        topics=topics,

        question=question,

        page_title="Edit Question",

        button_text="Update Question"
    )


# ============================================================
# 16. DELETE QUESTION
# ============================================================

@app.route(
    "/teacher-delete-question/<int:question_id>",
    methods=["POST"]
)
@teacher_required
def teacher_delete_question(question_id):

    question = db.get_or_404(
        Question,
        question_id
    )

    existing_answers = Answer.query.filter_by(
        question_id=question.id
    ).first()

    if existing_answers:

        flash(
            "This question has student answer records "
            "and cannot be deleted.",
            "danger"
        )

        return redirect(
            url_for("teacher_questions")
        )

    try:

        db.session.delete(question)

        db.session.commit()

        flash(
            "Question deleted successfully.",
            "success"
        )

    except Exception:

        db.session.rollback()

        flash(
            "Unable to delete question.",
            "danger"
        )

    return redirect(
        url_for("teacher_questions")
    )


# ============================================================
# 17. TEACHER STUDENTS PAGE
# ============================================================

@app.route("/teacher-students")
@teacher_required
def teacher_students():

    students = User.query.filter_by(
        role="student"
    ).order_by(
        User.name
    ).all()

    return render_template(
        "teacher_students.html",

        students=students
    )


# ============================================================
# 18. TEACHER PERFORMANCE PAGE
# ============================================================

@app.route("/teacher-performance")
@teacher_required
def teacher_performance():

    student_id = request.args.get(
        "student_id",
        type=int
    )

    subject_id = request.args.get(
        "subject_id",
        type=int
    )

    students = User.query.filter_by(
        role="student"
    ).order_by(
        User.name
    ).all()

    subjects = Subject.query.order_by(
        Subject.name
    ).all()

    query = VivaSession.query.join(
        User,
        VivaSession.user_id == User.id
    ).filter(
        User.role == "student"
    )

    if student_id:

        query = query.filter(
            VivaSession.user_id == student_id
        )

    if subject_id:

        query = query.filter(
            VivaSession.subject_id == subject_id
        )

    sessions = query.order_by(
        VivaSession.started_at.desc()
    ).all()

    return render_template(
        "teacher_performance.html",

        students=students,

        subjects=subjects,

        sessions=sessions,

        selected_student=student_id,

        selected_subject=subject_id
    )


# ============================================================
# 19. STUDENT VIVA SETUP
# ============================================================

@app.route(
    "/student-viva/start/<int:subject_id>",
    methods=["GET", "POST"],
    endpoint="start_viva"
)
@student_required
def student_viva_start(subject_id):

    subject = db.get_or_404(
        Subject,
        subject_id
    )

    if request.method == "POST":

        question_type = request.form.get(
            "question_type",
            "mixed"
        ).strip().lower()

        if question_type not in [
            "mixed",
            "mcq",
            "descriptive"
        ]:

            question_type = "mixed"

        available_questions = get_subject_question_query(
            subject.id,
            question_type
        ).all()

        if not available_questions:

            flash(
                "No questions are available for this question type.",
                "warning"
            )

            return redirect(
                url_for(
                    "start_viva",
                    subject_id=subject.id
                )
            )

        question_count = request.form.get(
            "question_count",
            default=10,
            type=int
        )

        if not question_count or question_count < 1:

            question_count = 10

        question_count = min(
            question_count,
            20,
            len(available_questions)
        )

        selected_questions = random.sample(
            available_questions,
            question_count
        )

        viva = VivaSession(
            user_id=current_user.id,
            subject_id=subject.id,
            mode=question_type
        )

        try:

            db.session.add(viva)

            db.session.commit()

        except Exception:

            db.session.rollback()

            flash(
                "Could not create a viva session. Please try again.",
                "danger"
            )

            return redirect(
                url_for("student_dashboard")
            )

        flask_session["viva_question_ids"] = [
            question.id
            for question in selected_questions
        ]

        flask_session["viva_current_index"] = 0

        flask_session["viva_session_id"] = viva.id

        return redirect(
            url_for(
                "attempt_viva",
                session_id=viva.id
            )
        )

    mixed_count = get_subject_question_query(
        subject.id,
        "mixed"
    ).count()

    mcq_count = get_subject_question_query(
        subject.id,
        "mcq"
    ).count()

    desc_count = get_subject_question_query(
        subject.id,
        "descriptive"
    ).count()

    return render_template(
        "student_viva_setup.html",

        subject=subject,

        available_questions=mixed_count,

        mcq_count=mcq_count,

        descriptive_count=desc_count
    )


# ============================================================
# 20. STUDENT VIVA QUESTION PAGE
# ============================================================

@app.route(
    "/student-viva/<int:session_id>",
    methods=["GET", "POST"]
)
@student_required
def attempt_viva(session_id):

    viva = db.get_or_404(
        VivaSession,
        session_id
    )

    if viva.user_id != current_user.id:

        return "Access denied.", 403

    if viva.finished_at:

        return redirect(
            url_for(
                "finish_viva",
                session_id=viva.id
            )
        )

    if flask_session.get("viva_session_id") != viva.id:

        flash(
            "This viva is not active in your current session. "
            "Please start a new viva.",
            "warning"
        )

        return redirect(
            url_for("student_dashboard")
        )

    question_ids = get_viva_question_ids()

    if not question_ids:

        flash(
            "No questions were found for this viva.",
            "warning"
        )

        return redirect(
            url_for("student_dashboard")
        )

    current_index = flask_session.get(
        "viva_current_index",
        0
    )

    try:

        current_index = int(current_index)

    except (TypeError, ValueError):

        current_index = 0

    if current_index >= len(question_ids):

        return redirect(
            url_for(
                "finish_viva",
                session_id=viva.id
            )
        )

    question = db.session.get(
        Question,
        question_ids[current_index]
    )

    if not question:

        flash(
            "Question could not be loaded.",
            "danger"
        )

        return redirect(
            url_for("student_dashboard")
        )

    if request.method == "POST":

        existing_answer = Answer.query.filter_by(
            session_id=viva.id,
            question_id=question.id
        ).first()

        if existing_answer:

            flask_session["viva_current_index"] = (
                current_index + 1
            )

            return redirect(
                url_for(
                    "attempt_viva",
                    session_id=viva.id
                )
            )

        submitted_answer = request.form.get(
            "answer",
            ""
        ).strip()

        if not submitted_answer:

            flash(
                "Please enter or speak your answer before continuing.",
                "warning"
            )

            return render_template(
                "student_viva.html",

                viva=viva,

                question=question,

                current_number=current_index + 1,

                total_questions=len(question_ids)
            )

        marks, feedback, maximum_marks = evaluate_answer(
            question,
            submitted_answer
        )

        answer_record = Answer(
            session_id=viva.id,
            question_id=question.id,
            transcript=submitted_answer,
            marks=marks,
            feedback=feedback
        )

        try:

            db.session.add(answer_record)

            db.session.commit()

        except Exception:

            db.session.rollback()

            flash(
                "Your answer could not be saved. Please submit again.",
                "danger"
            )

            return render_template(
                "student_viva.html",

                viva=viva,

                question=question,

                current_number=current_index + 1,

                total_questions=len(question_ids)
            )

        flask_session["viva_current_index"] = (
            current_index + 1
        )

        return redirect(
            url_for(
                "attempt_viva",
                session_id=viva.id
            )
        )

    return render_template(
        "student_viva.html",

        viva=viva,

        question=question,

        current_number=current_index + 1,

        total_questions=len(question_ids)
    )


# ============================================================
# 21. FINISH VIVA AND GENERATE RESULT
# ============================================================

@app.route(
    "/student-viva/finish/<int:session_id>"
)
@student_required
def finish_viva(session_id):

    viva = db.get_or_404(
        VivaSession,
        session_id
    )

    if viva.user_id != current_user.id:

        return "Access denied.", 403

    # If already completed, show the saved result again.

    if viva.finished_at:

        answers, total_marks, maximum_marks, percentage = (
            calculate_viva_result(viva)
        )

        return render_template(
            "student_viva_result.html",

            viva=viva,

            answers=answers,

            total_questions=len(answers),

            total_marks=total_marks,

            maximum_marks=maximum_marks,

            percentage=percentage,

            readiness=viva.readiness or "Needs Improvement"
        )

    if flask_session.get("viva_session_id") != viva.id:

        flash(
            "This viva is not active in your current session.",
            "warning"
        )

        return redirect(
            url_for("student_dashboard")
        )

    question_ids = get_viva_question_ids()

    current_index = flask_session.get(
        "viva_current_index",
        0
    )

    # Prevent finishing the viva before all questions are answered.

    if question_ids and current_index < len(question_ids):

        flash(
            "Please answer all questions before finishing the viva.",
            "warning"
        )

        return redirect(
            url_for(
                "attempt_viva",
                session_id=viva.id
            )
        )

    answers, total_marks, maximum_marks, percentage = (
        calculate_viva_result(viva)
    )

    if percentage >= 75:

        readiness = "Ready"

    elif percentage >= 50:

        readiness = "Moderate"

    else:

        readiness = "Needs Improvement"

    viva.percent = percentage

    viva.readiness = readiness

    viva.finished_at = func.now()

    try:

        db.session.commit()

    except Exception:

        db.session.rollback()

        flash(
            "Could not save the final viva result.",
            "danger"
        )

        return redirect(
            url_for("student_dashboard")
        )

    # Clear active viva data after completion.

    flask_session.pop(
        "viva_question_ids",
        None
    )

    flask_session.pop(
        "viva_current_index",
        None
    )

    flask_session.pop(
        "viva_session_id",
        None
    )

    return render_template(
        "student_viva_result.html",

        viva=viva,

        answers=answers,

        total_questions=len(question_ids),

        total_marks=total_marks,

        maximum_marks=maximum_marks,

        percentage=percentage,

        readiness=readiness
    )
# ============================================================
# PHASE 7 — WEAK TOPIC IDENTIFICATION
# ============================================================

@app.route("/student-weak-topics")
@student_required
def student_weak_topics():

    student = current_user

    # Fetch answers from completed viva sessions only.

    answers = Answer.query.join(
        VivaSession,
        Answer.session_id == VivaSession.id
    ).filter(
        VivaSession.user_id == student.id,
        VivaSession.finished_at.isnot(None)
    ).all()

    topic_performance = {}

    for answer in answers:

        question = answer.question

        if not question:
            continue

        topic = db.session.get(
            Topic,
            question.topic_id
        )

        if not topic:
            continue

        unit = db.session.get(
            Unit,
            topic.unit_id
        )

        if not unit:
            continue

        subject = db.session.get(
            Subject,
            unit.subject_id
        )

        if not subject:
            continue

        topic_id = topic.id

        if topic_id not in topic_performance:

            topic_performance[topic_id] = {

                "topic": topic.name,

                "subject": subject.name,

                "unit": unit.title,

                "earned_marks": 0,

                "maximum_marks": 0,

                "attempts": 0

            }

        maximum_marks = (
            1
            if question.qtype == "mcq"
            else 4
        )

        topic_performance[topic_id]["earned_marks"] += float(
            answer.marks or 0
        )

        topic_performance[topic_id]["maximum_marks"] += (
            maximum_marks
        )

        topic_performance[topic_id]["attempts"] += 1

    weak_topics = []

    improvement_topics = []

    strong_topics = []

    for topic_id, data in topic_performance.items():

        maximum = data["maximum_marks"]

        earned = data["earned_marks"]

        percentage = (
            earned / maximum * 100
            if maximum > 0
            else 0
        )

        data["percentage"] = round(
            percentage,
            2
        )

        data["earned_marks"] = round(
            earned,
            2
        )

        if percentage < 60:

            data["status"] = "Weak"

            data["recommendation"] = (
                "Revise the fundamentals of this topic "
                "and practise more questions."
            )

            weak_topics.append(data)

        elif percentage < 75:

            data["status"] = "Needs Improvement"

            data["recommendation"] = (
                "Review important concepts and practise "
                "additional questions."
            )

            improvement_topics.append(data)

        else:

            data["status"] = "Strong"

            data["recommendation"] = (
                "Good performance! Continue practising "
                "to maintain your understanding."
            )

            strong_topics.append(data)

    # Sort topics from lowest to highest performance.

    weak_topics.sort(
        key=lambda item: item["percentage"]
    )

    improvement_topics.sort(
        key=lambda item: item["percentage"]
    )

    strong_topics.sort(
        key=lambda item: item["percentage"],
        reverse=True
    )

    return render_template(
        "student_weak_topics.html",

        weak_topics=weak_topics,

        improvement_topics=improvement_topics,

        strong_topics=strong_topics,

        total_topics=len(topic_performance)
    )
# ============================================================
# 22. LOGOUT
# ============================================================

@app.route(
    "/logout",
    methods=["POST"]
)
@login_required
def logout():

    logout_user()

    flask_session.pop(
        "viva_question_ids",
        None
    )

    flask_session.pop(
        "viva_current_index",
        None
    )

    flask_session.pop(
        "viva_session_id",
        None
    )

    flash(
        "You have been logged out successfully.",
        "success"
    )

    return redirect(
        url_for("home")
    )


# ============================================================
# 23. DATABASE INITIALIZATION
# ============================================================

with app.app_context():

    db.create_all()

# ============================================================
# PHASE 8 — PERSONALISED REVISION RECOMMENDATIONS
# ============================================================


# ------------------------------------------------------------
# 1. GENERATE PERSONALised REVISION RECOMMENDATIONS
# ------------------------------------------------------------

@app.route("/student-revision-plan")
@student_required
def student_revision_plan():

    student = current_user

    # Fetch completed viva answers
    answers = Answer.query.join(
        VivaSession,
        Answer.session_id == VivaSession.id
    ).filter(
        VivaSession.user_id == student.id,
        VivaSession.finished_at.isnot(None)
    ).all()

    topic_performance = {}

    # Calculate topic-wise performance
    for answer in answers:

        question = answer.question

        if not question:
            continue

        topic = db.session.get(Topic, question.topic_id)

        if not topic:
            continue

        unit = db.session.get(Unit, topic.unit_id)

        if not unit:
            continue

        subject = db.session.get(Subject, unit.subject_id)

        if not subject:
            continue

        if topic.id not in topic_performance:

            topic_performance[topic.id] = {
                "topic": topic,
                "subject": subject.name,
                "unit": unit.title,
                "earned": 0,
                "maximum": 0,
                "attempts": 0
            }

        maximum_marks = (
            1 if question.qtype == "mcq" else 4
        )

        topic_performance[topic.id]["earned"] += float(
            answer.marks or 0
        )

        topic_performance[topic.id]["maximum"] += maximum_marks

        topic_performance[topic.id]["attempts"] += 1

    # Generate or update revision tasks
    for topic_id, data in topic_performance.items():

        maximum = data["maximum"]

        earned = data["earned"]

        percentage = (
            earned / maximum * 100
            if maximum > 0
            else 0
        )

        percentage = round(percentage, 2)

        # Assign priority and recommendations
        if percentage < 60:

            priority = "High"

            recommendation = (
                "Revise the fundamental concepts of this topic. "
                "Read your notes, practise MCQs and attempt "
                "descriptive questions to improve understanding."
            )

        elif percentage < 75:

            priority = "Medium"

            recommendation = (
                "Review important concepts and definitions. "
                "Practise additional MCQs and descriptive "
                "questions to strengthen your understanding."
            )

        else:

            priority = "Low"

            recommendation = (
                "You have performed well in this topic. "
                "Revise important points occasionally and "
                "continue practising to maintain your performance."
            )

        # Check whether a task already exists
        task = RevisionTask.query.filter_by(
            user_id=student.id,
            topic_id=topic_id
        ).first()

        if task is None:

            task = RevisionTask(
                user_id=student.id,
                topic_id=topic_id,
                performance=percentage,
                attempts=data["attempts"],
                priority=priority,
                recommendation=recommendation,
                practice_mcq=True,
                practice_descriptive=True,
                status="Pending"
            )

            db.session.add(task)

        else:

            # Update the task using latest performance
            task.performance = percentage

            task.attempts = data["attempts"]

            task.priority = priority

            task.recommendation = recommendation

    db.session.commit()

    # Fetch all revision tasks for this student
    tasks = RevisionTask.query.filter_by(
        user_id=student.id
    ).all()

    # Sort tasks by priority and performance
    priority_order = {
        "High": 1,
        "Medium": 2,
        "Low": 3
    }

    tasks.sort(
        key=lambda task: (
            priority_order.get(task.priority, 4),
            task.performance
        )
    )

    total_tasks = len(tasks)

    completed_tasks = sum(
        1 for task in tasks
        if task.status == "Completed"
    )

    pending_tasks = total_tasks - completed_tasks

    completion_percentage = (
        round(completed_tasks / total_tasks * 100, 2)
        if total_tasks > 0
        else 0
    )

    return render_template(
        "student_revision_plan.html",
        tasks=tasks,
        total_tasks=total_tasks,
        completed_tasks=completed_tasks,
        pending_tasks=pending_tasks,
        completion_percentage=completion_percentage
    )


# ------------------------------------------------------------
# 2. MARK REVISION TASK AS COMPLETED
# ------------------------------------------------------------

@app.route(
    "/complete-revision-task/<int:task_id>",
    methods=["POST"]
)
@student_required
def complete_revision_task(task_id):

    task = db.session.get(RevisionTask, task_id)

    if task is None or task.user_id != current_user.id:

        flash(
            "Revision task not found.",
            "danger"
        )

        return redirect(
            url_for("student_revision_plan")
        )

    if task.status == "Completed":

        task.status = "Pending"
        task.completed_at = None

        flash(
            "Revision task marked as pending.",
            "info"
        )

    else:

        task.status = "Completed"
        task.completed_at = datetime.utcnow()

        flash(
            "Congratulations! Revision task completed.",
            "success"
        )

    db.session.commit()

    return redirect(
        url_for("student_revision_plan")
    )

# ============================================================
# PHASE 9 — PERFORMANCE ANALYTICS
# ============================================================


# ------------------------------------------------------------
# 1. STUDENT PERFORMANCE ANALYTICS
# ------------------------------------------------------------

@app.route("/student-analytics")
@student_required
def student_analytics():

    student_id = current_user.id

    # --------------------------------------------------------
    # A. SESSION STATISTICS
    # --------------------------------------------------------

    all_sessions = VivaSession.query.filter_by(
        user_id=student_id
    ).all()

    completed_sessions = VivaSession.query.filter(
        VivaSession.user_id == student_id,
        VivaSession.finished_at.isnot(None)
    ).order_by(
        VivaSession.finished_at.asc()
    ).all()

    total_sessions = len(all_sessions)

    completed_count = len(completed_sessions)

    pending_sessions = total_sessions - completed_count

    average_score = (
        sum(float(s.percent or 0) for s in completed_sessions)
        / completed_count
        if completed_count > 0
        else 0
    )

    highest_score = max(
        (float(s.percent or 0) for s in completed_sessions),
        default=0
    )

    # --------------------------------------------------------
    # B. SUBJECT-WISE PERFORMANCE
    # --------------------------------------------------------

    subject_performance = {}

    for viva in completed_sessions:

        subject = db.session.get(
            Subject,
            viva.subject_id
        )

        if not subject:
            continue

        if subject.id not in subject_performance:

            subject_performance[subject.id] = {
                "name": subject.name,
                "scores": [],
                "attempts": 0
            }

        subject_performance[subject.id]["scores"].append(
            float(viva.percent or 0)
        )

        subject_performance[subject.id]["attempts"] += 1

    subject_labels = []
    subject_scores = []

    subject_data = []

    for data in subject_performance.values():

        average = sum(data["scores"]) / len(data["scores"])

        subject_labels.append(data["name"])

        subject_scores.append(round(average, 2))

        subject_data.append({
            "name": data["name"],
            "average": round(average, 2),
            "attempts": data["attempts"]
        })

    # --------------------------------------------------------
    # C. PERFORMANCE TREND
    # --------------------------------------------------------

    trend_labels = []

    trend_scores = []

    for viva in completed_sessions:

        trend_labels.append(
            viva.finished_at.strftime("%d %b %Y")
            if viva.finished_at
            else "Unknown"
        )

        trend_scores.append(
            round(float(viva.percent or 0), 2)
        )

    # --------------------------------------------------------
    # D. MCQ VS DESCRIPTIVE PERFORMANCE
    # --------------------------------------------------------

    answers = Answer.query.join(
        VivaSession,
        Answer.session_id == VivaSession.id
    ).filter(
        VivaSession.user_id == student_id,
        VivaSession.finished_at.isnot(None)
    ).all()

    question_type_data = {
        "mcq": {
            "earned": 0,
            "maximum": 0,
            "attempts": 0
        },
        "descriptive": {
            "earned": 0,
            "maximum": 0,
            "attempts": 0
        }
    }

    for answer in answers:

        question = answer.question

        if not question:
            continue

        qtype = question.qtype.lower()

        if qtype not in question_type_data:
            continue

        maximum = 1 if qtype == "mcq" else 4

        question_type_data[qtype]["earned"] += float(
            answer.marks or 0
        )

        question_type_data[qtype]["maximum"] += maximum

        question_type_data[qtype]["attempts"] += 1

    mcq_percentage = (
        question_type_data["mcq"]["earned"]
        / question_type_data["mcq"]["maximum"] * 100
        if question_type_data["mcq"]["maximum"] > 0
        else 0
    )

    descriptive_percentage = (
        question_type_data["descriptive"]["earned"]
        / question_type_data["descriptive"]["maximum"] * 100
        if question_type_data["descriptive"]["maximum"] > 0
        else 0
    )

    # --------------------------------------------------------
    # E. TOPIC-WISE PERFORMANCE
    # --------------------------------------------------------

    topic_performance = {}

    for answer in answers:

        question = answer.question

        if not question:
            continue

        topic = db.session.get(
            Topic,
            question.topic_id
        )

        if not topic:
            continue

        if topic.id not in topic_performance:

            topic_performance[topic.id] = {
                "name": topic.name,
                "earned": 0,
                "maximum": 0,
                "attempts": 0
            }

        maximum = 1 if question.qtype == "mcq" else 4

        topic_performance[topic.id]["earned"] += float(
            answer.marks or 0
        )

        topic_performance[topic.id]["maximum"] += maximum

        topic_performance[topic.id]["attempts"] += 1

    topic_data = []

    for data in topic_performance.values():

        percentage = (
            data["earned"] / data["maximum"] * 100
            if data["maximum"] > 0
            else 0
        )

        topic_data.append({
            "name": data["name"],
            "percentage": round(percentage, 2),
            "attempts": data["attempts"]
        })

    topic_data.sort(
        key=lambda item: item["percentage"]
    )

    weak_topic_data = topic_data[:5]

    strong_topic_data = sorted(
        topic_data,
        key=lambda item: item["percentage"],
        reverse=True
    )[:5]

    # --------------------------------------------------------
    # F. RENDER ANALYTICS PAGE
    # --------------------------------------------------------

    return render_template(
        "student_analytics.html",

        total_sessions=total_sessions,
        completed_count=completed_count,
        pending_sessions=pending_sessions,

        average_score=round(average_score, 2),
        highest_score=round(highest_score, 2),

        subject_data=subject_data,
        subject_labels=subject_labels,
        subject_scores=subject_scores,

        trend_labels=trend_labels,
        trend_scores=trend_scores,

        mcq_percentage=round(mcq_percentage, 2),
        descriptive_percentage=round(
            descriptive_percentage, 2
        ),

        mcq_attempts=question_type_data["mcq"]["attempts"],
        descriptive_attempts=question_type_data["descriptive"]["attempts"],

        weak_topic_data=weak_topic_data,
        strong_topic_data=strong_topic_data
    )

# ============================================================
# 2. TEACHER PERFORMANCE ANALYTICS
# ============================================================

@app.route("/teacher-analytics")
@teacher_required
def teacher_analytics():

    # --------------------------------------------------------
    # A. GET ALL STUDENTS
    # --------------------------------------------------------

    students = User.query.filter_by(
        role="student"
    ).all()

    total_students = len(students)

    # --------------------------------------------------------
    # B. GET COMPLETED VIVA SESSIONS
    # --------------------------------------------------------

    all_sessions = VivaSession.query.all()

    completed_sessions = VivaSession.query.filter(
        VivaSession.finished_at.isnot(None)
    ).all()

    total_sessions = len(all_sessions)

    completed_count = len(completed_sessions)

    # --------------------------------------------------------
    # C. OVERALL CLASS PERFORMANCE
    # --------------------------------------------------------

    overall_average = (
        sum(float(s.percent or 0) for s in completed_sessions)
        / completed_count
        if completed_count > 0
        else 0
    )

    highest_score = max(
        (float(s.percent or 0) for s in completed_sessions),
        default=0
    )

    # --------------------------------------------------------
    # D. STUDENT-WISE PERFORMANCE
    # --------------------------------------------------------

    student_data = []

    for student in students:

        student_sessions = [
            session for session in completed_sessions
            if session.user_id == student.id
        ]

        attempts = len(student_sessions)

        if attempts:

            average = sum(
                float(s.percent or 0)
                for s in student_sessions
            ) / attempts

            best_score = max(
                float(s.percent or 0)
                for s in student_sessions
            )

        else:

            average = 0
            best_score = 0

        student_data.append({

            "id": student.id,
            "name": student.name,
            "roll_no": student.roll_no or "Not Provided",
            "email": student.email,
            "attempts": attempts,
            "average": round(average, 2),
            "best_score": round(best_score, 2)

        })

    student_data.sort(
        key=lambda item: item["average"],
        reverse=True
    )

    # --------------------------------------------------------
    # E. TOP PERFORMING STUDENTS
    # --------------------------------------------------------

    top_students = [
        student for student in student_data
        if student["attempts"] > 0
    ][:5]

    # --------------------------------------------------------
    # F. STUDENTS NEEDING IMPROVEMENT
    # --------------------------------------------------------

    weak_students = sorted(

        [
            student for student in student_data
            if student["attempts"] > 0
        ],

        key=lambda item: item["average"]

    )[:5]

    # --------------------------------------------------------
    # G. SUBJECT-WISE CLASS PERFORMANCE
    # --------------------------------------------------------

    subject_performance = {}

    for session in completed_sessions:

        subject = db.session.get(
            Subject,
            session.subject_id
        )

        if not subject:
            continue

        subject_name = subject.name

        if subject_name not in subject_performance:

            subject_performance[subject_name] = {
                "total": 0,
                "attempts": 0
            }

        subject_performance[subject_name]["total"] += float(
            session.percent or 0
        )

        subject_performance[subject_name]["attempts"] += 1

    subject_data = []

    for subject_name, data in subject_performance.items():

        average = (
            data["total"] / data["attempts"]
        )

        subject_data.append({

            "name": subject_name,
            "average": round(average, 2),
            "attempts": data["attempts"]

        })

    # --------------------------------------------------------
    # H. CHART DATA
    # --------------------------------------------------------

    student_labels = [
        student["name"]
        for student in student_data
        if student["attempts"] > 0
    ]

    student_scores = [
        student["average"]
        for student in student_data
        if student["attempts"] > 0
    ]

    subject_labels = [
        subject["name"]
        for subject in subject_data
    ]

    subject_scores = [
        subject["average"]
        for subject in subject_data
    ]

    # --------------------------------------------------------
    # I. RENDER TEACHER ANALYTICS PAGE
    # --------------------------------------------------------

    return render_template(

        "teacher_analytics.html",

        total_students=total_students,

        total_sessions=total_sessions,

        completed_count=completed_count,

        overall_average=round(overall_average, 2),

        highest_score=round(highest_score, 2),

        student_data=student_data,

        top_students=top_students,

        weak_students=weak_students,

        subject_data=subject_data,

        student_labels=student_labels,

        student_scores=student_scores,

        subject_labels=subject_labels,

        subject_scores=subject_scores

    )

# ============================================================
# 24. RUN APPLICATION
# ============================================================
if __name__ == "__main__":

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=os.environ.get("FLASK_DEBUG") == "1"
    )