
import os, sqlite3
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
from werkzeug.security import generate_password_hash, check_password_hash

app=Flask(__name__)
app.secret_key=os.getenv("SECRET_KEY","change-this-before-production")
DB=os.getenv("DATABASE_PATH","mtaa_connect.db")

def db():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row; return c

def init_db():
    c=db()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS users(
      id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,email TEXT UNIQUE NOT NULL,
      password TEXT NOT NULL,role TEXT NOT NULL DEFAULT 'customer',
      verified INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS businesses(
      id INTEGER PRIMARY KEY AUTOINCREMENT,owner_id INTEGER NOT NULL,name TEXT NOT NULL,
      category TEXT NOT NULL,area TEXT NOT NULL,description TEXT,latitude REAL,longitude REAL,
      verified INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS bookings(
      id INTEGER PRIMARY KEY AUTOINCREMENT,business_id INTEGER NOT NULL,customer_id INTEGER NOT NULL,
      booking_date TEXT NOT NULL,booking_time TEXT NOT NULL,notes TEXT,status TEXT NOT NULL DEFAULT 'pending',
      created_at TEXT NOT NULL,UNIQUE(business_id,booking_date,booking_time));
    CREATE TABLE IF NOT EXISTS reviews(
      id INTEGER PRIMARY KEY AUTOINCREMENT,business_id INTEGER NOT NULL,customer_id INTEGER NOT NULL,
      rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),comment TEXT,created_at TEXT NOT NULL);
    """)
    c.commit(); c.close()

@app.context_processor
def context(): return {"logged":bool(session.get("user_id")),"is_admin":session.get("role")=="admin"}

@app.route("/")
def home():
    q=request.args.get("q","").strip()
    c=db()
    businesses=c.execute("""SELECT b.*,COALESCE(AVG(r.rating),0) rating
      FROM businesses b LEFT JOIN reviews r ON r.business_id=b.id
      WHERE b.verified=1 AND (b.name LIKE ? OR b.area LIKE ? OR b.category LIKE ?)
      GROUP BY b.id ORDER BY b.id DESC""",(f"%{q}%",f"%{q}%",f"%{q}%")).fetchall()
    c.close()
    return render_template("home.html",businesses=businesses,q=q)

@app.route("/register",methods=["GET","POST"])
def register():
    if request.method=="POST":
        try:
            c=db()
            c.execute("INSERT INTO users(name,email,password,role,created_at) VALUES(?,?,?,?,?)",
              (request.form["name"],request.form["email"].lower(),generate_password_hash(request.form["password"]),
               request.form["role"],datetime.utcnow().isoformat()))
            c.commit(); c.close(); flash("Account created. Please sign in."); return redirect(url_for("login"))
        except sqlite3.IntegrityError: flash("Email already registered.")
    return render_template("register.html")

@app.route("/login",methods=["GET","POST"])
def login():
    if request.method=="POST":
        c=db(); u=c.execute("SELECT * FROM users WHERE email=?",(request.form["email"].lower(),)).fetchone(); c.close()
        if u and check_password_hash(u["password"],request.form["password"]):
            session.update(user_id=u["id"],name=u["name"],role=u["role"]); return redirect(url_for("home"))
        flash("Invalid email or password.")
    return render_template("login.html")

@app.route("/logout")
def logout(): session.clear(); return redirect(url_for("home"))

@app.route("/business/new",methods=["GET","POST"])
def new_business():
    if not session.get("user_id"): return redirect(url_for("login"))
    if request.method=="POST":
        c=db(); c.execute("""INSERT INTO businesses
          (owner_id,name,category,area,description,latitude,longitude,created_at)
          VALUES(?,?,?,?,?,?,?,?)""",
          (session["user_id"],request.form["name"],request.form["category"],request.form["area"],
           request.form["description"],request.form.get("latitude") or None,
           request.form.get("longitude") or None,datetime.utcnow().isoformat()))
        c.commit(); c.close(); flash("Business submitted for admin verification."); return redirect(url_for("dashboard"))
    return render_template("business.html")

@app.route("/business/<int:bid>")
def business(bid):
    c=db()
    b=c.execute("""SELECT b.*,COALESCE(AVG(r.rating),0) rating FROM businesses b
      LEFT JOIN reviews r ON r.business_id=b.id WHERE b.id=? GROUP BY b.id""",(bid,)).fetchone()
    reviews=c.execute("""SELECT r.*,u.name FROM reviews r JOIN users u ON u.id=r.customer_id
      WHERE r.business_id=? ORDER BY r.id DESC""",(bid,)).fetchall()
    c.close()
    if not b:return "Business not found",404
    return render_template("business_detail.html",business=b,reviews=reviews)

@app.route("/book/<int:bid>",methods=["GET","POST"])
def book(bid):
    if not session.get("user_id"): return redirect(url_for("login"))
    c=db(); b=c.execute("SELECT * FROM businesses WHERE id=? AND verified=1",(bid,)).fetchone()
    if not b:c.close(); return "Business unavailable",404
    if request.method=="POST":
        try:
            c.execute("""INSERT INTO bookings
              (business_id,customer_id,booking_date,booking_time,notes,created_at)
              VALUES(?,?,?,?,?,?)""",
              (bid,session["user_id"],request.form["date"],request.form["time"],
               request.form["notes"],datetime.utcnow().isoformat()))
            c.commit(); flash("Booking request sent."); return redirect(url_for("dashboard"))
        except sqlite3.IntegrityError: flash("That time is already booked.")
    c.close(); return render_template("book.html",business=b)

@app.route("/review/<int:bid>",methods=["POST"])
def review(bid):
    if not session.get("user_id"): return redirect(url_for("login"))
    c=db(); c.execute("INSERT INTO reviews(business_id,customer_id,rating,comment,created_at) VALUES(?,?,?,?,?)",
      (bid,session["user_id"],int(request.form["rating"]),request.form["comment"],datetime.utcnow().isoformat()))
    c.commit(); c.close(); return redirect(url_for("business",bid=bid))

@app.route("/dashboard")
def dashboard():
    if not session.get("user_id"): return redirect(url_for("login"))
    c=db()
    if session["role"]=="business_owner":
        bookings=c.execute("""SELECT bk.*,b.name business,u.name customer FROM bookings bk
          JOIN businesses b ON b.id=bk.business_id JOIN users u ON u.id=bk.customer_id
          WHERE b.owner_id=? ORDER BY bk.id DESC""",(session["user_id"],)).fetchall()
        businesses=c.execute("SELECT * FROM businesses WHERE owner_id=? ORDER BY id DESC",(session["user_id"],)).fetchall()
    else:
        bookings=c.execute("""SELECT bk.*,b.name business FROM bookings bk JOIN businesses b ON b.id=bk.business_id
          WHERE bk.customer_id=? ORDER BY bk.id DESC""",(session["user_id"],)).fetchall()
        businesses=[]
    c.close(); return render_template("dashboard.html",bookings=bookings,businesses=businesses)

@app.route("/admin")
def admin_panel():
    if session.get("role")!="admin": return redirect(url_for("login"))
    c=db()
    businesses=c.execute("SELECT b.*,u.email owner_email FROM businesses b JOIN users u ON u.id=b.owner_id ORDER BY b.id DESC").fetchall()
    bookings=c.execute("""SELECT bk.*,b.name business,u.name customer FROM bookings bk
      JOIN businesses b ON b.id=bk.business_id JOIN users u ON u.id=bk.customer_id ORDER BY bk.id DESC""").fetchall()
    c.close(); return render_template("admin.html",businesses=businesses,bookings=bookings)

@app.post("/admin/business/<int:bid>/<action>")
def moderate(bid,action):
    if session.get("role")!="admin": return "Forbidden",403
    c=db(); c.execute("UPDATE businesses SET verified=? WHERE id=?",(1 if action=="verify" else 0,bid)); c.commit(); c.close()
    return redirect(url_for("admin_panel"))

@app.post("/booking/<int:bid>/<status>")
def booking_status(bid,status):
    if status not in ("confirmed","declined","completed","cancelled"): return "Bad status",400
    if not session.get("user_id"): return "Forbidden",403
    c=db()
    if session.get("role")=="business_owner":
        c.execute("""UPDATE bookings SET status=? WHERE id=? AND business_id IN
          (SELECT id FROM businesses WHERE owner_id=?)""",(status,bid,session["user_id"]))
    elif session.get("role")=="admin": c.execute("UPDATE bookings SET status=? WHERE id=?",(status,bid))
    else: return "Forbidden",403
    c.commit(); c.close(); return redirect(request.referrer or url_for("dashboard"))

@app.get("/api/businesses")
def api_businesses():
    c=db(); rows=c.execute("SELECT * FROM businesses WHERE verified=1").fetchall(); c.close()
    return jsonify([dict(r) for r in rows])

if __name__=="__main__":
    init_db()
    app.run(host="127.0.0.1",port=5000,debug=True)
