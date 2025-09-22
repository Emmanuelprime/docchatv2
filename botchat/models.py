# app/models.py
from datetime import datetime
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
import uuid
from . import db, login_manager

def generate_uuid():
    return str(uuid.uuid4())

class User(db.Model, UserMixin):
    __tablename__ = "users"

    id = db.Column(db.String, primary_key=True, default=generate_uuid)
    username = db.Column(db.String(100), unique=True, nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    sessions = db.relationship("Session", backref="user", cascade="all, delete-orphan", lazy=True)

    def __repr__(self):
        return f"<User {self.username}>"

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(user_id)

class Session(db.Model):
    __tablename__ = "sessions"

    id = db.Column(db.String, primary_key=True, default=generate_uuid)
    user_id = db.Column(db.String, db.ForeignKey("users.id"), nullable=False)
    session_name = db.Column(db.String(150), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    documents = db.relationship("Document", backref="session", cascade="all, delete-orphan", lazy=True)
    messages = db.relationship("ChatMessage", backref="session", cascade="all, delete-orphan", lazy=True)

    def __repr__(self):
        return f"<Session {self.session_name}>"

class Document(db.Model):
    __tablename__ = "documents"

    id = db.Column(db.String, primary_key=True, default=generate_uuid)
    session_id = db.Column(db.String, db.ForeignKey("sessions.id"), nullable=False)
    filename = db.Column(db.String(200), nullable=False)
    file_path = db.Column(db.String(300), nullable=False)
    uploaded_at = db.Column(db.DateTime, default=datetime.utcnow)
    chroma_doc_id = db.Column(db.String(200), nullable=True)

    def __repr__(self):
        return f"<Document {self.filename}>"

class ChatMessage(db.Model):
    __tablename__ = "chat_messages"

    id = db.Column(db.String, primary_key=True, default=generate_uuid)
    session_id = db.Column(db.String, db.ForeignKey("sessions.id"), nullable=False)
    role = db.Column(db.String(50), nullable=False)  # 'user' or 'assistant'
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f"<ChatMessage {self.role}: {self.message[:30]}...>"
