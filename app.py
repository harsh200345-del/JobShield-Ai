"""
JobShield AI - Main Flask Web Application
Dual Detection Platform: Automated AI Analysis + Corporate HR Verification Portal
Team HackNova: Harsh Pandey, Shivam Yadav, Mahi Garg, Priyanshi Bansal
"""

import os
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session
from werkzeug.utils import secure_filename

from config import Config
from database import (
    init_db, save_scan, get_scan, get_recent_scans,
    get_analytics_summary, save_feedback, update_hr_review,
    get_hr_scans, get_hr_metrics, verify_hr_login, get_hr_user,
    get_dual_portal_scans
)
from document_extractor import extract_text_from_pdf, extract_text_from_txt, clean_extracted_text
from analysis_engine import JobShieldAnalyzer
from samples import SAMPLE_OFFERS

app = Flask(__name__)
app.config.from_object(Config)

# Ensure upload directory exists
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

# Initialize Database & Run Migrations
init_db()

# Initialize NLP & Rule Engine Analyzer
analyzer = JobShieldAnalyzer(
    gemini_api_key=app.config.get("GEMINI_API_KEY"),
    openai_api_key=app.config.get("OPENAI_API_KEY")
)


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in Config.ALLOWED_EXTENSIONS


@app.context_processor
def inject_hr_context():
    """Injects HR user and pending verification metrics into all template contexts."""
    try:
        metrics = get_hr_metrics()
        pending_count = metrics.get("pending", 0)
    except Exception:
        pending_count = 0
    return {
        "current_hr_user": session.get("hr_user"),
        "pending_hr_count": pending_count
    }


@app.route("/")
def index():
    """Main Scanner Page with Paste Text, PDF Upload, and One-Click Sample Presets."""
    analytics = get_analytics_summary()
    return render_template("index.html", samples=SAMPLE_OFFERS, stats=analytics)


@app.route("/analyze", methods=["POST"])
def analyze_offer():
    """
    Stage 1: Receives submitted job text or uploaded PDF,
    runs AI Rule+NLP analysis, stores raw text, and queues for Stage 2 HR Review.
    """
    input_type = request.form.get("input_type", "text")
    doc_name = "Pasted Job Description"
    extracted_text = ""
    metadata = {}

    candidate_name = request.form.get("candidate_name", "").strip() or "Candidate / Student"
    candidate_email = request.form.get("candidate_email", "").strip()
    request_hr = request.form.get("request_hr_verification", "yes")

    if input_type == "file":
        if "document_file" not in request.files:
            flash("No file was uploaded.", "danger")
            return redirect(url_for("index"))
        
        file = request.files["document_file"]
        if file.filename == "":
            flash("Please select a valid file to analyze.", "warning")
            return redirect(url_for("index"))

        if file and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            doc_name = filename
            saved_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            file.save(saved_path)

            ext = filename.rsplit(".", 1)[1].lower()
            try:
                if ext == "pdf":
                    extracted_text, metadata = extract_text_from_pdf(saved_path)
                else:
                    extracted_text, metadata = extract_text_from_txt(saved_path)
            except Exception as e:
                flash(f"Error reading document: {str(e)}", "danger")
                return redirect(url_for("index"))
            finally:
                # Clean up uploaded file immediately per privacy policy
                if os.path.exists(saved_path):
                    try:
                        os.remove(saved_path)
                    except Exception:
                        pass
        else:
            flash("Supported file formats are PDF and TXT only.", "warning")
            return redirect(url_for("index"))

    else:
        # Text input
        extracted_text = request.form.get("job_text", "").strip()
        custom_title = request.form.get("job_title_input", "").strip()
        if custom_title:
            doc_name = custom_title
        else:
            doc_name = "Pasted Job / Offer Notice"

    if not extracted_text or len(extracted_text) < 20:
        if input_type == "file" and metadata.get("pages", 0) > 0 and metadata.get("has_images", False):
            flash("This PDF appears to be a scanned image or photo without selectable text. Please copy & paste the offer letter text into the 'Paste Job Text' tab, or upload a text-based PDF.", "warning")
        else:
            flash("The document content is too brief to analyze. Please provide a more complete job post or offer letter.", "warning")
        return redirect(url_for("index"))

    # Stage 1: AI Heuristic & NLP Analysis
    analysis_result = analyzer.analyze(extracted_text, metadata)

    # Save to SQLite database with raw text and queued for HR review
    scan_id = save_scan(
        document_name=doc_name,
        input_type=input_type,
        analysis=analysis_result,
        raw_text=extracted_text,
        candidate_name=candidate_name,
        candidate_email=candidate_email,
        hr_status="PENDING" if request_hr == "yes" else "NOT_REQUESTED"
    )

    flash("Stage 1 AI Analysis Complete! Offer is now queued for Stage 2 HR Verification.", "success")
    return redirect(url_for("view_report", scan_id=scan_id))


@app.route("/report/<int:scan_id>")
def view_report(scan_id: int):
    """Renders the comprehensive Dual-Detection report (Stage 1 AI + Stage 2 HR Review)."""
    scan = get_scan(scan_id)
    if not scan:
        flash("The requested assessment report was not found.", "warning")
        return redirect(url_for("index"))

    return render_template("results.html", scan=scan, analysis=scan["analysis"])


# ============================================================================
# HR VERIFICATION PORTAL ROUTES (Stage 2 Human-in-the-Loop Detection)
# ============================================================================

@app.route("/hr")
def hr_portal_index():
    """HR Portal entry point - directs to dashboard if authenticated, else login."""
    if session.get("hr_user"):
        return redirect(url_for("hr_dashboard"))
    return redirect(url_for("hr_login"))


@app.route("/hr/login", methods=["GET", "POST"])
def hr_login():
    """HR Portal Login Page."""
    if session.get("hr_user"):
        return redirect(url_for("hr_dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        user = verify_hr_login(username, password)
        if user:
            session["hr_user"] = {
                "id": user["id"],
                "username": user["username"],
                "full_name": user["full_name"],
                "organization": user["organization"],
                "role_title": user["role_title"]
            }
            flash(f"Welcome back, {user['full_name']}! You are signed into the HR Verification Portal.", "success")
            return redirect(url_for("hr_dashboard"))
        else:
            flash("Invalid HR credentials. You can use Demo HR Sign-in below for instant access.", "danger")

    return render_template("hr_login.html")


@app.route("/hr/demo-login")
def hr_demo_login():
    """1-Click Instant Demo Login for Hackathon Evaluators & Judges."""
    user = get_hr_user("hr_admin")
    if not user:
        init_db()
        user = get_hr_user("hr_admin")

    session["hr_user"] = {
        "id": user["id"] if user else 1,
        "username": user["username"] if user else "hr_admin",
        "full_name": user["full_name"] if user else "Priya Mehta",
        "organization": user["organization"] if user else "Corporate Talent & Placement Verification Cell",
        "role_title": user["role_title"] if user else "Lead Talent Verification Officer"
    }
    flash("Signed in successfully via 1-Click HR Demo Account (Priya Mehta - Lead Verification Officer).", "info")
    return redirect(url_for("hr_dashboard"))


@app.route("/hr/logout")
def hr_logout():
    """Logs out of the HR portal."""
    session.pop("hr_user", None)
    flash("You have been signed out of the HR Verification Portal.", "info")
    return redirect(url_for("index"))


@app.route("/hr/dashboard")
def hr_dashboard():
    """HR Portal Main Dashboard displaying all submissions queued for dual detection."""
    status_filter = request.args.get("status", "ALL")
    scans = get_hr_scans(status_filter=status_filter, limit=100)
    metrics = get_hr_metrics()
    return render_template(
        "hr_dashboard.html",
        scans=scans,
        metrics=metrics,
        current_filter=status_filter
    )


@app.route("/hr/review/<int:scan_id>", methods=["GET", "POST"])
def hr_review_offer(scan_id: int):
    """
    Stage 2 HR Verification Workspace:
    Side-by-side inspection of Candidate's Offer Text + Stage 1 AI Findings + HR Determination Form.
    """
    scan = get_scan(scan_id)
    if not scan:
        flash("Offer letter submission not found.", "warning")
        return redirect(url_for("hr_dashboard"))

    if request.method == "POST":
        hr_status = request.form.get("hr_status", "PENDING").strip()
        hr_reviewer = request.form.get("hr_reviewer", "").strip() or "Corporate HR Reviewer"
        hr_organization = request.form.get("hr_organization", "").strip() or "Corporate Verification Office"
        hr_notes = request.form.get("hr_notes", "").strip()

        update_hr_review(
            scan_id=scan_id,
            hr_status=hr_status,
            hr_reviewer=hr_reviewer,
            hr_organization=hr_organization,
            hr_notes=hr_notes
        )

        status_labels = {
            "VERIFIED_GENUINE": "Verified Genuine (Official Offer)",
            "FLAGGED_SCAM": "Confirmed Fraud / Scam",
            "REQUIRES_INFO": "Marked Inconclusive / Further Info Required",
            "PENDING": "Marked Pending Review"
        }
        flash(f"Stage 2 HR Verification recorded: {status_labels.get(hr_status, hr_status)}! Both AI & HR results are now finalized together.", "success")
        return redirect(url_for("dual_result", scan_id=scan_id))

    hr_user = session.get("hr_user") or {
        "full_name": "Priya Mehta",
        "organization": "Corporate Talent & Placement Verification Cell",
        "role_title": "Lead Talent Verification Officer"
    }

    return render_template("hr_review.html", scan=scan, analysis=scan["analysis"], hr_user=hr_user)


@app.route("/dual-portal")
def dual_portal():
    """
    Unified Dual-Verification Portal:
    A centralized public & HR hub where results from both AI side and HR side are presented together at one place.
    """
    status_filter = request.args.get("status", "ALL")
    search_query = request.args.get("q", "").strip()
    scans = get_dual_portal_scans(status_filter=status_filter, search_query=search_query, limit=100)
    metrics = get_hr_metrics()
    return render_template(
        "dual_portal.html",
        scans=scans,
        metrics=metrics,
        current_filter=status_filter,
        search_query=search_query
    )


@app.route("/dual-result/<int:scan_id>")
@app.route("/certificate/<int:scan_id>")
def dual_result(scan_id: int):
    """
    Unified Dual-Verification Dossier:
    Presents the finalized AI detection results and finalized HR determination side-by-side at one place.
    """
    scan = get_scan(scan_id)
    if not scan:
        flash("Verification record not found.", "warning")
        return redirect(url_for("dual_portal"))

    return render_template("dual_result.html", scan=scan, analysis=scan["analysis"])


@app.route("/hr/quick-action/<int:scan_id>/<action>", methods=["POST"])
def hr_quick_action(scan_id: int, action: str):
    """1-Click Quick Verification or Flagging from HR Dashboard table."""
    hr_user = session.get("hr_user") or {
        "full_name": "Priya Mehta",
        "organization": "Corporate Talent & Placement Verification Cell"
    }

    if action == "verify":
        update_hr_review(
            scan_id=scan_id,
            hr_status="VERIFIED_GENUINE",
            hr_reviewer=hr_user["full_name"],
            hr_organization=hr_user["organization"],
            hr_notes="Fast-tracked approval: Stated employer credentials, hiring practices, and compensation parameters cross-verified against corporate database."
        )
        flash(f"Offer #{scan_id} marked as VERIFIED GENUINE by HR.", "success")
    elif action == "flag_scam":
        update_hr_review(
            scan_id=scan_id,
            hr_status="FLAGGED_SCAM",
            hr_reviewer=hr_user["full_name"],
            hr_organization=hr_user["organization"],
            hr_notes="Fast-tracked rejection: Unauthorized recruitment impersonator. Upfront financial demand or informal channels violate corporate recruitment policy."
        )
        flash(f"Offer #{scan_id} marked as CONFIRMED SCAM by HR.", "danger")
    elif action == "reset":
        update_hr_review(
            scan_id=scan_id,
            hr_status="PENDING",
            hr_reviewer="",
            hr_organization="",
            hr_notes=""
        )
        flash(f"Offer #{scan_id} reset to PENDING HR Review.", "info")

    return redirect(url_for("hr_dashboard"))


# ============================================================================
# STANDARD PUBLIC ROUTES
# ============================================================================

@app.route("/history")
def history():
    """Placement cell / applicant report archive and aggregate trends."""
    scans = get_recent_scans(limit=50)
    stats = get_analytics_summary()
    return render_template("history.html", scans=scans, stats=stats)


@app.route("/guide")
def guide():
    """Student Safety Guide & Red Flag Education."""
    return render_template("guide.html")


@app.route("/about")
def about():
    """About JobShield AI, Team HackNova, Mission and Architecture."""
    return render_template("about.html")


@app.route("/api/sample/<sample_key>")
def get_sample(sample_key: str):
    """Returns sample text via JSON for instant form pre-fill."""
    sample = SAMPLE_OFFERS.get(sample_key)
    if sample:
        return jsonify({"status": "success", "title": sample["title"], "text": sample["text"]})
    return jsonify({"status": "error", "message": "Sample not found"}), 404


@app.route("/api/feedback", methods=["POST"])
def submit_feedback():
    """Collects student feedback on risk assessment accuracy."""
    data = request.get_json() or {}
    scan_id = data.get("scan_id")
    rating = data.get("rating", 5)
    comments = data.get("comments", "")

    if scan_id:
        save_feedback(scan_id, rating, comments)
        return jsonify({"status": "success", "message": "Feedback submitted successfully."})
    return jsonify({"status": "error", "message": "Invalid scan ID."}), 400


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
