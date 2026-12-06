from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager

# Database object
db = SQLAlchemy()

# Login manager object
login_manager = LoginManager()