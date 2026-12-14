import os
import csv
import io
import traceback
import psycopg2
from psycopg2.extras import DictCursor
from datetime import datetime, timedelta
from werkzeug.utils import secure_filename

from flask import Flask, render_template, request, redirect, url_for, flash, Response, send_from_directory
from flask_login import (LoginManager, UserMixin, login_user, logout_user,
                         login_required, current_user)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-change-me-in-production")
app.config['UPLOAD_FOLDER'] = 'static/uploads'
os.makedirs('static/uploads', exist_ok=True)
os.makedirs('static/icons', exist_ok=True)

login_manager = LoginManager(app)
login_manager.login_view = "login"

# Вставьте сюда вашу строку подключения
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://neondb_owner:npg_S0f5jbwOkRHF@ep-silent-leaf-bjzo0c7f-pooler.c-3.eu-west-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require")

SPORTS = ["Лыжные гонки", "Легкая атлетика", "Военное пятиборье"]
WORKOUT_TYPES_BY_SPORT = {
    "Лыжные гонки": ["Восстановительная", "Длительная", "Интервальная", "Темповая", "Соревнование", "Другое"],
    "Легкая атлетика": ["Кросс", "Спринт", "Интервалы", "Темповой бег", "Прыжки", "Метание", "Соревнование", "Другое"],
    "Военное пятиборье": ["Кросс", "Спринт", "Интервалы", "Темповой бег", "Прыжки", "Метание", "Плавание", "Полоса препятствий", "Соревнование", "Другое"]
}

AVATAR_GRADIENTS = [
    "linear-gradient(135deg, #8E24AA 0%, #CE93D8 100%)",
    "linear-gradient(135deg, #009688 0%, #4DB6AC 100%)",
    "linear-gradient(135deg, #6A1B9A 0%, #26A69A 100%)",
    "linear-gradient(135deg, #AB47BC 0%, #00897B 100%)",
    "linear-gradient(135deg, #7B1FA2 0%, #80CBC4 100%)",
    "linear-gradient(135deg, #4A148C 0%, #009688 100%)",
    "linear-gradient(135deg, #BA68C8 0%, #00695C 100%)",
]

@app.errorhandler(Exception)
def handle_exception(e):
    tb = traceback.format_exc()
    return f"""
    <div style="padding: 20px; font-family: sans-serif;">
        <h1 style="color: red;">Произошла ошибка</h1>
        <p>Пожалуйста, сделайте скриншот этого текста и отправьте разработчику:</p>
        <pre style="background: #f4f4f4; padding: 15px; border-radius: 8px; overflow-x: auto; white-space: pre-wrap; font-size: 12px;">{tb}</pre>
    </div>
    """, 500

@app.template_filter('initials')
def initials_filter(name):
    if not name: return "?"
    parts = name.strip().split()
    if len(parts) >= 2: return (parts[0][0] + parts[1][0]).upper()
    elif parts: return parts[0][0].upper()
    return "?"

@app.template_filter('avatar_gradient')
def avatar_gradient_filter(name):
    if not name: return AVATAR_GRADIENTS[0]
    idx = sum(ord(c) for c in name) % len(AVATAR_GRADIENTS)
    return AVATAR_GRADIENTS[idx]

@app.template_filter('format_date')
def format_date_filter(date_str):
    if not date_str: return ""
    digits = ''.join(c for c in str(date_str) if c.isdigit())
    if len(digits) == 8: return f"{digits[0:2]}.{digits[2:4]}.{digits[4:8]}"
    return date_str

def get_db():
    conn = psycopg2.connect(DATABASE_URL, cursor_factory=DictCursor)
    return conn

def init_db():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id SERIAL PRIMARY KEY,
                    email TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('athlete', 'coach')),
                    last_name TEXT DEFAULT '',
                    first_name TEXT DEFAULT '',
                    middle_name TEXT DEFAULT '',
                    birth_date TEXT DEFAULT '',
                    photo TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS athlete_profiles (
                    id SERIAL PRIMARY KEY,
                    user_id INTEGER UNIQUE NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    last_name TEXT NOT NULL,
                    first_name TEXT NOT NULL,
                    middle_name TEXT DEFAULT '',
                    birth_date TEXT DEFAULT '',
                    specialization TEXT DEFAULT '',
                    photo TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS workouts (
                    id SERIAL PRIMARY KEY,
                    athlete_profile_id INTEGER NOT NULL REFERENCES athlete_profiles(id) ON DELETE CASCADE,
                    date TEXT NOT NULL,
                    sport TEXT NOT NULL DEFAULT '',
                    style TEXT NOT NULL,
                    comment TEXT DEFAULT '',
                    distance_km REAL NOT NULL,
                    duration_min REAL NOT NULL,
                    coach_comment TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS goals (
                    id SERIAL PRIMARY KEY,
                    athlete_profile_id INTEGER UNIQUE NOT NULL REFERENCES athlete_profiles(id) ON DELETE CASCADE,
                    target_km REAL NOT NULL,
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS teams (
                    id SERIAL PRIMARY KEY,
                    name TEXT NOT NULL,
                    coach_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS team_members (
                    team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
                    athlete_profile_id INTEGER NOT NULL REFERENCES athlete_profiles(id) ON DELETE CASCADE,
                    PRIMARY KEY (team_id, athlete_profile_id)
                );
            """)
        conn.commit()
    finally:
        conn.close()

class User(UserMixin):
    def __init__(self, id, email, role, name="", photo=""):
        self.id = id; self.email = email; self.role = role; self.name = name; self.photo = photo

def _build_user(row):
    name = ""; photo = ""
    if row["role"] == "athlete":
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT last_name, first_name, middle_name, photo FROM athlete_profiles WHERE user_id = %s", (row["id"],))
                p = cur.fetchone()
            if p:
                name = f"{p['last_name']} {p['first_name']}".strip()
                if p.get('middle_name'): name += f" {p['middle_name']}"
                photo = p.get('photo') or ""
        finally:
            conn.close()
    else:
        name = f"{row.get('last_name', '')} {row.get('first_name', '')}".strip()
        if row.get('middle_name'): name += f" {row['middle_name']}"
        photo = row.get('photo') or ""
    if not name: name = "Тренер" if row["role"] == "coach" else "Спортсмен"
    return User(row["id"], row["email"], row["role"], name, photo)

@login_manager.user_loader
def load_user(user_id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM users WHERE id = %s", (user_id,))
            row = cur.fetchone()
        return _build_user(row) if row else None
    finally:
        conn.close()

@app.route("/")
def index():
    return redirect(url_for("dashboard") if current_user.is_authenticated else url_for("login"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated: return redirect(url_for("dashboard"))
    if request.method == "POST":
        email, password = request.form.get("email", "").strip().lower(), request.form.get("password", "")
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM users WHERE email = %s", (email,))
                row = cur.fetchone()
            if row and check_password_hash(row["password_hash"], password):
                login_user(_build_user(row))
                return redirect(url_for("dashboard"))
            flash("Неверный email или пароль")
        finally:
            conn.close()
    return render_template("login.html")

@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated: return redirect(url_for("dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "")
        last_name = request.form.get("last_name", "").strip()
        first_name = request.form.get("first_name", "").strip()
        middle_name = request.form.get("middle_name", "").strip()
        specialization = request.form.get("specialization", "").strip()

        birth_date_raw = request.form.get("birth_date", "").strip()
        birth_date_digits = ''.join(c for c in birth_date_raw if c.isdigit())
        if birth_date_digits and len(birth_date_digits) != 8:
            errors = ["Дата рождения должна быть в формате ДД.ММ.ГГГГ"]
            birth_date = ""
        else:
            birth_date = f"{birth_date_digits[0:2]}.{birth_date_digits[2:4]}.{birth_date_digits[4:8]}" if birth_date_digits else ""
            errors = []

        if not email or "@" not in email: errors.append("Введите корректный email")
        if len(password) < 6: errors.append("Пароль должен быть не короче 6 символов")
        if role not in ("athlete", "coach"): errors.append("Выберите роль")
        if not last_name or not first_name: errors.append("Укажите имя и фамилию")

        if not errors:
            conn = get_db()
            try:
                with conn.cursor() as cur:
                    cur.execute("INSERT INTO users (email, password_hash, role, last_name, first_name, middle_name, birth_date) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
                                (email, generate_password_hash(password), role, last_name, first_name, middle_name, birth_date))
                    user_id = cur.fetchone()['id']
                    if role == "athlete":
                        cur.execute("INSERT INTO athlete_profiles (user_id, last_name, first_name, middle_name, birth_date, specialization) VALUES (%s, %s, %s, %s, %s, %s)",
                                    (user_id, last_name, first_name, middle_name, birth_date, specialization))
                conn.commit()
                flash("Регистрация успешна!")
                return redirect(url_for("login"))
            except psycopg2.IntegrityError: 
                conn.rollback()
                errors.append("Email уже зарегистрирован")
            finally:
                conn.close()
        for e in errors: flash(e)
    return render_template("register.html", sports=SPORTS)

@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))

@app.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    conn = get_db()
    try:
        if request.method == "POST":
            action = request.form.get("action")
            if action == "profile":
                last_name = request.form.get("last_name", "").strip()
                first_name = request.form.get("first_name", "").strip()
                middle_name = request.form.get("middle_name", "").strip()
                specialization = request.form.get("specialization", "").strip() if current_user.role == "athlete" else ""
                birth_date_raw = request.form.get("birth_date", "").strip()
                birth_date_digits = ''.join(c for c in birth_date_raw if c.isdigit())
                birth_date = f"{birth_date_digits[0:2]}.{birth_date_digits[2:4]}.{birth_date_digits[4:8]}" if birth_date_digits else ""

                photo_path = None
                if 'photo' in request.files:
                    file = request.files['photo']
                    if file and file.filename != '':
                        filename = secure_filename(f"user_{current_user.id}_{file.filename}")
                        file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
                        photo_path = f"/static/uploads/{filename}"

                with conn.cursor() as cur:
                    if current_user.role == "athlete":
                        if photo_path:
                            cur.execute("UPDATE athlete_profiles SET last_name=%s, first_name=%s, middle_name=%s, birth_date=%s, specialization=%s, photo=%s WHERE user_id=%s", (last_name, first_name, middle_name, birth_date, specialization, photo_path, current_user.id))
                        else:
                            cur.execute("UPDATE athlete_profiles SET last_name=%s, first_name=%s, middle_name=%s, birth_date=%s, specialization=%s WHERE user_id=%s", (last_name, first_name, middle_name, birth_date, specialization, current_user.id))
                    else:
                        if photo_path:
                            cur.execute("UPDATE users SET last_name=%s, first_name=%s, middle_name=%s, birth_date=%s, photo=%s WHERE id=%s", (last_name, first_name, middle_name, birth_date, photo_path, current_user.id))
                        else:
                            cur.execute("UPDATE users SET last_name=%s, first_name=%s, middle_name=%s, birth_date=%s WHERE id=%s", (last_name, first_name, middle_name, birth_date, current_user.id))
                conn.commit()
                flash("Профиль обновлён!")
            elif action == "password":
                old_pass = request.form.get("old_password", "")
                new_pass = request.form.get("new_password", "")
                if len(new_pass) < 6:
                    flash("Новый пароль должен быть не короче 6 символов.")
                else:
                    with conn.cursor() as cur:
                        cur.execute("SELECT password_hash FROM users WHERE id=%s", (current_user.id,))
                        row = cur.fetchone()
                        if row and check_password_hash(row["password_hash"], old_pass):
                            cur.execute("UPDATE users SET password_hash=%s WHERE id=%s", (generate_password_hash(new_pass), current_user.id))
                            conn.commit()
                            flash("Пароль успешно изменён!")
                        else:
                            flash("Неверный текущий пароль.")
            return redirect(url_for("settings"))

        profile = None
        with conn.cursor() as cur:
            if current_user.role == "athlete":
                cur.execute("SELECT * FROM athlete_profiles WHERE user_id=%s", (current_user.id,))
            else:
                cur.execute("SELECT * FROM users WHERE id=%s", (current_user.id,))
            profile = cur.fetchone()
        return render_template("settings.html", profile=profile, sports=SPORTS)
    finally:
        conn.close()

@app.route("/dashboard")
@login_required
def dashboard():
    info = {"role": current_user.role, "email": current_user.email, "name": current_user.name, "photo": current_user.photo}
    goal_info = None
    week_days = []
    chart_labels = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    chart_values = [0.0] * 7
    teams = []
    today = datetime.now().date()
    monday = today - timedelta(days=today.weekday())
    sunday = monday + timedelta(days=6)
    
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if current_user.role == "athlete":
                cur.execute("SELECT id FROM athlete_profiles WHERE user_id = %s", (current_user.id,))
                profile = cur.fetchone()
                if profile:
                    cur.execute("SELECT * FROM goals WHERE athlete_profile_id = %s", (profile["id"],))
                    goal = cur.fetchone()
                    if goal:
                        cur.execute("SELECT SUM(distance_km) as total FROM workouts WHERE athlete_profile_id = %s AND date >= %s AND date <= %s", (profile["id"], goal["start_date"], goal["end_date"]))
                        row = cur.fetchone()
                        current_km, target_km = row["total"] or 0, goal["target_km"]
                        percent = min(100, round((current_km / target_km) * 100, 1)) if target_km > 0 else 0
                        goal_info = {"target": target_km, "current": round(current_km, 1), "percent": percent, "start": goal["start_date"], "end": goal["end_date"]}
                    
                    cur.execute("SELECT date, distance_km FROM workouts WHERE athlete_profile_id = %s AND date >= %s AND date <= %s", (profile["id"], monday.strftime("%Y-%m-%d"), sunday.strftime("%Y-%m-%d")))
                    rows = cur.fetchall()
                    days_with_workout = set()
                    for r in rows:
                        try:
                            d_idx = (datetime.strptime(r["date"], "%Y-%m-%d").date() - monday).days
                            if 0 <= d_idx < 7:
                                chart_values[d_idx] += r["distance_km"]
                                days_with_workout.add(r["date"])
                        except: pass
                    
                    russian_days = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
                    for i in range(7):
                        d = monday + timedelta(days=i)
                        week_days.append({"date": d.strftime("%Y-%m-%d"), "day_name": russian_days[i], "has_workout": d.strftime("%Y-%m-%d") in days_with_workout, "is_today": d == today})
            else:
                cur.execute("SELECT t.*, (SELECT COUNT(*) FROM team_members WHERE team_id=t.id) as members_count FROM teams t WHERE t.coach_id = %s ORDER BY t.name", (current_user.id,))
                teams = cur.fetchall()
    finally:
        conn.close()
        
    chart_values = [round(v, 1) for v in chart_values]
    return render_template("dashboard.html", info=info, goal=goal_info, week_days=week_days, chart_labels=chart_labels, chart_values=chart_values, teams=teams)

@app.route("/goal", methods=["GET", "POST"])
@login_required
def set_goal():
    if current_user.role != "athlete": return redirect(url_for("dashboard"))
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM athlete_profiles WHERE user_id = %s", (current_user.id,))
            profile = cur.fetchone()
            
            if request.method == "POST":
                if request.form.get("action") == "delete":
                    cur.execute("DELETE FROM goals WHERE athlete_profile_id = %s", (profile["id"],))
                    conn.commit(); flash("Цель удалена."); return redirect(url_for("dashboard"))
                try:
                    target_km = float(request.form.get("target_km", "0").replace(",", "."))
                    if target_km <= 0: raise ValueError
                except ValueError:
                    flash("Цель должна быть больше нуля."); return redirect(url_for("set_goal"))
                
                cur.execute("""INSERT INTO goals (athlete_profile_id, target_km, start_date, end_date) VALUES (%s, %s, %s, %s)
                    ON CONFLICT(athlete_profile_id) DO UPDATE SET target_km=EXCLUDED.target_km, start_date=EXCLUDED.start_date, end_date=EXCLUDED.end_date""",
                    (profile["id"], target_km, request.form.get("start_date"), request.form.get("end_date")))
                conn.commit(); flash("Цель сохранена!"); return redirect(url_for("dashboard"))
                
            cur.execute("SELECT * FROM goals WHERE athlete_profile_id = %s", (profile["id"],))
            current_goal = cur.fetchone()
        return render_template("goal_form.html", goal=current_goal)
    finally:
        conn.close()

@app.route("/teams")
@login_required
def teams():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if current_user.role == "coach":
                cur.execute("SELECT t.*, (SELECT COUNT(*) FROM team_members WHERE team_id=t.id) as members_count FROM teams t WHERE t.coach_id = %s ORDER BY t.name", (current_user.id,))
                my_teams = cur.fetchall()
                return render_template("teams.html", teams=my_teams, mode="coach")
            else:
                cur.execute("SELECT id FROM athlete_profiles WHERE user_id = %s", (current_user.id,))
                profile = cur.fetchone()
                cur.execute("""SELECT t.*, u.email as coach_email, (SELECT COUNT(*) FROM team_members WHERE team_id=t.id) as members_count
                    FROM teams t JOIN team_members tm ON tm.team_id = t.id JOIN users u ON t.coach_id = u.id WHERE tm.athlete_profile_id = %s ORDER BY t.name""", (profile["id"],))
                my_teams = cur.fetchall()
                return render_template("teams.html", teams=my_teams, mode="athlete")
    finally:
        conn.close()

@app.route("/teams/create", methods=["POST"])
@login_required
def create_team():
    if current_user.role != "coach": return redirect(url_for("teams"))
    name = request.form.get("name", "").strip()
    if name:
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO teams (name, coach_id) VALUES (%s, %s)", (name, current_user.id))
            conn.commit()
            flash(f"Команда «{name}» создана!")
        finally:
            conn.close()
    return redirect(url_for("teams"))

@app.route("/teams/<int:id>")
@login_required
def team_detail(id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT t.*, u.email as coach_email FROM teams t JOIN users u ON t.coach_id=u.id WHERE t.id = %s", (id,))
            team = cur.fetchone()
            if not team: return redirect(url_for("teams"))
            
            is_owner = (current_user.role == "coach" and team["coach_id"] == current_user.id)
            if current_user.role == "athlete":
                cur.execute("SELECT id FROM athlete_profiles WHERE user_id = %s", (current_user.id,))
                profile = cur.fetchone()
                cur.execute("SELECT 1 FROM team_members WHERE team_id=%s AND athlete_profile_id=%s", (id, profile["id"]))
                if not cur.fetchone():
                    return redirect(url_for("teams"))
            elif not is_owner: return redirect(url_for("teams"))
            
            cur.execute("""SELECT a.id, a.last_name, a.first_name, a.middle_name, a.specialization, a.photo, u.email
                FROM team_members tm JOIN athlete_profiles a ON tm.athlete_profile_id = a.id
                JOIN users u ON a.user_id = u.id WHERE tm.team_id = %s ORDER BY a.last_name""", (id,))
            members = cur.fetchall()
        return render_template("team_detail.html", team=team, members=members, is_owner=is_owner)
    finally:
        conn.close()

@app.route("/teams/<int:id>/add", methods=["POST"])
@login_required
def add_to_team(id):
    if current_user.role != "coach": return redirect(url_for("teams"))
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT coach_id FROM teams WHERE id = %s", (id,))
            team = cur.fetchone()
            if not team or team["coach_id"] != current_user.id: return redirect(url_for("teams"))
            
            cur.execute("SELECT id, role FROM users WHERE email = %s", (request.form.get("email", "").strip().lower(),))
            user = cur.fetchone()
            if not user or user["role"] != "athlete":
                flash("Спортсмен не найден."); return redirect(url_for("team_detail", id=id))
                
            cur.execute("SELECT id FROM athlete_profiles WHERE user_id = %s", (user["id"],))
            profile = cur.fetchone()
            
            cur.execute("SELECT 1 FROM team_members WHERE team_id=%s AND athlete_profile_id=%s", (id, profile["id"]))
            if not cur.fetchone():
                cur.execute("INSERT INTO team_members (team_id, athlete_profile_id) VALUES (%s, %s)", (id, profile["id"]))
                conn.commit(); flash("Спортсмен добавлен!")
    finally:
        conn.close()
    return redirect(url_for("team_detail", id=id))

@app.route("/teams/<int:id>/remove/<int:athlete_id>", methods=["POST"])
@login_required
def remove_from_team(id, athlete_id):
    if current_user.role == "coach":
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM team_members WHERE team_id=%s AND athlete_profile_id=%s AND team_id IN (SELECT id FROM teams WHERE coach_id=%s)", (id, athlete_id, current_user.id))
            conn.commit()
        finally:
            conn.close()
    return redirect(url_for("team_detail", id=id))

@app.route("/teams/<int:id>/delete", methods=["POST"])
@login_required
def delete_team(id):
    if current_user.role == "coach":
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM teams WHERE id = %s AND coach_id = %s", (id, current_user.id))
            conn.commit(); flash("Команда удалена.")
        finally:
            conn.close()
    return redirect(url_for("teams"))

@app.route("/athlete/<int:id>")
@login_required
def athlete_profile(id):
    if current_user.role != "coach": return redirect(url_for("dashboard"))
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT a.*, u.email FROM athlete_profiles a JOIN users u ON a.user_id = u.id WHERE a.id = %s", (id,))
            athlete = cur.fetchone()
            if not athlete: return redirect(url_for("teams"))
            
            cur.execute("SELECT 1 FROM team_members tm JOIN teams t ON tm.team_id = t.id WHERE tm.athlete_profile_id = %s AND t.coach_id = %s", (id, current_user.id))
            if not cur.fetchone():
                flash("Этот спортсмен не в вашей команде.")
                return redirect(url_for("teams"))
                
            cur.execute("SELECT * FROM workouts WHERE athlete_profile_id = %s ORDER BY date DESC", (id,))
            workouts = cur.fetchall()
            
            cur.execute("SELECT * FROM goals WHERE athlete_profile_id = %s", (id,))
            goal = cur.fetchone()
            
            total_km = sum(w["distance_km"] for w in workouts)
            total_min = sum(w["duration_min"] for w in workouts)
            
            today = datetime.now().date()
            monday = today - timedelta(days=today.weekday())
            sunday = monday + timedelta(days=6)
            chart_values = [0.0] * 7
            cur.execute("SELECT date, distance_km FROM workouts WHERE athlete_profile_id = %s AND date >= %s AND date <= %s", (id, monday.strftime("%Y-%m-%d"), sunday.strftime("%Y-%m-%d")))
            rows = cur.fetchall()
            for r in rows:
                try:
                    d_idx = (datetime.strptime(r["date"], "%Y-%m-%d").date() - monday).days
                    if 0 <= d_idx < 7: chart_values[d_idx] += r["distance_km"]
                except: pass
        chart_values = [round(v, 1) for v in chart_values]
        chart_labels = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
        return render_template("athlete_profile.html", athlete=athlete, workouts=workouts, goal=goal, total_km=round(total_km, 1), total_min=round(total_min), chart_labels=chart_labels, chart_values=chart_values)
    finally:
        conn.close()

@app.route("/workouts")
@login_required
def workouts():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if current_user.role == "athlete":
                cur.execute("SELECT id FROM athlete_profiles WHERE user_id = %s", (current_user.id,))
                profile = cur.fetchone()
                cur.execute("SELECT w.*, a.last_name, a.first_name, a.photo FROM workouts w JOIN athlete_profiles a ON w.athlete_profile_id = a.id WHERE w.athlete_profile_id = %s ORDER BY w.date DESC", (profile["id"],))
                rows = cur.fetchall()
            else:
                cur.execute("SELECT w.*, a.last_name, a.first_name, a.photo FROM workouts w JOIN athlete_profiles a ON w.athlete_profile_id = a.id ORDER BY w.date DESC")
                rows = cur.fetchall()
        return render_template("workouts.html", workouts=rows)
    finally:
        conn.close()

@app.route("/workouts/add", methods=["GET", "POST"])
@login_required
def add_workout():
    if current_user.role != "athlete": return redirect(url_for("workouts"))
    if request.method == "POST":
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM athlete_profiles WHERE user_id = %s", (current_user.id,))
                profile = cur.fetchone()
                if not profile:
                    raise Exception("Профиль не найден.")
                
                distance = float(request.form.get("distance_km", "0").replace(",", "."))
                duration = float(request.form.get("duration_min", "0").replace(",", "."))
                sport = request.form.get("sport", "")
                workout_type = request.form.get("workout_type", "")
                date_str = request.form.get("date")
                comment = request.form.get("comment", "").strip()

                cur.execute("INSERT INTO workouts (athlete_profile_id, date, sport, style, comment, distance_km, duration_min) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                             (profile["id"], date_str, sport, workout_type, comment, distance, duration))
            conn.commit()
            flash("Тренировка добавлена!")
            return redirect(url_for("workouts"))
        except Exception as e:
            flash(f"ОШИБКА: {str(e)}")
        finally:
            conn.close()
    return render_template("workout_form.html", workout=None, sports=SPORTS, types_data=WORKOUT_TYPES_BY_SPORT, action="add")

@app.route("/workouts/<int:id>/edit", methods=["GET", "POST"])
@login_required
def edit_workout(id):
    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM workouts WHERE id = %s", (id,))
            workout = cur.fetchone()
            if not workout: return "Не найдено", 404
            
            if current_user.role == "athlete":
                cur.execute("SELECT id FROM athlete_profiles WHERE user_id = %s", (current_user.id,))
                profile = cur.fetchone()
                if workout["athlete_profile_id"] != profile["id"]: return redirect(url_for("workouts"))
            else: return redirect(url_for("workouts"))
            
            if request.method == "POST":
                try:
                    distance = float(request.form.get("distance_km").replace(",", "."))
                    duration = float(request.form.get("duration_min").replace(",", "."))
                except ValueError:
                    flash("Неверный формат чисел.")
                    return render_template("workout_form.html", workout=workout, sports=SPORTS, types_data=WORKOUT_TYPES_BY_SPORT, action="edit")
                sport = request.form.get("sport", "")
                workout_type = request.form.get("workout_type", "")
                cur.execute("UPDATE workouts SET date=%s, sport=%s, style=%s, comment=%s, distance_km=%s, duration_min=%s WHERE id=%s",
                             (request.form.get("date"), sport, workout_type, request.form.get("comment", "").strip(), distance, duration, id))
                conn.commit(); flash("Обновлено!"); return redirect(url_for("workouts"))
        return render_template("workout_form.html", workout=workout, sports=SPORTS, types_data=WORKOUT_TYPES_BY_SPORT, action="edit")
    finally:
        conn.close()

@app.route("/workouts/<int:id>/delete", methods=["POST"])
@login_required
def delete_workout(id):
    if current_user.role == "athlete":
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM athlete_profiles WHERE user_id = %s", (current_user.id,))
                profile = cur.fetchone()
                if profile:
                    cur.execute("DELETE FROM workouts WHERE id = %s AND athlete_profile_id = %s", (id, profile["id"]))
                    conn.commit(); flash("Удалено.")
        finally:
            conn.close()
    return redirect(url_for("workouts"))

@app.route("/workouts/<int:id>/review", methods=["POST"])
@login_required
def review_workout(id):
    if current_user.role == "coach":
        conn = get_db()
        try:
            with conn.cursor() as cur:
                cur.execute("UPDATE workouts SET coach_comment=%s WHERE id=%s", (request.form.get("coach_comment", "").strip(), id))
            conn.commit(); flash("Комментарий сохранён!")
        finally:
            conn.close()
    return redirect(request.referrer or url_for("workouts"))

@app.route("/stats")
@login_required
def stats():
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if current_user.role == "athlete":
                cur.execute("SELECT id FROM athlete_profiles WHERE user_id = %s", (current_user.id,))
                profile = cur.fetchone()
                cur.execute("SELECT * FROM workouts WHERE athlete_profile_id = %s", (profile["id"],))
                rows = cur.fetchall()
            else:
                cur.execute("SELECT * FROM workouts")
                rows = cur.fetchall()
        
        total_km = sum(r["distance_km"] for r in rows)
        total_min = sum(r["duration_min"] for r in rows)
        avg_speed = (total_km / (total_min / 60)) if total_min > 0 else 0
        style_data, month_data = {}, {}
        for r in rows:
            key = r["style"] or "Неизвестно"
            style_data[key] = style_data.get(key, 0) + r["distance_km"]
            month_data[r["date"][:7]] = month_data.get(r["date"][:7], 0) + r["distance_km"]
        sorted_months = dict(sorted(month_data.items()))
        return render_template("stats.html", total_km=round(total_km, 1), total_min=round(total_min), avg_speed=round(avg_speed, 1),
                               style_labels=list(style_data.keys()), style_values=list(style_data.values()),
                               month_labels=list(sorted_months.keys()), month_values=list(sorted_months.values()))
    finally:
        conn.close()

@app.route("/export/csv")
@login_required
def export_csv():
    athlete_id = request.args.get("athlete_id", type=int)
    conn = get_db()
    try:
        with conn.cursor() as cur:
            if current_user.role == "athlete":
                cur.execute("SELECT id, last_name FROM athlete_profiles WHERE user_id=%s", (current_user.id,))
                profile = cur.fetchone()
                athlete_id = profile["id"]
                filename = f"workouts_{profile['last_name']}.csv"
                cur.execute("SELECT w.*, a.last_name, a.first_name FROM workouts w JOIN athlete_profiles a ON w.athlete_profile_id = a.id WHERE w.athlete_profile_id = %s ORDER BY w.date DESC", (athlete_id,))
                rows = cur.fetchall()
            else:
                if athlete_id:
                    cur.execute("SELECT last_name FROM athlete_profiles WHERE id=%s", (athlete_id,))
                    profile = cur.fetchone()
                    filename = f"workouts_{profile['last_name']}.csv" if profile else "workouts.csv"
                else:
                    filename = "workouts_my_team.csv"
                
                query = """SELECT w.*, a.last_name, a.first_name FROM workouts w
                           JOIN athlete_profiles a ON w.athlete_profile_id = a.id
                           JOIN team_members tm ON a.id = tm.athlete_profile_id
                           JOIN teams t ON tm.team_id = t.id
                           WHERE t.coach_id = %s"""
                params = [current_user.id]
                if athlete_id:
                    query += " AND a.id = %s"
                    params.append(athlete_id)
                query += " ORDER BY w.date DESC"
                cur.execute(query, params)
                rows = cur.fetchall()

        si = io.StringIO()
        cw = csv.writer(si, delimiter=';')
        cw.writerow(['Дата', 'Спортсмен', 'Вид спорта', 'Тренировка', 'Км', 'Мин', 'Комментарий', 'Оценка тренера'])
        for r in rows:
            cw.writerow([r['date'], f"{r['last_name']} {r['first_name']}", r['sport'], r['style'], r['distance_km'], r['duration_min'], r['comment'], r['coach_comment']])
        return Response(si.getvalue().encode('utf-8-sig'), mimetype="text/csv", headers={"Content-Disposition": f"attachment; filename={filename}"})
    finally:
        conn.close()

@app.route('/sw.js')
def service_worker():
    resp = send_from_directory('static', 'sw.js', mimetype='application/javascript')
    resp.headers['Service-Worker-Allowed'] = '/'
    resp.headers['Cache-Control'] = 'no-cache'
    return resp


@app.route('/offline')
def offline():
    return render_template('offline.html')

with app.app_context():
    init_db()

if __name__ == "__main__":
 app.run(host="0.0.0.0", port=5001, debug=True)
