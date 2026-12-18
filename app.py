
import os
import requests
import time
import uuid

from dotenv import load_dotenv
from werkzeug.utils import secure_filename
from itsdangerous import URLSafeTimedSerializer, SignatureExpired, BadSignature
from flask import (
    Flask, render_template, request, redirect,
    url_for, session, send_from_directory
)
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

load_dotenv()

AI_API_URL = os.getenv("AI_API_URL", "").rstrip("/")
AI_API_KEY = os.getenv("AI_API_KEY", "")

print("AI API URL configured:", bool(AI_API_URL))
print("AI API key configured:", bool(AI_API_KEY))

app = Flask(__name__)

app.config["UPLOAD_FOLDER"] = os.path.join(app.root_path, "uploads")
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

app.config["SECRET_KEY"] = os.environ.get(
    "SECRET_KEY", "dev-secret-key-change-later"
)

app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///users.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)

serializer = URLSafeTimedSerializer(app.config["SECRET_KEY"])


# Retry temporary HTTPS connection errors
def reliable_get(url, headers, timeout=90, attempts=5):

    last_error = None

    for attempt in range(1, attempts + 1):

        try:
            response = requests.get(
                url,
                headers=headers,
                timeout=timeout
            )

            return response

        except requests.exceptions.RequestException as error:

            last_error = error

            print(
                f"Connection attempt {attempt}/{attempts} failed: {error}"
            )

            if attempt < attempts:
                time.sleep(3 * attempt)

    raise last_error


# User database model
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)


with app.app_context():
    db.create_all()

# Home / Login
@app.route("/", methods=["GET", "POST"])
def home():

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = User.query.filter_by(email=email).first()

        if user and check_password_hash(user.password_hash, password):
            session["user_id"] = user.id
            return redirect(url_for("dashboard"))

        return "Invalid email or password."

    return render_template("login.html")


# Registration
@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not name or not email or not password or not confirm_password:
            return "Please fill in all fields."

        if password != confirm_password:
            return "Passwords do not match."

        if len(password) < 8:
            return "Password must contain at least 8 characters."

        existing_user = User.query.filter_by(email=email).first()

        if existing_user:
            return "This email is already registered."

        new_user = User(
            name=name,
            email=email,
            password_hash=generate_password_hash(password)
        )

        db.session.add(new_user)
        db.session.commit()

        return "Account created successfully!"

    return render_template("register.html")


# Dashboard
@app.route("/dashboard")
def dashboard():

    if "user_id" not in session:
        return redirect(url_for("home"))

    user = db.session.get(User, session["user_id"])

    if not user:
        session.clear()
        return redirect(url_for("home"))

    return render_template("dashboard.html", user=user)


# My Profile
@app.route("/profile")
def profile():

    if "user_id" not in session:
        return redirect(url_for("home"))

    user = db.session.get(User, session["user_id"])

    if not user:
        session.clear()
        return redirect(url_for("home"))

    return render_template("profile.html", user=user)


# Fashion Collection
@app.route("/fashion-collection")
def fashion_collection():

    if "user_id" not in session:
        return redirect(url_for("home"))

    return render_template("fashion_collection.html")


# Logout
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


# Forgot Password
@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        user = User.query.filter_by(email=email).first()

        if user:

            token = serializer.dumps(
                user.email,
                salt="password-reset"
            )

            reset_url = url_for(
                "reset_password",
                token=token,
                _external=True
            )

            return f"Password reset link for local testing: {reset_url}"

        return "If this email is registered, a reset link would be sent."

    return render_template("forgot_password.html")


# Reset Password
@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):

    try:
        email = serializer.loads(
            token,
            salt="password-reset",
            max_age=1800
        )

    except SignatureExpired:
        return "This password reset link has expired."

    except BadSignature:
        return "Invalid password reset link."

    user = User.query.filter_by(email=email).first()

    if not user:
        return "User account not found."

    if request.method == "POST":

        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if len(password) < 8:
            return "Password must contain at least 8 characters."

        if password != confirm_password:
            return "Passwords do not match."

        user.password_hash = generate_password_hash(password)
        db.session.commit()

        return redirect(url_for("home"))

    return render_template("reset_password.html", token=token)


# Virtual Try-On Page
@app.route("/tryon")
def tryon():

    if "user_id" not in session:
        return redirect(url_for("home"))

    return render_template("tryon.html")


# Generate Virtual Try-On
@app.route("/generate-tryon", methods=["POST"])
def generate_tryon():

    if "user_id" not in session:
        return redirect(url_for("home"))

    if not AI_API_URL or not AI_API_KEY:
        return "AI backend configuration is missing. Check your .env file."

    if "person_image" not in request.files or "cloth_image" not in request.files:
        return "Please upload both images."

    person_image = request.files["person_image"]
    cloth_image = request.files["cloth_image"]

    if person_image.filename == "" or cloth_image.filename == "":
        return "Please select both images."

    person_original = secure_filename(person_image.filename)
    cloth_original = secure_filename(cloth_image.filename)

    if not person_original or not cloth_original:
        return "Invalid image filename."

    unique_id = uuid.uuid4().hex

    person_filename = unique_id + "_" + person_original
    cloth_filename = unique_id + "_" + cloth_original

    person_path = os.path.join(
        app.config["UPLOAD_FOLDER"], person_filename
    )

    cloth_path = os.path.join(
        app.config["UPLOAD_FOLDER"], cloth_filename
    )

    person_image.save(person_path)
    cloth_image.save(cloth_path)

    headers = {
        "x-api-key": AI_API_KEY,
        "ngrok-skip-browser-warning": "true"
    }

    try:

        # Step 1: Send images to Kaggle
        with open(person_path, "rb") as person_file, open(cloth_path, "rb") as cloth_file:

            files = {
                "person_image": (person_filename, person_file),
                "cloth_image": (cloth_filename, cloth_file)
            }

            data = {
                "category": request.form.get("category", "tops"),
                "garment_photo_type": request.form.get(
                    "garment_photo_type", "flat-lay"
                )
            }

            print("Sending images to AI backend...")

            response = requests.post(
                AI_API_URL + "/start",
                headers=headers,
                files=files,
                data=data,
                timeout=(30, 180)
            )

        response.raise_for_status()

        job_id = response.json()["job_id"]

        print("AI job started:", job_id)

        # Step 2: Check job status with automatic retries
        completed = False

        for attempt in range(120):

            time.sleep(10)

            print(
                f"Checking AI job status: {attempt + 1}/120"
            )

            status_response = reliable_get(
                AI_API_URL + f"/status/{job_id}",
                headers=headers,
                timeout=90,
                attempts=5
            )

            status_response.raise_for_status()

            job_status = status_response.json()

            current_status = job_status.get("status")

            print("AI job status:", current_status)

            if current_status == "completed":
                completed = True
                break

            if current_status == "failed":
                return "AI generation failed: " + str(
                    job_status.get("error", "Unknown error")
                )

        if not completed:
            return "AI generation is taking too long. Please try again."

        # Step 3: Download generated image
        print("AI generation completed. Downloading result...")

        result_response = reliable_get(
            AI_API_URL + f"/result/{job_id}",
            headers=headers,
            timeout=180,
            attempts=5
        )

        result_response.raise_for_status()

        result_filename = unique_id + "_tryon_result.png"

        result_path = os.path.join(
            app.config["UPLOAD_FOLDER"],
            result_filename
        )

        with open(result_path, "wb") as result_file:
            result_file.write(result_response.content)

        print("Try-on result saved successfully!")

        # Step 4: Display result
        return render_template(
            "tryon.html",
            uploaded=True,
            person_filename=person_filename,
            cloth_filename=cloth_filename,
            person_image_url=url_for(
                "uploaded_file", filename=person_filename
            ),
            cloth_image_url=url_for(
                "uploaded_file", filename=cloth_filename
            ),
            result_filename=result_filename,
            result_image_url=url_for(
                "uploaded_file", filename=result_filename
            )
        )

    except requests.exceptions.RequestException as error:

        print("AI backend connection error:", repr(error))

        return (
            "AI backend connection error after retrying. "
            "Please try again. Details: " + str(error)
        )

    except (KeyError, ValueError) as error:

        print("Invalid AI backend response:", repr(error))

        return "AI backend returned an unexpected response."


# Uploaded Images
@app.route("/uploads/<filename>")
def uploaded_file(filename):

    if "user_id" not in session:
        return redirect(url_for("home"))

    return send_from_directory(
        app.config["UPLOAD_FOLDER"],
        filename
    )


# Start Flask
if __name__ == "__main__":

    with app.app_context():
        db.create_all()

    app.run(debug=True)
