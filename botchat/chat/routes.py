import os
import tempfile
import datetime
import uuid

from flask import Blueprint, render_template, request, redirect, url_for, flash
from flask_login import login_required, current_user

from langchain_community.embeddings import HuggingFaceBgeEmbeddings
from langchain_community.vectorstores import Chroma
from langchain.text_splitter import RecursiveCharacterTextSplitter
from langchain_community.document_loaders import PyPDFLoader
import google.generativeai as genai

from botchat.models import db, Session, Document, ChatMessage

from dotenv import load_dotenv
load_dotenv()

main_bp = Blueprint("main", __name__)

UPLOAD_DIR = os.path.join(tempfile.gettempdir(), "rag_uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)

API_KEY = os.getenv("GOOGLE_API_KEY")
genai.configure(api_key=API_KEY)

embedding_function = HuggingFaceBgeEmbeddings(
    model_name='ibm-granite/granite-embedding-small-english-r2',
    model_kwargs={'device': 'cpu'}
)


def get_session_vector_dir(session_id):
    return os.path.join(UPLOAD_DIR, f"chroma_db_{session_id}")

def get_relevant_context_from_db(query, vector_db):
    """Retrieve relevant chunks from Chroma DB for a given query."""
    context = ""
    search_results = vector_db.similarity_search(query, k=6)
    for result in search_results:
        context += result.page_content + "\n"
    return context

def generate_rag_prompt(query, context, history=None, history_turns=5):
    escaped = context.replace("'", "").replace('"', "").replace("\n", " ")
    history_str = ""
    if history:
        for turn in history[-history_turns:]:
            history_str += f"User: {turn['user']}\nBot: {turn['bot']}\n"

    return f"""
    You are a helpful and concise AI assistant.
    Use the context below to answer the question.

    Conversation so far:
    {history_str}

    QUESTION: {query}
    CONTEXT: {escaped}

    ANSWER:
    """

def generate_answer(prompt):
    model = genai.GenerativeModel('gemini-2.5-flash')
    response = model.generate_content(prompt)
    return response.text

# --- Routes ---
@main_bp.route("/")
def home():
    return render_template("home.html")


@main_bp.route("/dashboard")
@login_required
def dashboard():
    sessions = Session.query.filter_by(user_id=current_user.id).order_by(Session.created_at.desc()).all()
    active_session = sessions[0] if sessions else None
    chat_history = []

    if active_session:
        messages = ChatMessage.query.filter_by(session_id=active_session.id).order_by(ChatMessage.created_at.asc()).all()
        chat_history = [{"user": m.message, "bot": ""} if m.role == "user" else {"user": "", "bot": m.message} for m in messages]

    year = datetime.datetime.now().year
    return render_template("chat.html", history=chat_history, sessions=sessions, active_session=active_session, year=year)

@main_bp.route("/new_session", methods=["POST"])
@login_required
def new_session():
    session_name = request.form.get("session_name") or f"Session {uuid.uuid4().hex[:6]}"
    new_sess = Session(user_id=current_user.id, session_name=session_name)
    db.session.add(new_sess)
    db.session.commit()

    os.makedirs(get_session_vector_dir(new_sess.id), exist_ok=True)

    flash(f"New session '{session_name}' created.", "success")
    return redirect(url_for("main.dashboard"))

@main_bp.route("/switch_session/<session_id>", methods=["GET","POST"])
@login_required
def switch_session(session_id):
    session_obj = Session.query.filter_by(id=session_id, user_id=current_user.id).first()
    if not session_obj:
        flash("Session not found or not yours.", "danger")
        return redirect(url_for("main.dashboard"))

    return redirect(url_for("main.view_session", session_id=session_id))

@main_bp.route("/session/<session_id>")
@login_required
def view_session(session_id):
    sessions = Session.query.filter_by(user_id=current_user.id).order_by(Session.created_at.desc()).all()
    active_session = Session.query.get_or_404(session_id)

    if active_session.user_id != current_user.id:
        flash("You don't have permission to access this session.", "danger")
        return redirect(url_for("main.dashboard"))

    messages = ChatMessage.query.filter_by(session_id=session_id).order_by(ChatMessage.created_at.asc()).all()
    chat_history = [{"user": m.message, "bot": ""} if m.role == "user" else {"user": "", "bot": m.message} for m in messages]

    year = datetime.datetime.now().year
    return render_template("chat.html", history=chat_history, sessions=sessions, active_session=active_session, year=year)

@main_bp.route("/chat/<session_id>", methods=["POST"])
@login_required
def chat(session_id):
    active_session = Session.query.get_or_404(session_id)

    if active_session.user_id != current_user.id:
        flash("Unauthorized access.", "danger")
        return redirect(url_for("main.dashboard"))

    query = request.form.get("query")
    if not query:
        flash("Please enter a query.", "warning")
        return redirect(url_for("main.view_session", session_id=session_id))

    vector_db = Chroma(
        persist_directory=get_session_vector_dir(session_id),
        embedding_function=embedding_function
    )

    context = get_relevant_context_from_db(query, vector_db)

    messages = ChatMessage.query.filter_by(session_id=session_id).order_by(ChatMessage.created_at.asc()).all()
    history = []
    for m in messages:
        if m.role == "user":
            history.append({"user": m.message, "bot": ""})
        else:
            history[-1]["bot"] = m.message

    prompt = generate_rag_prompt(query, context, history)
    answer = generate_answer(prompt)

    db.session.add(ChatMessage(session_id=session_id, role="user", message=query))
    db.session.add(ChatMessage(session_id=session_id, role="assistant", message=answer))
    db.session.commit()

    return redirect(url_for("main.view_session", session_id=session_id))

@main_bp.route("/upload/<session_id>", methods=["POST"])
@login_required
def upload(session_id):
    active_session = Session.query.get_or_404(session_id)
    if active_session.user_id != current_user.id:
        flash("Unauthorized access.", "danger")
        return redirect(url_for("main.dashboard"))

    file = request.files.get("file")
    if not file or not file.filename:
        flash("No file selected.", "warning")
        return redirect(url_for("main.view_session", session_id=session_id))

    file_path = os.path.join(UPLOAD_DIR, f"{session_id}_{file.filename}")
    file.save(file_path)

    docs = PyPDFLoader(file_path).load()
    text_splitter = RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=100)
    split_docs = text_splitter.split_documents(docs)

    vector_db = Chroma(persist_directory=get_session_vector_dir(session_id), embedding_function=embedding_function)
    vector_db.add_documents(split_docs)
    vector_db.persist()

    new_doc = Document(session_id=session_id, filename=file.filename, file_path=file_path)
    db.session.add(new_doc)
    db.session.commit()

    flash(f"Document '{file.filename}' uploaded and processed.", "success")
    return redirect(url_for("main.view_session", session_id=session_id))


@main_bp.route("/delete_session/<session_id>", methods=["POST"])
@login_required
def delete_session(session_id):
    session = Session.query.filter_by(id=session_id, user_id=current_user.id).first()
    if not session:
        flash("Session not found or not yours.", "danger")
        return redirect(url_for("main.dashboard"))

    ChatMessage.query.filter_by(session_id=session_id).delete()
    Document.query.filter_by(session_id=session_id).delete()
    db.session.delete(session)
    db.session.commit()

    vector_dir = get_session_vector_dir(session_id)
    if os.path.exists(vector_dir):
        import shutil
        shutil.rmtree(vector_dir)

    flash("Session deleted successfully.", "success")
    return redirect(url_for("main.dashboard"))


@main_bp.route("/terms_of_service", methods=["GET"])
def terms_of_service():
    year = datetime.datetime.now().year

    return render_template("terms_of_service.html",year=year)

@main_bp.route("/policy", methods=["GET"])
def policy():
    year = datetime.datetime.now().year
    return render_template("policy.html",year=year)