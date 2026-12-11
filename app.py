import os
import csv
import io
import sqlite3
from datetime import datetime, timedelta
from werkzeug.utils import secure_filename

from flask import Flask, render_template, request, redirect, url_for, flash, Response
from flask_login import (LoginManager, UserMixin, login_user, logout_user,
                         login_required, current_user)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-change-me-in-production")
app.config['UPLOAD_FOLDER'] = 'static/uploads'
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

login_manager = LoginManager(app)
login_manager.login_view = "login"

DB = os.environ.get("DB_PATH", "diary_mobile.db")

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
    """Приводит дату к виду ДД.ММ.ГГГГ. Принимает 12122004, 12.12.2004, 12-12-2004 и т.д."""
    if not date_str:
        return ""
    digits = ''.join(c for c in str(date_str) if c.isdigit())
    if len(digits) == 8:
        return f"{digits[0:2]}.{digits[2:4]}.{digits[4:8]}"
    return date_str

def get_db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    with get_db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('athlete', 'coach')), created_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS athlete_profiles (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER UNIQUE NOT NULL REFERENCES users(id) ON DELETE CASCADE, last_name TEXT NOT NULL, first_name TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS workouts (id INTEGER PRIMARY KEY AUTOINCREMENT, athlete_profile_id INTEGER NOT NULL REFERENCES athlete_profiles(id) ON DELETE CASCADE, date TEXT NOT NULL, style TEXT NOT NULL, comment TEXT DEFAULT '', distance_km REAL NOT NULL, duration_min REAL NOT NULL, coach_comment TEXT DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS goals (id INTEGER PRIMARY KEY AUTOINCREMENT, athlete_profile_id INTEGER UNIQUE NOT NULL REFERENCES athlete_profiles(id) ON DELETE CASCADE, target_km REAL NOT NULL, start_date TEXT NOT NULL, end_date TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS teams (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, coach_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS team_members (team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE, athlete_profile_id INTEGER NOT NULL REFERENCES athlete_profiles(id) ON DELETE CASCADE, PRIMARY KEY (team_id, athlete_profile_id));
            CREATE INDEX IF NOT EXISTS idx_workouts_athlete ON workouts(athlete_profile_id);
        """)
        # Безопасная миграция для всех новых полей
        try: conn.execute("ALTER TABLE users ADD COLUMN last_name TEXT DEFAULT ''")
        except sqlite3.OperationalError: pass
        try: conn.execute("ALTER TABLE users ADD COLUMN first_name TEXT DEFAULT ''")
        except sqlite3.OperationalError: pass
        try: conn.execute("ALTER TABLE users ADD COLUMN middle_name TEXT DEFAULT ''")
        except sqlite3.OperationalError: pass
        try: conn.execute("ALTER TABLE users ADD COLUMN birth_date TEXT DEFAULT ''")
        except sqlite3.OperationalError: pass
        try: conn.execute("ALTER TABLE users ADD COLUMN photo TEXT DEFAULT ''")
        except sqlite3.OperationalError: pass
        
        try: conn.execute("ALTER TABLE athlete_profiles ADD COLUMN middle_name TEXT DEFAULT ''")
        except sqlite3.OperationalError: pass
        try: conn.execute("ALTER TABLE athlete_profiles ADD COLUMN birth_date TEXT DEFAULT ''")
        except sqlite3.OperationalError: pass
        try: conn.execute("ALTER TABLE athlete_profiles ADD COLUMN specialization TEXT DEFAULT ''")
        except sqlite3.OperationalError: pass
        try: conn.execute("ALTER TABLE athlete_profiles ADD COLUMN photo TEXT DEFAULT ''")
        except sqlite3.OperationalError: pass
        
        try: conn.execute("ALTER TABLE workouts ADD COLUMN coach_comment TEXT DEFAULT ''")
        except sqlite3.OperationalError: pass
        try: conn.execute("ALTER TABLE workouts ADD COLUMN sport TEXT DEFAULT ''")
        except sqlite3.OperationalError: pass

class User(UserMixin):
    def __init__(self, id, email, role, name="", photo=""):
        self.id = id; self.email = email; self.role = role; self.name = name; self.photo = photo

def _build_user(row):
    name = ""
    photo = ""
    if row["role"] == "athlete":
        with get_db() as conn:
            p = conn.execute("SELECT last_name, first_name, middle_name, photo FROM athlete_profiles WHERE user_id = ?", (row["id"],)).fetchone()
        if p: 
            name = f"{p['last_name']} {p['first_name']}".strip()
            if p['middle_name']: name += f" {p['middle_name']}"
            photo = p['photo']
    else:
        name = f"{row['last_name']} {row['first_name']}".strip()
        if row['middle_name']: name += f" {row['middle_name']}"
        photo = row['photo']
        
    if not name: name = "Тренер" if row["role"] == "coach" else "Спортсмен"
    return User(row["id"], row["email"], row["role"], name, photo)

@login_manager.user_loader
def load_user(user_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return _build_user(row) if row else None

@app.route("/")
def index():
    return redirect(url_for("dashboard") if current_user.is_authenticated else url_for("login"))

@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated: return redirect(url_for("dashboard"))
    if request.method == "POST":
        email, password = request.form.get("email", "").strip().lower(), request.form.get("password", "")
        with get_db() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if row and check_password_hash(row["password_hash"], password):
            login_user(_build_user(row))
            return redirect(url_for("dashboard"))
        flash("Неверный email или пароль")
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
        birth_date_raw = request.form.get("birth_date", "").strip()
        birth_date_digits = ''.join(c for c in birth_date_raw if c.isdigit())
        if birth_date_digits:
            if len(birth_date_digits) != 8:
                errors.append("Дата рождения должна быть в формате ДД.ММ.ГГГГ")
                birth_date = ""
            else:
                birth_date = f"{birth_date_digits[0:2]}.{birth_date_digits[2:4]}.{birth_date_digits[4:8]}"
        else:
            birth_date = ""
        specialization = request.form.get("specialization", "").strip()

        errors = []
        if not email or "@" not in email: errors.append("Введите корректный email")
        if len(password) < 6: errors.append("Пароль должен быть не короче 6 символов")
        if role not in ("athlete", "coach"): errors.append("Выберите роль")
        if not last_name or not first_name: errors.append("Укажите имя и фамилию")

        if not errors:
            try:
                with get_db() as conn:
                    cur = conn.execute("INSERT INTO users (email, password_hash, role, last_name, first_name, middle_name, birth_date) VALUES (?, ?, ?, ?, ?, ?, ?)", 
                                       (email, generate_password_hash(password), role, last_name, first_name, middle_name, birth_date))
                    if role == "athlete":
                        conn.execute("INSERT INTO athlete_profiles (user_id, last_name, first_name, middle_name, birth_date, specialization) VALUES (?, ?, ?, ?, ?, ?)", 
                                     (cur.lastrowid, last_name, first_name, middle_name, birth_date, specialization))
                    conn.commit()
                flash("Регистрация успешна!")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError: errors.append("Email уже зарегистрирован")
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
    with get_db() as conn:
        if request.method == "POST":
            action = request.form.get("action")
            if action == "profile":
                last_name = request.form.get("last_name", "").strip()
                first_name = request.form.get("first_name", "").strip()
                middle_name = request.form.get("middle_name", "").strip()
                birth_date_raw = request.form.get("birth_date", "").strip()
                birth_date_digits = ''.join(c for c in birth_date_raw if c.isdigit())
                if birth_date_digits and len(birth_date_digits) != 8:
                    flash("Дата рождения должна быть в формате ДД.ММ.ГГГГ.")
                    return redirect(url_for("settings"))
                if birth_date_digits:
                    birth_date = f"{birth_date_digits[0:2]}.{birth_date_digits[2:4]}.{birth_date_digits[4:8]}"
                else:
                    birth_date = ""
                specialization = request.form.get("specialization", "").strip() if current_user.role == "athlete" else ""
                
                photo_path = None
                if 'photo' in request.files:
                    file = request.files['photo']
                    if file and file.filename != '':
                        filename = secure_filename(f"user_{current_user.id}_{file.filename}")
                        file.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
                        photo_path = f"/static/uploads/{filename}"

                if current_user.role == "athlete":
                    if photo_path:
                        conn.execute("UPDATE athlete_profiles SET last_name=?, first_name=?, middle_name=?, birth_date=?, specialization=?, photo=? WHERE user_id=?", (last_name, first_name, middle_name, birth_date, specialization, photo_path, current_user.id))
                    else:
                        conn.execute("UPDATE athlete_profiles SET last_name=?, first_name=?, middle_name=?, birth_date=?, specialization=? WHERE user_id=?", (last_name, first_name, middle_name, birth_date, specialization, current_user.id))
                else:
                    if photo_path:
                        conn.execute("UPDATE users SET last_name=?, first_name=?, middle_name=?, birth_date=?, photo=? WHERE id=?", (last_name, first_name, middle_name, birth_date, photo_path, current_user.id))
                    else:
                        conn.execute("UPDATE users SET last_name=?, first_name=?, middle_name=?, birth_date=? WHERE id=?", (last_name, first_name, middle_name, birth_date, current_user.id))
                conn.commit()
                flash("Профиль обновлён!")
                
            elif action == "password":
                old_pass = request.form.get("old_password", "")
                new_pass = request.form.get("new_password", "")
                if len(new_pass) < 6:
                    flash("Новый пароль должен быть не короче 6 символов.")
                else:
                    row = conn.execute("SELECT password_hash FROM users WHERE id=?", (current_user.id,)).fetchone()
                    if row and check_password_hash(row["password_hash"], old_pass):
                        conn.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(new_pass), current_user.id))
                        conn.commit()
                        flash("Пароль успешно изменён!")
                    else:
                        flash("Неверный текущий пароль.")
            return redirect(url_for("settings"))

        profile = None
        if current_user.role == "athlete":
            profile = conn.execute("SELECT * FROM athlete_profiles WHERE user_id=?", (current_user.id,)).fetchone()
        else:
            profile = conn.execute("SELECT * FROM users WHERE id=?", (current_user.id,)).fetchone()

    return render_template("settings.html", profile=profile, sports=SPORTS)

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

    with get_db() as conn:
        if current_user.role == "athlete":
            profile = conn.execute("SELECT id FROM athlete_profiles WHERE user_id = ?", (current_user.id,)).fetchone()
            if profile:
                # Цели
                goal = conn.execute("SELECT * FROM goals WHERE athlete_profile_id = ?", (profile["id"],)).fetchone()
                if goal:
                    row = conn.execute("SELECT SUM(distance_km) as total FROM workouts WHERE athlete_profile_id = ? AND date >= ? AND date <= ?",
                                       (profile["id"], goal["start_date"], goal["end_date"])).fetchone()
                    current_km, target_km = row["total"] or 0, goal["target_km"]
                    percent = min(100, round((current_km / target_km) * 100, 1)) if target_km > 0 else 0
                    goal_info = {"target": target_km, "current": round(current_km, 1), "percent": percent, "start": goal["start_date"], "end": goal["end_date"]}

                # Данные для столбчатой диаграммы (Текущая неделя)
                rows = conn.execute("SELECT date, distance_km FROM workouts WHERE athlete_profile_id = ? AND date >= ? AND date <= ?",
                                    (profile["id"], monday.strftime("%Y-%m-%d"), sunday.strftime("%Y-%m-%d"))).fetchall()
                days_with_workout = set()
                for r in rows:
                    d_idx = (datetime.strptime(r["date"], "%Y-%m-%d").date() - monday).days
                    if 0 <= d_idx < 7:
                        chart_values[d_idx] += r["distance_km"]
                        days_with_workout.add(r["date"])
                
                russian_days = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
                for i in range(7):
                    d = monday + timedelta(days=i)
                    week_days.append({
                        "date": d.strftime("%Y-%m-%d"),
                        "day_name": russian_days[i],
                        "has_workout": d.strftime("%Y-%m-%d") in days_with_workout,
                        "is_today": d == today,
                    })
        else:
            # Для тренера получаем его команды для быстрого перехода
            teams = conn.execute("SELECT t.*, (SELECT COUNT(*) FROM team_members WHERE team_id=t.id) as members_count FROM teams t WHERE t.coach_id = ? ORDER BY t.name", (current_user.id,)).fetchall()

    chart_values = [round(v, 1) for v in chart_values]

    return render_template("dashboard.html", info=info, goal=goal_info, week_days=week_days, 
                           chart_labels=chart_labels, chart_values=chart_values, teams=teams)

@app.route("/goal", methods=["GET", "POST"])
@login_required
def set_goal():
    if current_user.role != "athlete": return redirect(url_for("dashboard"))
    with get_db() as conn:
        profile = conn.execute("SELECT id FROM athlete_profiles WHERE user_id = ?", (current_user.id,)).fetchone()
        if request.method == "POST":
            if request.form.get("action") == "delete":
                conn.execute("DELETE FROM goals WHERE athlete_profile_id = ?", (profile["id"],))
                conn.commit(); flash("Цель удалена."); return redirect(url_for("dashboard"))
            try:
                target_km = float(request.form.get("target_km", "0").replace(",", "."))
                if target_km <= 0: raise ValueError
            except ValueError:
                flash("Цель должна быть больше нуля."); return redirect(url_for("set_goal"))
            conn.execute("""INSERT INTO goals (athlete_profile_id, target_km, start_date, end_date) VALUES (?, ?, ?, ?)
                ON CONFLICT(athlete_profile_id) DO UPDATE SET target_km=excluded.target_km, start_date=excluded.start_date, end_date=excluded.end_date""",
                (profile["id"], target_km, request.form.get("start_date"), request.form.get("end_date")))
            conn.commit(); flash("Цель сохранена!"); return redirect(url_for("dashboard"))
        current_goal = conn.execute("SELECT * FROM goals WHERE athlete_profile_id = ?", (profile["id"],)).fetchone()
    return render_template("goal_form.html", goal=current_goal)

@app.route("/teams")
@login_required
def teams():
    with get_db() as conn:
        if current_user.role == "coach":
            my_teams = conn.execute("SELECT t.*, (SELECT COUNT(*) FROM team_members WHERE team_id=t.id) as members_count FROM teams t WHERE t.coach_id = ? ORDER BY t.name", (current_user.id,)).fetchall()
            return render_template("teams.html", teams=my_teams, mode="coach")
        else:
            profile = conn.execute("SELECT id FROM athlete_profiles WHERE user_id = ?", (current_user.id,)).fetchone()
            my_teams = conn.execute("""SELECT t.*, u.email as coach_email, (SELECT COUNT(*) FROM team_members WHERE team_id=t.id) as members_count 
                FROM teams t JOIN team_members tm ON tm.team_id = t.id JOIN users u ON t.coach_id = u.id WHERE tm.athlete_profile_id = ? ORDER BY t.name""", (profile["id"],)).fetchall()
            return render_template("teams.html", teams=my_teams, mode="athlete")

@app.route("/teams/create", methods=["POST"])
@login_required
def create_team():
    if current_user.role != "coach": return redirect(url_for("teams"))
    name = request.form.get("name", "").strip()
    if name:
        with get_db() as conn:
            conn.execute("INSERT INTO teams (name, coach_id) VALUES (?, ?)", (name, current_user.id))
            conn.commit()
        flash(f"Команда «{name}» создана!")
    return redirect(url_for("teams"))

@app.route("/teams/<int:id>")
@login_required
def team_detail(id):
    with get_db() as conn:
        team = conn.execute("SELECT t.*, u.email as coach_email FROM teams t JOIN users u ON t.coach_id=u.id WHERE t.id = ?", (id,)).fetchone()
        if not team: return redirect(url_for("teams"))
        is_owner = (current_user.role == "coach" and team["coach_id"] == current_user.id)
        if current_user.role == "athlete":
            profile = conn.execute("SELECT id FROM athlete_profiles WHERE user_id = ?", (current_user.id,)).fetchone()
            if not conn.execute("SELECT 1 FROM team_members WHERE team_id=? AND athlete_profile_id=?", (id, profile["id"])).fetchone():
                return redirect(url_for("teams"))
        elif not is_owner: return redirect(url_for("teams"))
        
        members = conn.execute("""SELECT a.id, a.last_name, a.first_name, a.middle_name, a.specialization, a.photo, u.email 
            FROM team_members tm JOIN athlete_profiles a ON tm.athlete_profile_id = a.id 
            JOIN users u ON a.user_id = u.id WHERE tm.team_id = ? ORDER BY a.last_name""", (id,)).fetchall()
    return render_template("team_detail.html", team=team, members=members, is_owner=is_owner)

@app.route("/teams/<int:id>/add", methods=["POST"])
@login_required
def add_to_team(id):
    if current_user.role != "coach": return redirect(url_for("teams"))
    with get_db() as conn:
        team = conn.execute("SELECT coach_id FROM teams WHERE id = ?", (id,)).fetchone()
        if not team or team["coach_id"] != current_user.id: return redirect(url_for("teams"))
        user = conn.execute("SELECT id, role FROM users WHERE email = ?", (request.form.get("email", "").strip().lower(),)).fetchone()
        if not user or user["role"] != "athlete":
            flash("Спортсмен не найден."); return redirect(url_for("team_detail", id=id))
        profile = conn.execute("SELECT id FROM athlete_profiles WHERE user_id = ?", (user["id"],)).fetchone()
        if not conn.execute("SELECT 1 FROM team_members WHERE team_id=? AND athlete_profile_id=?", (id, profile["id"])).fetchone():
            conn.execute("INSERT INTO team_members (team_id, athlete_profile_id) VALUES (?, ?)", (id, profile["id"]))
            conn.commit(); flash("Спортсмен добавлен!")
    return redirect(url_for("team_detail", id=id))

@app.route("/teams/<int:id>/remove/<int:athlete_id>", methods=["POST"])
@login_required
def remove_from_team(id, athlete_id):
    if current_user.role == "coach":
        with get_db() as conn:
            conn.execute("DELETE FROM team_members WHERE team_id=? AND athlete_profile_id=? AND team_id IN (SELECT id FROM teams WHERE coach_id=?)", (id, athlete_id, current_user.id))
            conn.commit()
    return redirect(url_for("team_detail", id=id))

@app.route("/teams/<int:id>/delete", methods=["POST"])
@login_required
def delete_team(id):
    if current_user.role == "coach":
        with get_db() as conn:
            conn.execute("DELETE FROM teams WHERE id = ? AND coach_id = ?", (id, current_user.id))
            conn.commit(); flash("Команда удалена.")
    return redirect(url_for("teams"))

@app.route("/athlete/<int:id>")
@login_required
def athlete_profile(id):
    if current_user.role != "coach": return redirect(url_for("dashboard"))
    with get_db() as conn:
        athlete = conn.execute("SELECT a.*, u.email FROM athlete_profiles a JOIN users u ON a.user_id = u.id WHERE a.id = ?", (id,)).fetchone()
        if not athlete: return redirect(url_for("teams"))
        is_my = conn.execute("SELECT 1 FROM team_members tm JOIN teams t ON tm.team_id = t.id WHERE tm.athlete_profile_id = ? AND t.coach_id = ?", (id, current_user.id)).fetchone()
        if not is_my:
            flash("Этот спортсмен не в вашей команде.")
            return redirect(url_for("teams"))
        
        workouts = conn.execute("SELECT * FROM workouts WHERE athlete_profile_id = ? ORDER BY date DESC", (id,)).fetchall()
        goal = conn.execute("SELECT * FROM goals WHERE athlete_profile_id = ?", (id,)).fetchone()
        total_km = sum(w["distance_km"] for w in workouts)
        total_min = sum(w["duration_min"] for w in workouts)
        
        # Столбчатая диаграмма для профиля спортсмена
        today = datetime.now().date()
        monday = today - timedelta(days=today.weekday())
        sunday = monday + timedelta(days=6)
        chart_values = [0.0] * 7
        
        rows = conn.execute("SELECT date, distance_km FROM workouts WHERE athlete_profile_id = ? AND date >= ? AND date <= ?",
                            (id, monday.strftime("%Y-%m-%d"), sunday.strftime("%Y-%m-%d"))).fetchall()
        for r in rows:
            d_idx = (datetime.strptime(r["date"], "%Y-%m-%d").date() - monday).days
            if 0 <= d_idx < 7:
                chart_values[d_idx] += r["distance_km"]

    chart_values = [round(v, 1) for v in chart_values]
    chart_labels = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]

    return render_template("athlete_profile.html", athlete=athlete, workouts=workouts, goal=goal, 
                           total_km=round(total_km, 1), total_min=round(total_min),
                           chart_labels=chart_labels, chart_values=chart_values)

@app.route("/workouts")
@login_required
def workouts():
    with get_db() as conn:
        if current_user.role == "athlete":
            profile = conn.execute("SELECT id FROM athlete_profiles WHERE user_id = ?", (current_user.id,)).fetchone()
            rows = conn.execute("SELECT w.*, a.last_name, a.first_name, a.photo FROM workouts w JOIN athlete_profiles a ON w.athlete_profile_id = a.id WHERE w.athlete_profile_id = ? ORDER BY w.date DESC", (profile["id"],)).fetchall()
        else:
            rows = conn.execute("SELECT w.*, a.last_name, a.first_name, a.photo FROM workouts w JOIN athlete_profiles a ON w.athlete_profile_id = a.id ORDER BY w.date DESC").fetchall()
    return render_template("workouts.html", workouts=rows)

@app.route("/workouts/add", methods=["GET", "POST"])
@login_required
def add_workout():
    if current_user.role != "athlete": return redirect(url_for("workouts"))
    with get_db() as conn:
        profile = conn.execute("SELECT id FROM athlete_profiles WHERE user_id = ?", (current_user.id,)).fetchone()
    if request.method == "POST":
        try:
            distance = float(request.form.get("distance_km", "0").replace(",", "."))
            duration = float(request.form.get("duration_min", "0").replace(",", "."))
        except ValueError:
            flash("Неверный формат чисел.")
            return render_template("workout_form.html", workout=None, sports=SPORTS, types_data=WORKOUT_TYPES_BY_SPORT, action="add")
        sport = request.form.get("sport", "")
        workout_type = request.form.get("workout_type", "")
        with get_db() as conn:
            conn.execute("INSERT INTO workouts (athlete_profile_id, date, sport, style, comment, distance_km, duration_min) VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (profile["id"], request.form.get("date"), sport, workout_type, request.form.get("comment", "").strip(), distance, duration))
            conn.commit()
        flash("Тренировка добавлена!"); return redirect(url_for("workouts"))
    return render_template("workout_form.html", workout=None, sports=SPORTS, types_data=WORKOUT_TYPES_BY_SPORT, action="add")

@app.route("/workouts/<int:id>/edit", methods=["GET", "POST"])
@login_required
def edit_workout(id):
    with get_db() as conn:
        workout = conn.execute("SELECT * FROM workouts WHERE id = ?", (id,)).fetchone()
        if not workout: return "Не найдено", 404
        if current_user.role == "athlete":
            profile = conn.execute("SELECT id FROM athlete_profiles WHERE user_id = ?", (current_user.id,)).fetchone()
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
            conn.execute("UPDATE workouts SET date=?, sport=?, style=?, comment=?, distance_km=?, duration_min=? WHERE id=?",
                         (request.form.get("date"), sport, workout_type, request.form.get("comment", "").strip(), distance, duration, id))
            conn.commit(); flash("Обновлено!"); return redirect(url_for("workouts"))
    return render_template("workout_form.html", workout=workout, sports=SPORTS, types_data=WORKOUT_TYPES_BY_SPORT, action="edit")

@app.route("/workouts/<int:id>/delete", methods=["POST"])
@login_required
def delete_workout(id):
    if current_user.role == "athlete":
        with get_db() as conn:
            profile = conn.execute("SELECT id FROM athlete_profiles WHERE user_id = ?", (current_user.id,)).fetchone()
            conn.execute("DELETE FROM workouts WHERE id = ? AND athlete_profile_id = ?", (id, profile["id"]))
            conn.commit(); flash("Удалено.")
    return redirect(url_for("workouts"))

@app.route("/workouts/<int:id>/review", methods=["POST"])
@login_required
def review_workout(id):
    if current_user.role == "coach":
        with get_db() as conn:
            conn.execute("UPDATE workouts SET coach_comment=? WHERE id=?", (request.form.get("coach_comment", "").strip(), id))
            conn.commit(); flash("Комментарий сохранён!")
    return redirect(request.referrer or url_for("workouts"))

@app.route("/stats")
@login_required
def stats():
    with get_db() as conn:
        if current_user.role == "athlete":
            profile = conn.execute("SELECT id FROM athlete_profiles WHERE user_id = ?", (current_user.id,)).fetchone()
            rows = conn.execute("SELECT * FROM workouts WHERE athlete_profile_id = ?", (profile["id"],)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM workouts").fetchall()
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

@app.route("/export/csv")
@login_required
def export_csv():
    athlete_id = request.args.get("athlete_id", type=int)
    
    with get_db() as conn:
        if current_user.role == "athlete":
            profile = conn.execute("SELECT id, last_name FROM athlete_profiles WHERE user_id=?", (current_user.id,)).fetchone()
            athlete_id = profile["id"]
            filename = f"workouts_{profile['last_name']}.csv"
            query = "SELECT w.*, a.last_name, a.first_name FROM workouts w JOIN athlete_profiles a ON w.athlete_profile_id = a.id WHERE w.athlete_profile_id = ? ORDER BY w.date DESC"
            params = [athlete_id]
        else:
            if athlete_id:
                profile = conn.execute("SELECT last_name FROM athlete_profiles WHERE id=?", (athlete_id,)).fetchone()
                filename = f"workouts_{profile['last_name']}.csv" if profile else "workouts.csv"
            else:
                filename = "workouts_my_team.csv"
            
            query = """SELECT w.*, a.last_name, a.first_name FROM workouts w 
                       JOIN athlete_profiles a ON w.athlete_profile_id = a.id 
                       JOIN team_members tm ON a.id = tm.athlete_profile_id 
                       JOIN teams t ON tm.team_id = t.id 
                       WHERE t.coach_id = ?"""
            params = [current_user.id]
            if athlete_id:
                query += " AND a.id = ?"
                params.append(athlete_id)
            query += " ORDER BY w.date DESC"
        
        rows = conn.execute(query, params).fetchall()

    si = io.StringIO()
    cw = csv.writer(si, delimiter=';')
    cw.writerow(['Дата', 'Спортсмен', 'Вид спорта', 'Тренировка', 'Км', 'Мин', 'Комментарий', 'Оценка тренера'])
    for r in rows:
        cw.writerow([r['date'], f"{r['last_name']} {r['first_name']}", r['sport'], r['style'], r['distance_km'], r['duration_min'], r['comment'], r['coach_comment']])

    return Response(
        si.getvalue().encode('utf-8-sig'),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

# Создаем базу данных при запуске на сервере

def ensure_schema():
    with get_db() as conn:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(workouts)")}
        if "sport" not in cols:
            try: conn.execute("ALTER TABLE workouts ADD COLUMN sport TEXT DEFAULT ''")
            except sqlite3.OperationalError: pass
        if "coach_comment" not in cols:
            try: conn.execute("ALTER TABLE workouts ADD COLUMN coach_comment TEXT DEFAULT ''")
            except sqlite3.OperationalError: pass
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(athlete_profiles)")}
        for c in ["middle_name", "birth_date", "specialization", "photo"]:
            if c not in cols:
                try: conn.execute(f"ALTER TABLE athlete_profiles ADD COLUMN {c} TEXT DEFAULT ''")
                except sqlite3.OperationalError: pass
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
        for c in ["last_name", "first_name", "middle_name", "birth_date", "photo"]:
            if c not in cols:
                try: conn.execute(f"ALTER TABLE users ADD COLUMN {c} TEXT DEFAULT ''")
                except sqlite3.OperationalError: pass
        conn.commit()

with app.app_context():
    init_db()
    ensure_schema()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=True)
