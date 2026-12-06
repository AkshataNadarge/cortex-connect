from getpass import getpass

from app import app
from extensions import db
from models import User


def create_teacher():

    print("\n================================")
    print("       CORTEX CONNECT")
    print("       TEACHER ACCOUNT")
    print("================================\n")

    name = input("Enter teacher name: ").strip()

    email = input("Enter teacher email: ").strip().lower()

    password = getpass("Create password: ")

    confirm_password = getpass("Confirm password: ")

    # Validate input
    if not name or not email or not password:
        print("\nError: All fields are required.")
        return

    if len(password) < 8:
        print("\nError: Password must contain at least 8 characters.")
        return

    if password != confirm_password:
        print("\nError: Passwords do not match.")
        return

    with app.app_context():

        # Check whether email already exists
        existing_user = User.query.filter_by(email=email).first()

        if existing_user:
            print("\nError: This email is already registered.")
            return

        # Create teacher account
        teacher = User(
            name=name,
            email=email,
            role="teacher"
        )

        teacher.set_password(password)

        try:

            db.session.add(teacher)

            db.session.commit()

            print("\n================================")
            print("Teacher account created!")
            print("================================")

            print(f"Name: {teacher.name}")
            print(f"Email: {teacher.email}")
            print("Role: Teacher")

            print("\nYou can now log in through the Teacher Portal.")

        except Exception as error:

            db.session.rollback()

            print("\nUnable to create teacher account.")
            print("Error:", error)


if __name__ == "__main__":
    create_teacher()