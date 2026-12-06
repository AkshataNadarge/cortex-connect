import csv
import json
import os

from app import app
from extensions import db
from models import Subject, Unit, Topic, Question


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")

SYLLABUS_FILE = os.path.join(DATA_DIR, "syllabus.csv")

QUESTION_FILES = [
    "c_questions.csv",
    "java_questions.csv",
    "c_descriptive_questions.csv",
    "java_descriptive_questions.csv"
]


def read_csv(filename):
    path = os.path.join(DATA_DIR, filename)

    if not os.path.exists(path):
        raise FileNotFoundError(f"File not found: {path}")

    with open(path, "r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def normalize(value):
    return " ".join((value or "").strip().lower().split())


def import_syllabus():
    print("\nImporting syllabus...")

    rows = read_csv("syllabus.csv")

    subjects = {}
    units = {}
    topics = {}

    for row in rows:
        subject_name = row["subject"].strip()
        unit_no = int(row["unit_no"])
        unit_title = row["unit_title"].strip()
        unit_marks = int(row["unit_marks"])
        topic_name = row["topic"].strip()

        subject = Subject.query.filter_by(name=subject_name).first()

        if subject is None:
            subject = Subject(name=subject_name)
            db.session.add(subject)
            db.session.flush()

        subjects[subject_name] = subject

        unit_key = (subject.id, unit_no)

        unit = Unit.query.filter_by(
            subject_id=subject.id,
            unit_no=unit_no
        ).first()

        if unit is None:
            unit = Unit(
                subject_id=subject.id,
                unit_no=unit_no,
                title=unit_title,
                marks=unit_marks
            )
            db.session.add(unit)
            db.session.flush()

        units[unit_key] = unit

        topic_key = (unit.id, normalize(topic_name))

        topic = Topic.query.filter_by(
            unit_id=unit.id,
            name=topic_name
        ).first()

        if topic is None:
            topic = Topic(
                unit_id=unit.id,
                name=topic_name,
                important=False
            )
            db.session.add(topic)
            db.session.flush()

        topics[topic_key] = topic

    db.session.commit()

    print(f"Subjects processed: {len(subjects)}")
    print(f"Units processed: {len(units)}")
    print(f"Topics processed: {len(topics)}")

    return subjects, units, topics


def import_questions():
    print("\nImporting question banks...")

    total_imported = 0
    total_skipped = 0

    for filename in QUESTION_FILES:
        print(f"\nReading {filename}...")

        rows = read_csv(filename)
        imported = 0
        skipped = 0

        for row in rows:
            subject_name = row["subject"].strip()
            topic_name = row["topic"].strip()
            qtype = row["qtype"].strip().lower()

            if qtype == "desc":
                qtype = "descriptive"

            if qtype not in ("mcq", "descriptive"):
                raise ValueError(
                    f"Unsupported question type '{qtype}' in {filename}"
                )

            subject = Subject.query.filter_by(
                name=subject_name
            ).first()

            if subject is None:
                raise ValueError(
                    f"Subject not found: {subject_name}"
                )

            matching_topics = (
                Topic.query
                .join(Unit)
                .filter(
                    Unit.subject_id == subject.id,
                    db.func.lower(Topic.name) == normalize(topic_name)
                )
                .all()
            )

            if len(matching_topics) != 1:
                raise ValueError(
                    f"Topic '{topic_name}' matched {len(matching_topics)} "
                    f"topics for subject '{subject_name}'. "
                    "Import stopped to prevent incorrect mapping."
                )

            topic = matching_topics[0]

            question_text = row["text"].strip()

            if not question_text:
                raise ValueError(
                    f"Empty question found in {filename}"
                )

            existing = Question.query.filter_by(
                topic_id=topic.id,
                qtype=qtype,
                text=question_text
            ).first()

            if existing:
                skipped += 1
                continue

            options_text = row.get("options", "").strip()

            # Preserve options as JSON text when present.
            if options_text:
                try:
                    json.loads(options_text)
                except json.JSONDecodeError:
                    pass

            important_value = (
                row.get("important", "").strip().lower()
            )

            question = Question(
                topic_id=topic.id,
                qtype=qtype,
                text=question_text,
                options=options_text or None,
                correct=row.get("correct", "").strip() or None,
                model_answer=row.get("model_answer", "").strip() or None,
                keywords=row.get("keywords", "").strip() or None,
                important=important_value in ("yes", "true", "1", "y")
            )

            db.session.add(question)
            imported += 1

        db.session.commit()

        total_imported += imported
        total_skipped += skipped

        print(f"Imported: {imported}")
        print(f"Skipped duplicates: {skipped}")

    print("\nQuestion import completed!")
    print(f"Total imported: {total_imported}")
    print(f"Total skipped: {total_skipped}")


if __name__ == "__main__":
    with app.app_context():
        try:
            import_syllabus()
            import_questions()

        except Exception as error:
            db.session.rollback()
            print("\nIMPORT FAILED!")
            print(error)
            raise
