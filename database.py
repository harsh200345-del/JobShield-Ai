"""
JobShield AI - SQLite Database Layer
Stores assessment history, risk reports, campus analytics, student feedback,
and the Dual-Stage HR Verification Portal data.
"""

import sqlite3
import json
import os
from datetime import datetime
from typing import Dict, Any, List, Optional
from config import Config

DB_PATH = Config.DATABASE_PATH


def get_db_connection():
    """Returns a SQLite connection with dict-like row factories."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Initializes SQLite tables and migrates schema if needed."""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 1. Base Scans Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS scans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            document_name TEXT NOT NULL,
            input_type TEXT NOT NULL,
            company TEXT,
            role TEXT,
            stipend TEXT,
            risk_score INTEGER NOT NULL,
            risk_level TEXT NOT NULL,
            critical_count INTEGER DEFAULT 0,
            warning_count INTEGER DEFAULT 0,
            analysis_json TEXT NOT NULL,
            summary TEXT,
            feedback_rating INTEGER DEFAULT 0,
            feedback_comments TEXT,
            raw_text TEXT,
            candidate_name TEXT DEFAULT 'Anonymous Candidate',
            candidate_email TEXT,
            hr_status TEXT DEFAULT 'PENDING',
            hr_reviewer TEXT,
            hr_organization TEXT,
            hr_notes TEXT,
            hr_verified_at TEXT
        )
    """)

    # Column migration check for existing databases
    cursor.execute("PRAGMA table_info(scans)")
    existing_columns = [row[1] for row in cursor.fetchall()]
    new_cols = [
        ("raw_text", "TEXT"),
        ("candidate_name", "TEXT DEFAULT 'Anonymous Candidate'"),
        ("candidate_email", "TEXT"),
        ("hr_status", "TEXT DEFAULT 'PENDING'"),
        ("hr_reviewer", "TEXT"),
        ("hr_organization", "TEXT"),
        ("hr_notes", "TEXT"),
        ("hr_verified_at", "TEXT")
    ]
    for col_name, col_type in new_cols:
        if col_name not in existing_columns:
            try:
                cursor.execute(f"ALTER TABLE scans ADD COLUMN {col_name} {col_type}")
            except Exception:
                pass

    # 2. Campus Alerts Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS campus_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            entity_name TEXT NOT NULL,
            pattern_type TEXT NOT NULL,
            details TEXT NOT NULL,
            reported_by TEXT DEFAULT 'Student / Placement Cell'
        )
    """)

    # 3. HR Verification Team Users Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS hr_users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            full_name TEXT NOT NULL,
            organization TEXT NOT NULL,
            role_title TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    # Seed default HR Verification Officer if none exists
    cursor.execute("SELECT COUNT(*) FROM hr_users")
    if cursor.fetchone()[0] == 0:
        cursor.execute("""
            INSERT INTO hr_users (username, password, full_name, organization, role_title, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            "hr_admin",
            "admin123",
            "Priya Mehta",
            "Corporate Placement & Talent Verification Cell",
            "Lead Talent Verification Officer",
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ))

    conn.commit()
    conn.close()


def save_scan(
    document_name: str,
    input_type: str,
    analysis: Dict[str, Any],
    raw_text: str = "",
    candidate_name: str = "",
    candidate_email: str = "",
    hr_status: str = "PENDING"
) -> int:
    """Inserts a new scan report into the database and queues it for HR review."""
    conn = get_db_connection()
    cursor = conn.cursor()

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ext = analysis.get("extracted_data", {})
    counts = analysis.get("flags_count", {})

    c_name = candidate_name.strip() if candidate_name else "Candidate / Student"
    c_email = candidate_email.strip() if candidate_email else ""

    cursor.execute("""
        INSERT INTO scans (
            timestamp, document_name, input_type, company, role, stipend,
            risk_score, risk_level, critical_count, warning_count,
            analysis_json, summary, raw_text, candidate_name, candidate_email, hr_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        now_str,
        document_name,
        input_type,
        ext.get("company", "Unspecified"),
        ext.get("role", "Unspecified"),
        ext.get("stipend", "Unspecified"),
        analysis.get("risk_score", 0),
        analysis.get("risk_level", "LOW"),
        counts.get("critical", 0),
        counts.get("warning", 0),
        json.dumps(analysis),
        analysis.get("summary", ""),
        raw_text,
        c_name,
        c_email,
        hr_status or "PENDING"
    ))

    scan_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return scan_id


def get_scan(scan_id: int) -> Optional[Dict[str, Any]]:
    """Retrieves a single scan record with its parsed analysis and HR status."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM scans WHERE id = ?", (scan_id,))
    row = cursor.fetchone()
    conn.close()

    if not row:
        return None

    data = dict(row)
    data["analysis"] = json.loads(data["analysis_json"])
    # Ensure default fields exist if NULL
    data["hr_status"] = data.get("hr_status") or "PENDING"
    data["candidate_name"] = data.get("candidate_name") or "Candidate / Student"
    data["candidate_email"] = data.get("candidate_email") or ""
    data["raw_text"] = data.get("raw_text") or ""
    return data


def update_hr_review(
    scan_id: int,
    hr_status: str,
    hr_reviewer: str,
    hr_organization: str,
    hr_notes: str
) -> bool:
    """Updates the Stage 2 HR Verification verdict for a scanned offer letter."""
    conn = get_db_connection()
    cursor = conn.cursor()

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cursor.execute("""
        UPDATE scans
        SET hr_status = ?,
            hr_reviewer = ?,
            hr_organization = ?,
            hr_notes = ?,
            hr_verified_at = ?
        WHERE id = ?
    """, (
        hr_status,
        hr_reviewer,
        hr_organization,
        hr_notes,
        now_str,
        scan_id
    ))

    success = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return success


def get_hr_scans(status_filter: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    """Retrieves scans for the HR Verification Portal, with optional status filter."""
    conn = get_db_connection()
    cursor = conn.cursor()

    query = """
        SELECT id, timestamp, document_name, input_type, company, role, stipend,
               risk_score, risk_level, critical_count, warning_count, summary,
               candidate_name, candidate_email, hr_status, hr_reviewer,
               hr_organization, hr_notes, hr_verified_at, raw_text
        FROM scans
    """
    params = []

    if status_filter and status_filter.upper() != "ALL":
        query += " WHERE hr_status = ?"
        params.append(status_filter.upper())

    query += " ORDER BY id DESC LIMIT ?"
    params.append(limit)

    cursor.execute(query, tuple(params))
    rows = cursor.fetchall()
    conn.close()

    scans = []
    for r in rows:
        item = dict(r)
        item["hr_status"] = item.get("hr_status") or "PENDING"
        scans.append(item)
    return scans


def get_dual_portal_scans(
    status_filter: Optional[str] = None,
    search_query: Optional[str] = None,
    limit: int = 100
) -> List[Dict[str, Any]]:
    """Retrieves scans for the Unified Dual-Verification Portal with filtering and search."""
    conn = get_db_connection()
    cursor = conn.cursor()

    query = """
        SELECT id, timestamp, document_name, input_type, company, role, stipend,
               risk_score, risk_level, critical_count, warning_count, summary,
               candidate_name, candidate_email, hr_status, hr_reviewer,
               hr_organization, hr_notes, hr_verified_at, raw_text, analysis_json
        FROM scans
        WHERE 1=1
    """
    params = []

    if status_filter and status_filter.upper() != "ALL":
        query += " AND hr_status = ?"
        params.append(status_filter.upper())

    if search_query and search_query.strip():
        q = f"%{search_query.strip()}%"
        query += " AND (company LIKE ? OR role LIKE ? OR candidate_name LIKE ? OR document_name LIKE ? OR id LIKE ?)"
        params.extend([q, q, q, q, q])

    query += " ORDER BY id DESC LIMIT ?"
    params.append(limit)

    cursor.execute(query, tuple(params))
    rows = cursor.fetchall()
    conn.close()

    scans = []
    for r in rows:
        item = dict(r)
        item["hr_status"] = item.get("hr_status") or "PENDING"
        item["candidate_name"] = item.get("candidate_name") or "Candidate / Student"
        try:
            item["analysis"] = json.loads(item.get("analysis_json", "{}"))
        except Exception:
            item["analysis"] = {}
        scans.append(item)
    return scans


def get_hr_metrics() -> Dict[str, Any]:
    """Computes Stage 2 HR Verification pipeline metrics for the HR Portal."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM scans")
    total = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM scans WHERE hr_status = 'PENDING' OR hr_status IS NULL")
    pending = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM scans WHERE hr_status = 'VERIFIED_GENUINE'")
    verified_genuine = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM scans WHERE hr_status = 'FLAGGED_SCAM'")
    flagged_scam = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM scans WHERE hr_status = 'REQUIRES_INFO'")
    requires_info = cursor.fetchone()[0]

    conn.close()

    return {
        "total": total,
        "pending": pending,
        "verified_genuine": verified_genuine,
        "flagged_scam": flagged_scam,
        "requires_info": requires_info
    }


def get_recent_scans(limit: int = 25) -> List[Dict[str, Any]]:
    """Retrieves latest scanned offers for history and placement cell oversight."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id, timestamp, document_name, input_type, company, role, stipend,
               risk_score, risk_level, critical_count, warning_count, summary,
               candidate_name, hr_status, hr_reviewer, hr_verified_at
        FROM scans
        ORDER BY id DESC
        LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()

    results = []
    for r in rows:
        d = dict(r)
        d["hr_status"] = d.get("hr_status") or "PENDING"
        results.append(d)
    return results


def get_analytics_summary() -> Dict[str, Any]:
    """Computes aggregate recruitment safety metrics for the dashboard."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM scans")
    total_scans = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM scans WHERE risk_level = 'HIGH'")
    high_count = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM scans WHERE risk_level = 'MEDIUM'")
    medium_count = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM scans WHERE risk_level = 'LOW'")
    low_count = cursor.fetchone()[0]

    cursor.execute("SELECT AVG(risk_score) FROM scans")
    avg_score_raw = cursor.fetchone()[0]
    avg_score = round(avg_score_raw, 1) if avg_score_raw else 0

    cursor.execute("SELECT COUNT(*) FROM scans WHERE hr_status = 'PENDING' OR hr_status IS NULL")
    pending_hr = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM scans WHERE hr_status = 'VERIFIED_GENUINE'")
    verified_hr = cursor.fetchone()[0]

    conn.close()

    return {
        "total_scans": total_scans,
        "high_risk": high_count,
        "medium_risk": medium_count,
        "low_risk": low_count,
        "avg_risk_score": avg_score,
        "high_risk_pct": round((high_count / total_scans * 100), 1) if total_scans > 0 else 0,
        "pending_hr": pending_hr,
        "verified_hr": verified_hr
    }


def verify_hr_login(username: str, password: str) -> Optional[Dict[str, Any]]:
    """Validates HR login credentials."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM hr_users WHERE username = ? AND password = ?", (username, password))
    row = cursor.fetchone()
    conn.close()

    if row:
        return dict(row)
    return None


def get_hr_user(username: str) -> Optional[Dict[str, Any]]:
    """Retrieves HR user profile by username."""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT * FROM hr_users WHERE username = ?", (username,))
    row = cursor.fetchone()
    conn.close()

    if row:
        return dict(row)
    return None


def save_feedback(scan_id: int, rating: int, comments: str):
    """Saves user/student feedback on a particular analysis."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE scans
        SET feedback_rating = ?, feedback_comments = ?
        WHERE id = ?
    """, (rating, comments, scan_id))
    conn.commit()
    conn.close()
