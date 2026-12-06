"""Flask entry point: accounts, protected research dashboard and protected output files.

Retained from Activity 10: Flask + Jinja2 templates, Flask-WTF forms, Flask-SQLAlchemy (SQLite),
Flask-Login sessions, password hashing, base layout, flash messages and the 404 handler.
New: configuration outside source code, POST + CSRF sign-out, animated authentication pages,
and the research dashboard that calls the analysis package.
"""
import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import (Flask, abort, flash, redirect, render_template, request,
                   send_from_directory, session, url_for)
from flask_login import (LoginManager, current_user, login_required, login_user,
                         logout_user)
from flask_wtf.csrf import CSRFError, CSRFProtect

from analysis import config as C
from analysis.pipeline import PipelineError, load_summary, run_pipeline
from forms import LoginForm, RegisterForm
from models import User, db

BASE_DIR = Path(__file__).resolve().parent


def load_env_file(path):
    """Tiny .env reader (KEY=VALUE lines) so no extra package is needed."""
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def get_secret_key(instance_path):
    """Secret key comes from the SECRET_KEY variable (or .env). If none is set, a random key is
    generated once and stored in instance/secret_key.txt, which is ignored by Git."""
    env_key = os.environ.get("SECRET_KEY")
    if env_key and env_key != "change-me":
        return env_key
    key_file = Path(instance_path) / "secret_key.txt"
    if key_file.is_file():
        return key_file.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    key_file.write_text(key, encoding="utf-8")
    return key


load_env_file(BASE_DIR / ".env")
app = Flask(__name__, instance_relative_config=True)
os.makedirs(app.instance_path, exist_ok=True)
app.config["SECRET_KEY"] = get_secret_key(app.instance_path)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(app.instance_path, "app.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=30)   # expired sessions require sign-in again
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

db.init_app(app)
csrf = CSRFProtect(app)
with app.app_context():
    db.create_all()   # creates an empty account database on first start (works with `flask run` too)

login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Please sign in to open the research dashboard."
login_manager.login_message_category = "warning"
login_manager.session_protection = "strong"

OUTPUT_FOLDERS = {
    "static": C.OUT_STATIC,
    "animations": C.OUT_ANIM,
    "tables": C.OUT_TABLES,
    "cleaned": C.DATA_CLEAN_DIR,
}


@login_manager.user_loader
def load_user(user_id):
    try:
        return db.session.get(User, int(user_id))
    except (TypeError, ValueError):
        return None


@app.context_processor
def inject_project():
    return {"C": C}


# ---- Error handling (no exception pages are shown to the user) ----------------------------
@app.errorhandler(404)
def page_not_found(_error):
    return render_template("404.html"), 404


@app.errorhandler(500)
def server_error(_error):
    return render_template("500.html"), 500


@app.errorhandler(CSRFError)
def csrf_failed(_error):
    flash("Your form expired or was not valid. Please try again.", "warning")
    return redirect(url_for("dashboard" if current_user.is_authenticated else "login"))


# ---- Public pages -------------------------------------------------------------------------
@app.route("/")
def home():
    return render_template("home.html", has_results=load_summary() is not None)


@app.route("/about")
def about():
    return render_template("about.html", summary=load_summary())


# ---- Authentication -----------------------------------------------------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    form = RegisterForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = User(email=email, display_name=email.split("@")[0])
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        flash("Account created. Please sign in.", "success")
        return redirect(url_for("login"))
    return render_template("register.html", form=form)


def _safe_next(target):
    """Only follow a relative 'next' address that stays on this site."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return None


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip().lower()).first()
        if user and user.check_password(form.password.data):
            login_user(user)
            session.permanent = True
            return redirect(_safe_next(request.args.get("next")) or url_for("dashboard"))
        flash("Incorrect email or password. Please try again.", "danger")
    return render_template("login.html", form=form)


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("signed_out"))


@app.route("/signed-out")
def signed_out():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    return render_template("signed_out.html")


# ---- Protected research views ------------------------------------------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", summary=load_summary())


@app.route("/dataset")
@login_required
def dataset():
    return render_template("dataset.html", summary=load_summary())


@app.route("/run-analysis", methods=["POST"])
@login_required
def run_analysis():
    try:
        summary = run_pipeline()
        flash(f"Analysis finished in {summary['timings']['total_s']:.1f} s. Results and figures were regenerated.", "success")
    except PipelineError as exc:
        flash(f"The analysis could not run: {exc}", "danger")
    except Exception:  # unexpected: log details for the developer, keep the page friendly
        app.logger.exception("Unexpected error while running the pipeline")
        flash("An unexpected error occurred while running the analysis. See the terminal for details.", "danger")
    return redirect(url_for("dashboard"))


@app.route("/outputs/<kind>/<path:filename>")
@login_required
def serve_output(kind, filename):
    """Research outputs are served only to signed-in users (not from the public static folder)."""
    folder = OUTPUT_FOLDERS.get(kind)
    if folder is None:
        abort(404)
    return send_from_directory(folder, filename, as_attachment=request.args.get("download") == "1")


if __name__ == "__main__":
    app.run(debug=True)
