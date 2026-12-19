"""AuditFlow AI - Python (Flask) backend. HTML and CSS frontend, no JavaScript.  Run: python app.py"""
import hashlib, json, os, secrets, sqlite3, sys
from datetime import datetime
from pathlib import Path
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "engine"))
import assistant, checks, extract, report, sampling

DATA = ROOT / "data"; DATA.mkdir(exist_ok=True)
USERS_FILE = DATA / "users.json"
DEFAULT_USERS = {
    "happy": generate_password_hash("14"),
    "mufi": generate_password_hash("060607"),
}

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY, name TEXT, client TEXT, threshold REAL, analysis TEXT);
CREATE TABLE IF NOT EXISTS documents(project_id INT, kind TEXT, name TEXT, sha256 TEXT, UNIQUE(project_id,kind,name));
CREATE TABLE IF NOT EXISTS reviews(project_id INT, fkey TEXT, status TEXT, note TEXT, PRIMARY KEY(project_id,fkey));
CREATE TABLE IF NOT EXISTS log(id INTEGER PRIMARY KEY, project_id INT, actor TEXT, action TEXT, detail TEXT, ts TEXT, hash TEXT);
"""

def seed_users(conn: sqlite3.Connection) -> None:
    if USERS_FILE.exists():
        legacy = json.loads(USERS_FILE.read_text())
        for u, pw_or_hash in legacy.items():
            pw_hash = pw_or_hash if pw_or_hash.startswith(("scrypt:", "pbkdf2:")) else generate_password_hash(pw_or_hash)
            conn.execute("INSERT OR IGNORE INTO users(username, password_hash) VALUES(?, ?)", (u.strip(), pw_hash))
    for u, pw_hash in DEFAULT_USERS.items():
        conn.execute("INSERT OR IGNORE INTO users(username, password_hash) VALUES(?, ?)", (u.strip(), pw_hash))
    conn.commit()

def db():
    if "db" not in g:
        g.db = sqlite3.connect(DATA / "auditflow.db")
        g.db.row_factory = sqlite3.Row
        g.db.executescript(SCHEMA)
        seed_users(g.db)
    return g.db

@app.teardown_appcontext
def close(_):
    if "db" in g:
        g.db.commit()
        g.db.close()

def digest(prev, pid, actor, action, detail, ts):
    return hashlib.sha256(json.dumps([prev, pid, actor, action, detail, ts]).encode()).hexdigest()

def chain(pid):
    """Return (intact, last hash, rows) of the tamper-evident trail."""
    prev, ok = "GENESIS", True
    rows = db().execute("SELECT * FROM log WHERE project_id=? ORDER BY id", (pid,)).fetchall()
    for r in rows:
        ok = ok and r["hash"] == digest(prev, pid, r["actor"], r["action"], r["detail"], r["ts"])
        prev = r["hash"]
    return ok, prev, rows[::-1]

def log(pid, action, detail=""):
    ts, who = datetime.now().isoformat(timespec="seconds"), session["user"]
    db().execute(
        "INSERT INTO log(project_id,actor,action,detail,ts,hash) VALUES(?,?,?,?,?,?)",
        (pid, who, action, detail, ts, digest(chain(pid)[1], pid, who, action, detail, ts)),
    )

@app.before_request
def guard():
    session.setdefault("csrf", secrets.token_hex(16))
    if request.method == "POST" and request.form.get("csrf") != session["csrf"]:
        abort(400)
    if "user" not in session and request.endpoint not in ("login", "register", "static"):
        return redirect(url_for("login"))

@app.template_filter("money")
def money(v):
    return f"{v or 0:,.0f}"

def project(pid):
    return db().execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone() or abort(404)

def findings(pid, analysis):
    seen = {r["fkey"]: r for r in db().execute("SELECT * FROM reviews WHERE project_id=?", (pid,))}
    out = []
    for f in analysis.get("findings", []):
        r = seen.get(f["id"])
        out.append({**f, "status": r["status"] if r else "OPEN", "note_by_auditor": r["note"] if r else ""})
    return sorted(out, key=lambda f: -f["risk"])

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = request.form["username"].strip()
        pw = request.form["password"]
        row = db().execute(
            "SELECT username, password_hash FROM users WHERE username = ? COLLATE NOCASE",
            (u,),
        ).fetchone()
        if row and check_password_hash(row["password_hash"], pw):
            session["user"] = row["username"]
            return redirect(url_for("home"))
        flash("Wrong username or password.")
    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        u = request.form["username"].strip()
        pw = request.form["password"]
        if len(u) < 3 or len(pw) < 6:
            flash("Enter a username (3+ chars) and password (6+ chars).")
            return redirect(url_for("register"))
        try:
            db().execute(
                "INSERT INTO users(username, password_hash) VALUES(?, ?)",
                (u, generate_password_hash(pw)),
            )
            db().commit()
        except sqlite3.IntegrityError:
            flash("That username already exists.")
            return redirect(url_for("register"))
        flash(f"Account '{u}' created. Sign in below.")
        return redirect(url_for("login"))
    return render_template("register.html")

@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/", methods=["GET", "POST"])
def home():
    if request.method == "POST":
        try:
            limit = float(request.form["threshold"] or 50000)
        except ValueError:
            limit = 50000
        pid = db().execute(
            "INSERT INTO projects(name,client,threshold) VALUES(?,?,?)",
            (request.form["name"], request.form["client"], limit),
        ).lastrowid
        log(pid, "Project created", request.form["name"])
        return redirect(url_for("view", pid=pid))
    return render_template("home.html", projects=db().execute("SELECT * FROM projects ORDER BY id DESC").fetchall())

def add_file(pid, kind, name, data):
    folder = DATA / str(pid) / kind; folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    db().execute("INSERT OR REPLACE INTO documents VALUES(?,?,?,?)", (pid, kind, name, hashlib.sha256(data).hexdigest()))

@app.post("/p/<int:pid>/upload")
def upload(pid):
    project(pid)
    for kind in ("ledger", "bank", "invoice"):
        for f in request.files.getlist(kind):
            name = secure_filename(f.filename or "")
            if name:
                add_file(pid, kind, name, f.read())
                log(pid, "Uploaded", f"{kind}: {name}")
    return redirect(url_for("view", pid=pid))

@app.post("/p/<int:pid>/demo")
def demo(pid):
    project(pid)
    src = ROOT / "sample_data"
    for p in (src / "invoices").glob("*.pdf"):
        add_file(pid, "invoice", p.name, p.read_bytes())
    for kind in ("ledger", "bank"):
        add_file(pid, kind, f"{kind}.csv", (src / f"{kind}.csv").read_bytes())
    log(pid, "Loaded demo data")
    return redirect(url_for("view", pid=pid))

@app.post("/p/<int:pid>/analyze")
def analyze(pid):
    p = project(pid)
    docs = db().execute("SELECT kind,name FROM documents WHERE project_id=? ORDER BY rowid", (pid,)).fetchall()
    read = lambda d: (DATA / str(pid) / d["kind"] / d["name"]).read_bytes()
    latest = {d["kind"]: d for d in docs}
    if "ledger" not in latest:
        flash("Upload a ledger file first.")
        return redirect(url_for("view", pid=pid))
    try:
        inv = [extract.parse_invoice(d["name"], extract.read_text(d["name"], read(d))) for d in docs if d["kind"] == "invoice"]
        L = extract.read_table(latest["ledger"]["name"], read(latest["ledger"]), "ledger")
        B = extract.read_table(latest["bank"]["name"], read(latest["bank"]), "bank") if "bank" in latest else None
        result = checks.run_all(inv, L, B, p["threshold"])
        if checks.IsolationForest is None:
            for t in result["tests"]:
                if "Isolation Forest" in t["name"]:
                    t["exceptions"] = "not run"
        result["sample"] = sampling.mus_sample(L.to_dict("records"))
        result["documents"] = inv
        text = json.dumps(result, default=lambda o: o.item() if hasattr(o, "item") else str(o))
        text = json.dumps(json.loads(text, parse_constant=lambda _: None))   # NaN -> null
    except Exception as e:
        flash(f"Could not analyse these files: {e}")
        return redirect(url_for("view", pid=pid))
    db().execute("UPDATE projects SET analysis=? WHERE id=?", (text, pid))
    log(pid, "Analysis run", f"{len(result['findings'])} findings")
    return redirect(url_for("view", pid=pid))

@app.post("/p/<int:pid>/review")
def review(pid):
    project(pid)
    key, status, note = request.form["fkey"], request.form["status"], request.form["note"].strip()
    if status not in ("OPEN", "CONFIRMED", "DISMISSED"):
        abort(400)
    if status == "DISMISSED" and not note:
        flash("Write a short note to dismiss a finding.")
    else:
        db().execute("INSERT OR REPLACE INTO reviews VALUES(?,?,?,?)", (pid, key, status, note))
        log(pid, status.title(), f"{key} {note}")
    return redirect(url_for("view", pid=pid, _anchor=key))

@app.get("/p/<int:pid>")
def view(pid):
    p = project(pid)
    a = json.loads(p["analysis"] or "{}")
    F, show, q = findings(pid, a), request.args.get("show", "ALL"), request.args.get("q", "")
    reply = assistant.ask(q, a, {f["id"]: f["status"] for f in F}) if q and a else None
    docs = dict(db().execute("SELECT kind,COUNT(*) FROM documents WHERE project_id=? GROUP BY kind", (pid,)).fetchall())
    intact, _, rows = chain(pid)
    return render_template(
        "project.html", p=p, a=a, docs=docs, q=q, reply=reply, show=show, intact=intact, rows=rows,
        total=len(F), done=sum(f["status"] != "OPEN" for f in F),
        findings=[f for f in F if show in ("ALL", f["status"])],
    )

@app.get("/p/<int:pid>/report")
def draft(pid):
    p = project(pid)
    if not p["analysis"]:
        abort(404)
    a = json.loads(p["analysis"])
    log(pid, "Report generated")
    return report.build_report(dict(p), a, findings(pid, a), chain(pid)[1], session["user"])

if __name__ == "__main__":
    app.run(port=5000)
