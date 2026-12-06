from datetime import datetime

from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from extensions import db


# ============================================================
# 1. USER MODEL
# ============================================================

class User(UserMixin, db.Model):

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.String(100), nullable=False)

    roll_no = db.Column(db.String(30), unique=True, nullable=True)

    email = db.Column(db.String(120), unique=True, nullable=True)

    password_hash = db.Column(db.String(255), nullable=False)

    role = db.Column(db.String(20), nullable=False)

    sessions = db.relationship(
        "VivaSession",
        backref="student",
        lazy=True
    )

    revision_tasks = db.relationship(
        "RevisionTask",
        backref="student",
        cascade="all, delete-orphan",
        lazy=True
    )

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


# ============================================================
# 2. SUBJECT MODEL
# ============================================================

class Subject(db.Model):

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.String(100), unique=True, nullable=False)

    units = db.relationship(
        "Unit",
        backref="subject",
        cascade="all, delete-orphan",
        lazy=True
    )

    sessions = db.relationship(
        "VivaSession",
        backref="subject",
        lazy=True
    )


# ============================================================
# 3. UNIT MODEL
# ============================================================

class Unit(db.Model):

    id = db.Column(db.Integer, primary_key=True)

    subject_id = db.Column(
        db.Integer,
        db.ForeignKey("subject.id"),
        nullable=False
    )

    unit_no = db.Column(db.Integer, nullable=False)

    title = db.Column(db.String(200), nullable=False)

    marks = db.Column(db.Integer)

    topics = db.relationship(
        "Topic",
        backref="unit",
        cascade="all, delete-orphan",
        lazy=True
    )


# ============================================================
# 4. TOPIC MODEL
# ============================================================

class Topic(db.Model):

    id = db.Column(db.Integer, primary_key=True)

    unit_id = db.Column(
        db.Integer,
        db.ForeignKey("unit.id"),
        nullable=False
    )

    name = db.Column(db.String(200), nullable=False)

    important = db.Column(db.Boolean, default=False)

    note = db.Column(db.Text)

    questions = db.relationship(
        "Question",
        backref="topic",
        cascade="all, delete-orphan",
        lazy=True
    )

    revision_tasks = db.relationship(
        "RevisionTask",
        backref="topic",
        cascade="all, delete-orphan",
        lazy=True
    )


# ============================================================
# 5. QUESTION MODEL
# ============================================================

class Question(db.Model):

    id = db.Column(db.Integer, primary_key=True)

    topic_id = db.Column(
        db.Integer,
        db.ForeignKey("topic.id"),
        nullable=False
    )

    qtype = db.Column(db.String(30), nullable=False)

    text = db.Column(db.Text, nullable=False)

    options = db.Column(db.Text)

    correct = db.Column(db.String(10))

    model_answer = db.Column(db.Text)

    keywords = db.Column(db.Text)

    important = db.Column(db.Boolean, default=False)


# ============================================================
# 6. VIVA SESSION MODEL
# ============================================================

class VivaSession(db.Model):

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    subject_id = db.Column(
        db.Integer,
        db.ForeignKey("subject.id"),
        nullable=False
    )

    mode = db.Column(db.String(30), nullable=False)

    started_at = db.Column(db.DateTime, default=db.func.now())

    finished_at = db.Column(db.DateTime)

    percent = db.Column(db.Float, default=0)

    readiness = db.Column(db.String(30))

    answers = db.relationship(
        "Answer",
        backref="viva_session",
        cascade="all, delete-orphan",
        lazy=True
    )


# ============================================================
# 7. ANSWER MODEL
# ============================================================

class Answer(db.Model):

    id = db.Column(db.Integer, primary_key=True)

    session_id = db.Column(
        db.Integer,
        db.ForeignKey("viva_session.id"),
        nullable=False
    )

    question_id = db.Column(
        db.Integer,
        db.ForeignKey("question.id"),
        nullable=False
    )

    transcript = db.Column(db.Text)

    marks = db.Column(db.Float, default=0)

    feedback = db.Column(db.Text)

    question = db.relationship("Question")


# ============================================================
# 8. REVISION TASK MODEL — PHASE 8
# ============================================================

class RevisionTask(db.Model):

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    topic_id = db.Column(
        db.Integer,
        db.ForeignKey("topic.id"),
        nullable=False
    )

    # Performance when the task was generated
    performance = db.Column(
        db.Float,
        default=0
    )

    attempts = db.Column(
        db.Integer,
        default=0
    )

    # High, Medium or Low
    priority = db.Column(
        db.String(20),
        nullable=False,
        default="Medium"
    )

    # Revision instructions
    recommendation = db.Column(db.Text)

    # Suggested practice
    practice_mcq = db.Column(
        db.Boolean,
        default=True
    )

    practice_descriptive = db.Column(
        db.Boolean,
        default=True
    )

    # Pending or Completed
    status = db.Column(
        db.String(20),
        default="Pending",
        nullable=False
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )

    completed_at = db.Column(db.DateTime)

    __table_args__ = (
        db.UniqueConstraint(
            "user_id",
            "topic_id",
            name="unique_student_revision_topic"
        ),
    )