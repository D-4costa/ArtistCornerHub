
import os
import re
import secrets
import sqlite3
import uuid
from decimal import Decimal, InvalidOperation
from flask import (
    Flask, abort, jsonify, render_template, request,
    redirect, url_for, flash, session
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from functools import wraps

from database import init_db, get_db_connection


import utils.transport
import utils.session
COMMISSION_STATUSES = (
    "Pending",
    "Accepted",
    "In Progress",
    "Completed",
    "Declined"
)

COMMISSION_TEXT_LIMITS = {
    "client_name": 120,
    "client_email": 254,
    "title": 200,
    "description": 5000
}

COMMISSION_EMAIL_PATTERN = re.compile(
    r"(?=.{1,254}\Z)(?=.{1,64}@)"
    r"[A-Za-z0-9!$&'*+/=?^_`{|}~-]+"
    r"(?:\.[A-Za-z0-9!$&'*+/=?^_`{|}~-]+)*@"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
)


app = Flask(__name__)

# Artwork upload settings
UPLOAD_FOLDER = os.path.join(
    app.root_path, "static", "uploads", "artwork"
)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

app.secret_key = os.environ.get("FLASK_SECRET_KEY")
if not app.secret_key:
    app.secret_key = secrets.token_urlsafe(32)
    app.logger.warning(
        "FLASK_SECRET_KEY is unset; using a temporary key. "
        "Sessions will not persist across restarts or workers."
    )
elif len(app.secret_key) < 32 or not app.secret_key.strip():
    raise RuntimeError("FLASK_SECRET_KEY must contain at least 32 characters.")


# Check whether a user is logged in
def login_required(route):
    @wraps(route)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to access this page.", "error")
            return redirect(url_for("login"))

        return route(*args, **kwargs)

    return wrapper

def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


# Home page
@app.route("/")
def index():
    return render_template("index.html")


# User registration
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not username or not email or not password:
            flash("Please complete all fields.", "error")
            return redirect(url_for("register"))

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "error")
            return redirect(url_for("register"))

        password_hash = generate_password_hash(password)

        connection = get_db_connection()

        try:
            connection.execute(
                """
                INSERT INTO users (username, email, password_hash)
                VALUES (?, ?, ?)
                """,
                (username, email, password_hash)
            )
            connection.commit()

            flash("Your account has been created. You can now log in.", "success")
            return redirect(url_for("login"))

        except sqlite3.IntegrityError:
            flash("That email is already registered.", "error")
            return redirect(url_for("register"))

        finally:
            connection.close()

    return render_template("register.html")


# User login
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        connection = get_db_connection()

        try:
            user = connection.execute(
                "SELECT * FROM users WHERE email = ?",
                (email,)
            ).fetchone()
        finally:
            connection.close()

        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]

            return redirect(url_for("dashboard"))

        flash("Incorrect email or password.", "error")

    return render_template("login.html")


# User dashboard
@app.route("/dashboard")
@login_required
def dashboard():
    return render_template(
        "dashboard.html",
        username=session["username"],
        csrf_token=get_csrf_token()
    )


def get_csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.route("/artists/<int:profile_id>")
def public_artist_profile(profile_id):
    connection = get_db_connection()

    try:
        profile = connection.execute(
            """
            SELECT id, full_name, biography, skills, interests, profile_image
            FROM artist_profiles
            WHERE id = ?
            """,
            (profile_id,)
        ).fetchone()
    finally:
        connection.close()

    if profile is None:
        abort(404)

    return render_template("public_artist_profile.html", profile=profile)


def get_commission_request_data():
    if request.is_json:
        submitted = request.get_json(silent=True)
        if not isinstance(submitted, dict):
            return None
        return submitted

    return request.form


def validate_commission_request_data(submitted):
    values = {}

    for field, max_length in COMMISSION_TEXT_LIMITS.items():
        value = submitted.get(field, "")

        if not isinstance(value, str):
            return None, f"{field} must be a string."

        value = value.strip()
        if not value:
            return None, f"{field} is required."

        if len(value) > max_length:
            return None, f"{field} must be at most {max_length} characters."

        values[field] = value

    values["client_email"] = values["client_email"].lower()
    if not COMMISSION_EMAIL_PATTERN.fullmatch(values["client_email"]):
        return None, "client_email must be a valid email address."

    budget = submitted.get("budget")
    if budget is None or budget == "":
        values["budget"] = None
    else:
        if isinstance(budget, bool) or not isinstance(budget, (str, int, float)):
            return None, "budget must be a non-negative number."

        try:
            parsed_budget = Decimal(str(budget).strip())
        except InvalidOperation:
            return None, "budget must be a non-negative number."

        if not parsed_budget.is_finite() or parsed_budget < 0:
            return None, "budget must be a non-negative number."

        values["budget"] = float(parsed_budget)
        if values["budget"] == float("inf"):
            return None, "budget is too large."

    return values, None


@app.route(
    "/artists/<int:profile_id>/commission-requests",
    methods=["POST"]
)
def create_commission_request(profile_id):
    submitted = get_commission_request_data()
    if submitted is None:
        return jsonify({
            "error": "The request body must be a JSON object or form data."
        }), 400

    values, error = validate_commission_request_data(submitted)
    if error:
        return jsonify({"error": error}), 400

    connection = get_db_connection()

    try:
        profile = connection.execute(
            "SELECT user_id FROM artist_profiles WHERE id = ?",
            (profile_id,)
        ).fetchone()

        if profile is None:
            return jsonify({"error": "Artist profile not found."}), 404

        connection.execute(
            """
            INSERT INTO commission_requests (
                artist_id, client_name, client_email, title,
                description, budget
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                profile["user_id"],
                values["client_name"],
                values["client_email"],
                values["title"],
                values["description"],
                values["budget"]
            )
        )
        connection.commit()
    finally:
        connection.close()

    return jsonify({
        "message": "Commission request submitted successfully."
    }), 201


@app.route("/commission-requests")
@login_required
def commission_requests():
    connection = get_db_connection()

    try:
        requests_for_artist = connection.execute(
            """
            SELECT * FROM commission_requests
            WHERE artist_id = ?
            ORDER BY created_at DESC, id DESC
            """,
            (session["user_id"],)
        ).fetchall()
    finally:
        connection.close()

    return jsonify({
        "requests": [dict(commission_request) for commission_request in requests_for_artist]
    })


@app.route(
    "/commission-requests/<int:request_id>/status",
    methods=["POST", "PATCH"]
)
@login_required
def update_commission_request_status(request_id):
    csrf_token = session.get("_csrf_token")
    submitted_csrf_token = request.headers.get("X-CSRF-Token", "")
    if (
        not csrf_token
        or not submitted_csrf_token
        or not secrets.compare_digest(csrf_token, submitted_csrf_token)
    ):
        return jsonify({"error": "A valid CSRF token is required."}), 403

    submitted = get_commission_request_data()
    if submitted is None:
        return jsonify({
            "error": "The request body must be a JSON object or form data."
        }), 400

    status = submitted.get("status")
    if not isinstance(status, str) or status.strip() not in COMMISSION_STATUSES:
        return jsonify({
            "error": "status must be one of the permitted commission statuses."
        }), 400
    status = status.strip()

    connection = get_db_connection()

    try:
        cursor = connection.execute(
            """
            UPDATE commission_requests
            SET status = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND artist_id = ?
            """,
            (status, request_id, session["user_id"])
        )

        if cursor.rowcount == 0:
            connection.rollback()
            return jsonify({"error": "Commission request not found."}), 404

        connection.commit()

        commission_request = connection.execute(
            """
            SELECT * FROM commission_requests
            WHERE id = ? AND artist_id = ?
            """,
            (request_id, session["user_id"])
        ).fetchone()
    finally:
        connection.close()

    return jsonify({"request": dict(commission_request)})


# View the artist profile page
@app.route("/profile/view")
@login_required
def artist_profile_page():
    connection = get_db_connection()

    try:
        profile = connection.execute(
            "SELECT * FROM artist_profiles WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()
    finally:
        connection.close()

    if profile is None:
        flash("You haven't created an artist profile yet.", "error")
        return redirect(url_for("create_profile_page"))

    return render_template("artist_profile.html", profile=profile)


# Show the create profile form
@app.route("/profile/new")
@login_required
def create_profile_page():
    connection = get_db_connection()

    try:
        profile = connection.execute(
            "SELECT id FROM artist_profiles WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()
    finally:
        connection.close()

    if profile:
        flash("You already have an artist profile.", "error")
        return redirect(url_for("artist_profile_page"))

    return render_template("create_profile.html")


# Show the edit profile form
@app.route("/profile/edit-page")
@login_required
def edit_profile_page():
    connection = get_db_connection()

    try:
        profile = connection.execute(
            "SELECT * FROM artist_profiles WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()
    finally:
        connection.close()

    if profile is None:
        flash("Create your artist profile first.", "error")
        return redirect(url_for("create_profile_page"))

    return render_template("edit_profile.html", profile=profile)


# View the logged-in user's artist profile (JSON API)
@app.route("/profile")
@login_required
def artist_profile():
    connection = get_db_connection()

    try:
        profile = connection.execute(
            "SELECT * FROM artist_profiles WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()
    finally:
        connection.close()

    if profile is None:
        return jsonify({"error": "Artist profile not found."}), 404

    return jsonify({"profile": dict(profile)})


# Create the logged-in user's artist profile
@app.route("/profile/create", methods=["POST"])
@login_required
def create_artist_profile():
    fields = (
        "full_name",
        "biography",
        "skills",
        "interests",
        "profile_image"
    )

    is_json_request = request.is_json
    submitted = request.get_json() if is_json_request else request.form

    if is_json_request and not isinstance(submitted, dict):
        return jsonify({
            "error": "The request body must be a JSON object."
        }), 400

    values = {}

    for field in fields:
        value = submitted.get(field, "")

        if not isinstance(value, str):
            if is_json_request:
                return jsonify({
                    "error": f"{field} must be a string."
                }), 400

            flash("Please enter valid information.", "error")
            return redirect(url_for("create_profile_page"))

        values[field] = value.strip()

    connection = get_db_connection()

    try:
        connection.execute(
            """
            INSERT INTO artist_profiles (
                user_id, full_name, biography, skills,
                interests, profile_image
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                session["user_id"],
                values["full_name"],
                values["biography"],
                values["skills"],
                values["interests"],
                values["profile_image"]
            )
        )

        connection.commit()

        profile = connection.execute(
            "SELECT * FROM artist_profiles WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()

    except sqlite3.IntegrityError:
        connection.rollback()

        if is_json_request:
            return jsonify({
                "error": "An artist profile already exists."
            }), 409

        flash("You already have an artist profile.", "error")
        return redirect(url_for("artist_profile_page"))

    finally:
        connection.close()

    if is_json_request:
        return jsonify({"profile": dict(profile)}), 201

    flash("Your artist profile has been created successfully.", "success")
    return redirect(url_for("artist_profile_page"))


# Update the logged-in user's artist profile
@app.route("/profile/edit", methods=["POST", "PUT", "PATCH"])
@login_required
def edit_artist_profile():
    fields = (
        "full_name",
        "biography",
        "skills",
        "interests",
        "profile_image"
    )

    is_json_request = request.is_json
    submitted = request.get_json() if is_json_request else request.form

    if is_json_request and not isinstance(submitted, dict):
        return jsonify({
            "error": "The request body must be a JSON object."
        }), 400

    values = {}

    for field in fields:
        if field in submitted:
            value = submitted[field]

            if not isinstance(value, str):
                if is_json_request:
                    return jsonify({
                        "error": f"{field} must be a string."
                    }), 400

                flash("Please enter valid information.", "error")
                return redirect(url_for("edit_profile_page"))

            values[field] = value.strip()

    if not values:
        if is_json_request:
            return jsonify({
                "error": "Provide at least one profile field to update."
            }), 400

        flash("Please provide information to update.", "error")
        return redirect(url_for("edit_profile_page"))

    assignments = ", ".join(
        f"{field} = ?" for field in values
    )

    connection = get_db_connection()

    try:
        cursor = connection.execute(
            f"""
            UPDATE artist_profiles
            SET {assignments}, updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
            """,
            (*values.values(), session["user_id"])
        )

        if cursor.rowcount == 0:
            connection.rollback()

            if is_json_request:
                return jsonify({
                    "error": "Artist profile not found."
                }), 404

            flash("Your artist profile could not be found.", "error")
            return redirect(url_for("create_profile_page"))

        connection.commit()

        profile = connection.execute(
            "SELECT * FROM artist_profiles WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()

    finally:
        connection.close()

    if is_json_request:
        return jsonify({"profile": dict(profile)})

    flash("Your artist profile has been updated successfully.", "success")
    return redirect(url_for("artist_profile_page"))


# Show the artwork upload form
@app.route("/portfolio/upload")
@login_required
def upload_artwork_page():
    connection = get_db_connection()

    try:
        profile = connection.execute(
            "SELECT id FROM artist_profiles WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()
    finally:
        connection.close()

    if profile is None:
        flash("Create your artist profile before uploading artwork.", "error")
        return redirect(url_for("create_profile_page"))

    return render_template("upload_artwork.html")


# Process artwork uploads
@app.route("/portfolio/create", methods=["POST"])
@login_required
def create_artwork():
    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    category = request.form.get("category", "").strip()
    image = request.files.get("image")

    if not title:
        flash("Please enter an artwork title.", "error")
        return redirect(url_for("upload_artwork_page"))

    if not image or image.filename == "":
        flash("Please select an image to upload.", "error")
        return redirect(url_for("upload_artwork_page"))

    if not allowed_file(image.filename):
        flash("Please upload a PNG, JPG, JPEG, GIF, or WEBP image.", "error")
        return redirect(url_for("upload_artwork_page"))

    connection = get_db_connection()
    saved_image_path = None

    try:
        profile = connection.execute(
            "SELECT id FROM artist_profiles WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()

        if profile is None:
            flash("Create your artist profile before uploading artwork.", "error")
            return redirect(url_for("create_profile_page"))

        filename = secure_filename(image.filename)
        extension = filename.rsplit(".", 1)[1].lower()
        unique_filename = f"{uuid.uuid4().hex}.{extension}"

        os.makedirs(UPLOAD_FOLDER, exist_ok=True)

        saved_image_path = os.path.join(UPLOAD_FOLDER, unique_filename)
        image.save(saved_image_path)

        image_path = f"uploads/artwork/{unique_filename}"

        connection.execute(
            """
            INSERT INTO artworks (
                profile_id, title, description,
                category, image_path
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (profile["id"], title, description, category, image_path)
        )

        connection.commit()

    except Exception:
        connection.rollback()

        try:
            if saved_image_path and os.path.exists(saved_image_path):
                os.remove(saved_image_path)
        except OSError:
            app.logger.exception(
                "Could not remove uploaded image after database error."
            )

        raise

    finally:
        connection.close()

    flash("Your artwork has been uploaded successfully.", "success")
    return redirect(url_for("portfolio_page"))

# View the logged-in user's portfolio

@app.route("/portfolio")
@login_required
def portfolio_page():
    category = request.args.get("category", "").strip()

    connection = get_db_connection()
    try:
        artworks = connection.execute(
            """
            SELECT artworks.*
            FROM artworks
            JOIN artist_profiles
                ON artworks.profile_id = artist_profiles.id
            WHERE artist_profiles.user_id = ?
                AND (? = '' OR artworks.category = ?)
            ORDER BY artworks.created_at DESC
            """,
            (session["user_id"], category, category)
        ).fetchall()
    finally:
        connection.close()

    return render_template(
        "portfolio.html",
        artworks=artworks,
        selected_category=category
    )


# Edit an artwork
@app.route("/portfolio/edit/<int:artwork_id>", methods=["GET", "POST"])
@login_required
def edit_artwork_page(artwork_id):
    connection = get_db_connection()

    try:
        artwork = connection.execute(
            """
            SELECT artworks.*
            FROM artworks
            JOIN artist_profiles
                ON artworks.profile_id = artist_profiles.id
            WHERE artworks.id = ?
                AND artist_profiles.user_id = ?
            """,
            (artwork_id, session["user_id"])
        ).fetchone()

        if artwork is None:
            flash("Artwork not found.", "error")
            return redirect(url_for("portfolio_page"))

        if request.method == "POST":
            title = request.form.get("title", "").strip()
            description = request.form.get("description", "").strip()
            category = request.form.get("category", "").strip()

            if not title:
                flash("Artwork title is required.", "error")
                return redirect(
                    url_for("edit_artwork_page", artwork_id=artwork_id)
                )

            connection.execute(
                """
                UPDATE artworks
                SET title = ?,
                    description = ?,
                    category = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """,
                (title, description, category, artwork_id)
            )

            connection.commit()

            flash("Artwork updated successfully.", "success")
            return redirect(url_for("portfolio_page"))

    finally:
        connection.close()

    return render_template("edit_artwork.html", artwork=artwork)

# Delete artwork
@app.route("/portfolio/delete/<int:artwork_id>", methods=["POST"])
@login_required
def delete_artwork(artwork_id):
    connection = get_db_connection()

    try:
        artwork = connection.execute(
            """
            SELECT artworks.*
            FROM artworks
            JOIN artist_profiles
                ON artworks.profile_id = artist_profiles.id
            WHERE artworks.id = ?
                AND artist_profiles.user_id = ?
            """,
            (artwork_id, session["user_id"])
        ).fetchone()

        if artwork is None:
            flash("Artwork not found.", "error")
            return redirect(url_for("portfolio_page"))

        connection.execute(
            "DELETE FROM artworks WHERE id = ?",
            (artwork_id,)
        )
        connection.commit()

        image_file = os.path.join(
            app.root_path, "static", artwork["image_path"]
        )

        try:
            if os.path.exists(image_file):
                os.remove(image_file)
        except OSError:
            app.logger.exception(
                "Could not delete artwork image file: %s", image_file
            )
            flash(
                "Artwork was deleted, but its image file could not be removed.",
                "warning"
            )
            return redirect(url_for("portfolio_page"))

    finally:
        connection.close()

    flash("Artwork deleted successfully.", "success")
    return redirect(url_for("portfolio_page"))

# Redirect to the logged-in user's own Q&A page
@app.route("/qa")
@login_required
def qa_mine():
    connection = get_db_connection()

    try:
        profile = connection.execute(
            "SELECT id FROM artist_profiles WHERE user_id = ?",
            (session["user_id"],)
        ).fetchone()
    finally:
        connection.close()

    if profile is None:
        flash("Create your artist profile to use the Q&A section.", "error")
        return redirect(url_for("create_profile_page"))

    return redirect(url_for("qa_page", profile_id=profile["id"]))


# Q&A page for an artist profile
@app.route("/qa/<int:profile_id>")
@login_required
def qa_page(profile_id):
    connection = get_db_connection()

    try:
        profile = connection.execute(
            """
            SELECT artist_profiles.*, users.username
            FROM artist_profiles
            JOIN users ON artist_profiles.user_id = users.id
            WHERE artist_profiles.id = ?
            """,
            (profile_id,)
        ).fetchone()

        if profile is None:
            flash("Artist profile not found.", "error")
            return redirect(url_for("dashboard"))

        questions = connection.execute(
            """
            SELECT questions.*, users.username AS asker
            FROM questions
            JOIN users ON questions.user_id = users.id
            WHERE questions.profile_id = ?
            ORDER BY questions.created_at DESC
            """,
            (profile_id,)
        ).fetchall()
    finally:
        connection.close()

    is_owner = profile["user_id"] == session["user_id"]

    return render_template(
        "qa.html",
        profile=profile,
        questions=questions,
        is_owner=is_owner
    )


# Post a question to an artist profile
@app.route("/qa/ask/<int:profile_id>", methods=["POST"])
@login_required
def qa_ask(profile_id):
    question = request.form.get("question", "").strip()

    if not question:
        flash("Please write a question before submitting.", "error")
        return redirect(url_for("qa_page", profile_id=profile_id))

    connection = get_db_connection()

    try:
        profile = connection.execute(
            "SELECT id FROM artist_profiles WHERE id = ?",
            (profile_id,)
        ).fetchone()

        if profile is None:
            flash("Artist profile not found.", "error")
            return redirect(url_for("dashboard"))

        connection.execute(
            """
            INSERT INTO questions (profile_id, user_id, question)
            VALUES (?, ?, ?)
            """,
            (profile_id, session["user_id"], question)
        )
        connection.commit()
    finally:
        connection.close()

    flash("Your question has been posted.", "success")
    return redirect(url_for("qa_page", profile_id=profile_id))


# Artist answers a question on their own profile
@app.route("/qa/answer/<int:question_id>", methods=["POST"])
@login_required
def qa_answer(question_id):
    answer = request.form.get("answer", "").strip()

    if not answer:
        flash("Please write an answer before submitting.", "error")
        return redirect(request.referrer or url_for("dashboard"))

    connection = get_db_connection()

    try:
        question = connection.execute(
            """
            SELECT questions.*, artist_profiles.user_id AS artist_user_id
            FROM questions
            JOIN artist_profiles
                ON questions.profile_id = artist_profiles.id
            WHERE questions.id = ?
            """,
            (question_id,)
        ).fetchone()

        if question is None:
            flash("Question not found.", "error")
            return redirect(url_for("dashboard"))

        if question["artist_user_id"] != session["user_id"]:
            flash("Only the artist can answer questions on their profile.", "error")
            return redirect(
                url_for("qa_page", profile_id=question["profile_id"])
            )

        connection.execute(
            """
            UPDATE questions
            SET answer = ?, answered_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (answer, question_id)
        )
        connection.commit()
    finally:
        connection.close()

    flash("Your answer has been posted.", "success")
    return redirect(url_for("qa_page", profile_id=question["profile_id"]))


# User logout
@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("index"))


if __name__ == "__main__":
    with app.app_context():
        init_db()

    app.run(debug=True)
