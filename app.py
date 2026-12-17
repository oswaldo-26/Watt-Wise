from flask import Flask, render_template, request, redirect, url_for, flash, send_file, jsonify, session, g, abort
from pathlib import Path
from datetime import date, datetime
import click, math, re, secrets
import sqlite3, csv, io, os
import json, time, urllib.request, urllib.error
from collections import defaultdict, deque
from contextlib import contextmanager
from urllib.parse import quote, unquote, urlsplit
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get('WATTWISE_DB', BASE_DIR / 'wattwise.db'))
app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY') or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=os.environ.get('WATTWISE_COOKIE_SECURE', '').lower() in {'1', 'true', 'yes'},
)

DEMO_USERNAME = 'demo'
DEMO_PASSWORD = 'demo123456789'
# Estimates use a 30-day month (as before) and a 365-day year.
DAYS_PER_MONTH = 30
DAYS_PER_YEAR = 365


def ensure_demo_account(db):
    user = db.execute(
        'SELECT id, password_hash FROM users WHERE username=?', (DEMO_USERNAME,)
    ).fetchone()
    if user is None:
        user_id = create_account(
            db,
            DEMO_USERNAME,
            generate_password_hash(DEMO_PASSWORD),
        )
    else:
        user_id = user['id']
        db.execute(
            'UPDATE users SET password_hash=? WHERE id=?',
            (generate_password_hash(DEMO_PASSWORD), user_id),
        )

    ensure_default_rate(db, user_id)

    if db.execute(
        'SELECT 1 FROM appliances WHERE user_id=? LIMIT 1', (user_id,)
    ).fetchone() is None:
        db.executemany(
            'INSERT INTO appliances(user_id,name,wattage,hours_per_day,quantity,category) '
            'VALUES(?,?,?,?,?,?)',
            [
                (user_id, 'Split-type air conditioner', 900, 6.0, 1, 'Cooling'),
                (user_id, 'Two-door refrigerator', 120, 24.0, 1, 'Kitchen'),
                (user_id, 'Electric fan', 55, 10.0, 2, 'Cooling'),
                (user_id, 'Rice cooker', 700, 1.2, 1, 'Kitchen'),
                (user_id, 'LED lights', 9, 5.0, 6, 'Lighting'),
                (user_id, 'LED television', 80, 4.0, 1, 'Entertainment'),
                (user_id, 'Laptop', 65, 5.0, 1, 'Electronics'),
                (user_id, 'Washing machine', 500, 0.22, 1, 'Laundry'),
            ],
        )

    if db.execute(
        'SELECT 1 FROM meter_readings WHERE user_id=? LIMIT 1', (user_id,)
    ).fetchone() is None:
        db.executemany(
            'INSERT INTO meter_readings(user_id,reading_date,reading_kwh,note) '
            'VALUES(?,?,?,?)',
            [
                (user_id, '2026-10-01', 8450.0, 'Demo opening meter reading'),
                (user_id, '2026-10-31', 8742.5, 'Demo end-of-October reading'),
                (user_id, '2026-11-30', 9048.0, 'Demo end-of-November reading'),
                (user_id, '2026-12-09', 9140.0, 'Demo latest reading'),
            ],
        )

    db.execute(
        'INSERT INTO rates(user_id,effective_date,rate_per_kwh) VALUES(?,?,?) '
        'ON CONFLICT(user_id,effective_date) DO UPDATE SET rate_per_kwh=excluded.rate_per_kwh',
        (user_id, '2026-11-01', 13.2655),
    )
    return user_id


@contextmanager
def db_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def migrate_owned_table(db, table, create_sql, columns):
    existing = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if existing is None:
        db.execute(create_sql)
        return
    table_columns = {
        row['name'] for row in db.execute(f'PRAGMA table_info({table})').fetchall()
    }
    if 'user_id' in table_columns:
        return

    replacement = f'{table}_new'
    db.execute(create_sql.replace(f'CREATE TABLE {table}', f'CREATE TABLE {replacement}', 1))
    selected_columns = ', '.join(
        'NULL' if column == 'user_id' else column for column in columns
    )
    column_list = ', '.join(columns)
    db.execute(
        f'INSERT INTO {replacement} ({column_list}) '
        f'SELECT {selected_columns} FROM {table}'
    )
    db.execute(f'DROP TABLE {table}')
    db.execute(f'ALTER TABLE {replacement} RENAME TO {table}')


def ensure_default_rate(db, user_id):
    count = db.execute('SELECT COUNT(*) FROM rates WHERE user_id=?', (user_id,)).fetchone()[0]
    if count == 0:
        db.execute(
            'INSERT INTO rates(user_id,effective_date,rate_per_kwh) VALUES(?,?,?)',
            (user_id, date.today().replace(day=1).isoformat(), 13.2655)
        )


def create_account(db, username, password_hash):
    has_existing_accounts = db.execute('SELECT 1 FROM users LIMIT 1').fetchone() is not None
    cursor = db.execute(
        'INSERT INTO users(username,password_hash) VALUES(?,?)',
        (username, password_hash)
    )
    user_id = cursor.lastrowid
    if not has_existing_accounts:
        for table in ('appliances', 'meter_readings', 'rates'):
            db.execute(f'UPDATE {table} SET user_id=? WHERE user_id IS NULL', (user_id,))
    ensure_default_rate(db, user_id)
    return user_id


def init_db():
    with db_conn() as db:
        db.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        migrate_owned_table(db, 'appliances', '''
            CREATE TABLE appliances (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                wattage REAL NOT NULL CHECK(wattage > 0),
                hours_per_day REAL NOT NULL CHECK(hours_per_day >= 0 AND hours_per_day <= 24),
                quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity > 0),
                category TEXT NOT NULL DEFAULT 'Other',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        ''', ('id', 'user_id', 'name', 'wattage', 'hours_per_day', 'quantity', 'category', 'created_at'))
        migrate_owned_table(db, 'meter_readings', '''
            CREATE TABLE meter_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                reading_date TEXT NOT NULL,
                reading_kwh REAL NOT NULL CHECK(reading_kwh >= 0),
                note TEXT DEFAULT '',
                UNIQUE(user_id, reading_date)
            )
        ''', ('id', 'user_id', 'reading_date', 'reading_kwh', 'note'))
        migrate_owned_table(db, 'rates', '''
            CREATE TABLE rates (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
                effective_date TEXT NOT NULL,
                rate_per_kwh REAL NOT NULL CHECK(rate_per_kwh >= 0),
                UNIQUE(user_id, effective_date)
            )
        ''', ('id', 'user_id', 'effective_date', 'rate_per_kwh'))
        db.execute('''
            CREATE TABLE IF NOT EXISTS planner_settings (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                monthly_savings_goal REAL NOT NULL CHECK(monthly_savings_goal > 0),
                selected_appliance_ids TEXT NOT NULL DEFAULT '[]',
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        first_user = db.execute('SELECT id FROM users ORDER BY id LIMIT 1').fetchone()
        if first_user:
            for table in ('appliances', 'meter_readings', 'rates'):
                db.execute(
                    f'UPDATE {table} SET user_id=? WHERE user_id IS NULL',
                    (first_user['id'],)
                )


def api_error(message, status):
    return jsonify(error=message), status


def api_record(row):
    return {key: row[key] for key in row.keys() if key != 'user_id'}


def api_object():
    if not request.is_json:
        return None, api_error('Content-Type must be application/json.', 400)
    payload = request.get_json()
    if not isinstance(payload, dict):
        return None, api_error('The JSON body must be an object.', 400)
    return payload, None


def api_number(payload, field, label, minimum=None, maximum=None):
    value = payload.get(field)
    if type(value) not in (int, float):
        return None, f'{label} must be a number.'
    try:
        number = float(value)
    except (OverflowError, ValueError):
        return None, f'{label} must be a finite number.'
    if not math.isfinite(number):
        return None, f'{label} must be a finite number.'
    if minimum is not None and number < minimum:
        return None, f'{label} must be at least {minimum}.'
    if maximum is not None and number > maximum:
        return None, f'{label} must be no more than {maximum}.'
    return number, None


def api_date(payload, field, label):
    value = payload.get(field)
    if not isinstance(value, str):
        return None, f'{label} must be a valid date in YYYY-MM-DD format.'
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None, f'{label} must be a valid date in YYYY-MM-DD format.'
    if parsed.isoformat() != value:
        return None, f'{label} must be a valid date in YYYY-MM-DD format.'
    return value, None


def validate_appliance_payload(payload):
    for field in ('name', 'wattage', 'hours_per_day', 'quantity'):
        if field not in payload:
            return None, f'{field} is required.'

    name = payload['name']
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
        return None, 'Name must contain 1 to 80 characters.'
    wattage, error = api_number(payload, 'wattage', 'Wattage', minimum=0)
    if error or wattage == 0:
        return None, error or 'Wattage must be greater than 0.'
    hours, error = api_number(payload, 'hours_per_day', 'Hours per day', minimum=0, maximum=24)
    if error:
        return None, error
    quantity = payload['quantity']
    if type(quantity) is not int or quantity < 1:
        return None, 'Quantity must be a positive integer.'

    category = payload.get('category', 'Other')
    if not isinstance(category, str) or len(category.strip()) > 40:
        return None, 'Category must contain no more than 40 characters.'
    return {
        'name': name.strip(),
        'wattage': wattage,
        'hours_per_day': hours,
        'quantity': quantity,
        'category': category.strip() or 'Other',
    }, None


def validate_reading_payload(payload):
    reading_date, error = api_date(payload, 'reading_date', 'Reading date')
    if error:
        return None, error
    if 'reading_kwh' not in payload:
        return None, 'reading_kwh is required.'
    reading_kwh, error = api_number(payload, 'reading_kwh', 'Reading kWh', minimum=0)
    if error:
        return None, error
    note = payload.get('note', '')
    if not isinstance(note, str) or len(note.strip()) > 120:
        return None, 'Note must contain no more than 120 characters.'
    return {'reading_date': reading_date, 'reading_kwh': reading_kwh, 'note': note.strip()}, None


def validate_rate_payload(payload):
    effective_date, error = api_date(payload, 'effective_date', 'Effective date')
    if error:
        return None, error
    if 'rate_per_kwh' not in payload:
        return None, 'rate_per_kwh is required.'
    rate, error = api_number(payload, 'rate_per_kwh', 'Rate per kWh', minimum=0)
    if error:
        return None, error
    return {'effective_date': effective_date, 'rate_per_kwh': rate}, None


def reading_order_error(db, user_id, reading_date, reading_kwh, exclude_id=None):
    previous = db.execute(
        'SELECT reading_kwh FROM meter_readings WHERE user_id=? AND reading_date < ? '
        'AND (? IS NULL OR id<>?) '
        'ORDER BY reading_date DESC LIMIT 1',
        (user_id, reading_date, exclude_id, exclude_id)
    ).fetchone()
    following = db.execute(
        'SELECT reading_kwh FROM meter_readings WHERE user_id=? AND reading_date > ? '
        'AND (? IS NULL OR id<>?) '
        'ORDER BY reading_date ASC LIMIT 1',
        (user_id, reading_date, exclude_id, exclude_id)
    ).fetchone()
    if previous and reading_kwh < float(previous['reading_kwh']):
        return 'Reading must not be lower than the previous reading.'
    if following and reading_kwh > float(following['reading_kwh']):
        return 'Reading must not be higher than the next reading.'
    return None


@app.errorhandler(HTTPException)
def handle_http_exception(error):
    if request.path.startswith('/api'):
        return api_error(error.description, error.code)
    return error


def csrf_token():
    token = session.get('_csrf_token')
    if not token:
        token = secrets.token_urlsafe(32)
        session['_csrf_token'] = token
    return token


def valid_csrf_token():
    expected = session.get('_csrf_token')
    provided = request.form.get('csrf_token') or request.headers.get('X-CSRF-Token')
    return bool(expected and provided and secrets.compare_digest(expected, provided))


def safe_next_url(target):
    if not target:
        return url_for('index')
    decoded_target = unquote(target)
    parsed = urlsplit(decoded_target)
    if parsed.scheme or parsed.netloc or not target.startswith('/') or decoded_target.startswith('//') or '\\' in decoded_target:
        return url_for('index')
    return target


@app.before_request
def enforce_authentication_and_csrf():
    g.current_user = None
    if request.endpoint in {'static', 'health', 'ui_before_after', 'architecture_page'}:
        return

    if request.endpoint in {'login', 'register'}:
        if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'} and not valid_csrf_token():
            abort(403, description='The form expired or its security token was invalid. Please try again.')
        return

    user_id = session.get('user_id')
    if user_id is not None:
        with db_conn() as db:
            g.current_user = db.execute(
                'SELECT id, username FROM users WHERE id=?', (user_id,)
            ).fetchone()
        if g.current_user is None:
            session.clear()

    if g.current_user is None:
        if request.path == '/api' or request.path.startswith('/api/'):
            return api_error('Authentication required.', 401)
        return redirect(url_for('login', next=request.full_path if request.query_string else request.path))

    if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'} and not valid_csrf_token():
        abort(403, description='The form expired or its security token was invalid. Please try again.')


@app.route('/login', methods=['GET', 'POST'])
def login():
    next_url = safe_next_url(request.values.get('next'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip().lower()
        password = request.form.get('password', '')
        with db_conn() as db:
            if username == DEMO_USERNAME and password == DEMO_PASSWORD:
                user_id = ensure_demo_account(db)
                user = db.execute(
                    'SELECT id, username, password_hash FROM users WHERE id=?',
                    (user_id,),
                ).fetchone()
            else:
                user = db.execute(
                    'SELECT id, username, password_hash FROM users WHERE username=?',
                    (username,)
                ).fetchone()
        if user and len(password) <= 128 and check_password_hash(user['password_hash'], password):
            session.clear()
            session['user_id'] = user['id']
            session['_csrf_token'] = secrets.token_urlsafe(32)
            return redirect(next_url)
        flash('Invalid username or password.', 'error')
        return render_template(
            'login.html',
            next_url=next_url,
            demo_username=DEMO_USERNAME,
            demo_password=DEMO_PASSWORD,
        ), 401
    return render_template(
        'login.html',
        next_url=next_url,
        demo_username=DEMO_USERNAME,
        demo_password=DEMO_PASSWORD,
    )


@app.route('/ui-before-after')
def ui_before_after():
    return render_template('ui_before_after.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if session.get('user_id') is not None:
        return redirect(url_for('index'))
    if request.method == 'GET':
        return render_template('register.html')

    try:
        username = validated_username(request.form.get('username', ''))
    except click.ClickException as error:
        flash(error.message, 'error')
        return render_template('register.html'), 400

    password = request.form.get('password', '')
    confirmation = request.form.get('confirm_password', '')
    if not 12 <= len(password) <= 128:
        flash('Password must be between 12 and 128 characters.', 'error')
        return render_template('register.html'), 400
    if password != confirmation:
        flash('Passwords do not match.', 'error')
        return render_template('register.html'), 400

    try:
        with db_conn() as db:
            user_id = create_account(db, username, generate_password_hash(password))
    except sqlite3.IntegrityError:
        flash('That username is already in use.', 'error')
        return render_template('register.html'), 409

    session.clear()
    session['user_id'] = user_id
    session['_csrf_token'] = secrets.token_urlsafe(32)
    flash('Your account is ready.', 'success')
    return redirect(url_for('index'))


@app.post('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))


def current_rate(db, user_id, on_date=None):
    on_date = on_date or date.today().isoformat()
    row = db.execute(
        'SELECT rate_per_kwh FROM rates WHERE user_id=? AND effective_date <= ? '
        'ORDER BY effective_date DESC LIMIT 1',
        (user_id, on_date)
    ).fetchone()
    if row:
        return float(row['rate_per_kwh'])
    row = db.execute(
        'SELECT rate_per_kwh FROM rates WHERE user_id=? ORDER BY effective_date ASC LIMIT 1',
        (user_id,)
    ).fetchone()
    return float(row['rate_per_kwh']) if row else 0.0


def appliance_estimate(db, user_id):
    row = db.execute(
        'SELECT COALESCE(SUM(wattage * hours_per_day * quantity * 30 / 1000.0), 0) AS kwh '
        'FROM appliances WHERE user_id=?',
        (user_id,)
    ).fetchone()
    return round(float(row['kwh']), 2)


def meter_periods(db, user_id):
    rows = db.execute(
        'SELECT * FROM meter_readings WHERE user_id=? ORDER BY reading_date ASC',
        (user_id,)
    ).fetchall()
    periods = []
    for previous, current in zip(rows, rows[1:]):
        delta = float(current['reading_kwh']) - float(previous['reading_kwh'])
        if delta >= 0:
            periods.append({
                'start': previous['reading_date'],
                'end': current['reading_date'],
                'start_kwh': float(previous['reading_kwh']),
                'end_kwh': float(current['reading_kwh']),
                'kwh': round(delta, 2),
                'days': (date.fromisoformat(current['reading_date']) - date.fromisoformat(previous['reading_date'])).days,
            })
    return periods


def dashboard_data(db, user_id):
    appliances = db.execute(
        'SELECT * FROM appliances WHERE user_id=? ORDER BY name COLLATE NOCASE',
        (user_id,)
    ).fetchall()
    periods = meter_periods(db, user_id)
    estimated_kwh = appliance_estimate(db, user_id)
    latest_period = periods[-1] if periods else None
    # Normalize the latest meter interval to a 30-day equivalent for a monthly estimate.
    if latest_period:
        monthly_kwh = latest_period['kwh'] * 30 / latest_period['days'] if latest_period['days'] > 0 else latest_period['kwh']
    else:
        monthly_kwh = estimated_kwh
    monthly_kwh = round(monthly_kwh, 2)
    rate = current_rate(db, user_id)
    monthly_cost = monthly_kwh * rate
    total_watts = sum(float(a['wattage']) * int(a['quantity']) for a in appliances)
    top = sorted(appliances, key=lambda a: float(a['wattage']) * float(a['hours_per_day']) * int(a['quantity']), reverse=True)[:3]
    suggestions = []
    for a in top:
        daily = float(a['wattage']) * float(a['hours_per_day']) * int(a['quantity']) / 1000
        if daily > 0:
            reduction_hours = min(1.0, float(a['hours_per_day']))
            daily_saving_kwh = float(a['wattage']) * int(a['quantity']) * reduction_hours / 1000
            hours_label = 'hour' if reduction_hours == 1 else 'hours'
            suggestions.append({
                'appliance_id': int(a['id']),
                'name': a['name'],
                'detail': f"Uses about {daily:.2f} kWh per day. Try reducing usage by up to {reduction_hours:g} {hours_label} daily when practical.",
                'saving': round(daily_saving_kwh * DAYS_PER_MONTH * rate, 2),
                'daily_saving_kwh': round(daily_saving_kwh, 2),
                'reduction_hours': reduction_hours,
            })
    return appliances, periods, estimated_kwh, latest_period, monthly_kwh, rate, monthly_cost, total_watts, suggestions


def daily_appliance_kwh(appliance):
    """kWh per day: watts x hours per day x quantity / 1,000."""
    return (
        float(appliance['wattage']) * float(appliance['hours_per_day'])
        * int(appliance['quantity']) / 1000
    )


def appliance_usage_data(appliances):
    usage = [
        {
            'name': appliance['name'],
            'category': appliance['category'],
            'wattage': appliance['wattage'],
            'hours_per_day': appliance['hours_per_day'],
            'quantity': appliance['quantity'],
            'daily_kwh': round(daily_appliance_kwh(appliance), 2),
            'monthly_kwh': round(daily_appliance_kwh(appliance) * DAYS_PER_MONTH, 2),
            'annual_kwh': round(daily_appliance_kwh(appliance) * DAYS_PER_YEAR, 2),
        }
        for appliance in appliances
    ]
    usage.sort(key=lambda item: (-item['monthly_kwh'], item['name'].casefold()))
    max_appliance_kwh = max((item['monthly_kwh'] for item in usage), default=0)
    for item in usage:
        item['share'] = item['monthly_kwh'] / max_appliance_kwh * 100 if max_appliance_kwh else 0
    return usage


def meter_usage_report_data(periods):
    daily_report = []
    annual_totals = {}
    for period in periods:
        daily_report.append({
            **period,
            'daily_kwh': round(period['kwh'] / period['days'], 2),
        })
        year = period['end'][:4]
        annual = annual_totals.setdefault(year, {'year': year, 'kwh': 0, 'intervals': 0})
        annual['kwh'] += period['kwh']
        annual['intervals'] += 1

    daily_report.reverse()
    annual_report = [
        {**annual, 'kwh': round(annual['kwh'], 2)}
        for annual in sorted(annual_totals.values(), key=lambda item: item['year'], reverse=True)
    ]
    return daily_report, annual_report


def monthly_chart_data(periods, appliance_usage):
    monthly = {}
    for period in periods:
        key = period['end'][:7]
        month = monthly.setdefault(key, {'kwh': 0, 'intervals': []})
        month['kwh'] += period['kwh']
        month['intervals'].append({
            'start': period['start'],
            'start_kwh': period['start_kwh'],
            'end': period['end'],
            'end_kwh': period['end_kwh'],
            'kwh': period['kwh'],
        })

    labels = sorted(monthly)[-12:]
    values = [round(monthly[label]['kwh'], 2) for label in labels]
    top_appliances = [
        {'name': item['name'], 'monthly_kwh': item['monthly_kwh']}
        for item in appliance_usage
        if item['monthly_kwh'] > 0
    ][:3]
    max_monthly_kwh = max(values, default=0)
    if max_monthly_kwh:
        raw_tick_step = max_monthly_kwh / 8
        tick_magnitude = 10 ** math.floor(math.log10(raw_tick_step))
        tick_step = next(
            factor * tick_magnitude
            for factor in (1, 2, 5, 10)
            if factor * tick_magnitude >= raw_tick_step
        )
        axis_max = (math.ceil(max_monthly_kwh / tick_step) + 1) * tick_step
    else:
        tick_step = 50
        axis_max = 50
    chart_ticks = []
    for index in range(int(round(axis_max / tick_step)) + 1):
        tick = round(index * tick_step, 8)
        chart_ticks.append({
            'label': f'{tick:,.0f}' if tick_step >= 1 else f'{tick:g}',
            'position': tick / axis_max * 100,
        })

    month_details = []
    for label, value in zip(labels, values):
        month_date = date.fromisoformat(f'{label}-01')
        month_details.append({
            'key': label,
            'label': month_date.strftime('%B %Y'),
            'short_label': month_date.strftime('%b %y'),
            'kwh': value,
            'bar_height': value / axis_max * 100 if axis_max else 0,
            'intervals': monthly[label]['intervals'],
            'top_appliances': top_appliances,
        })
    return {
        'labels': labels,
        'values': values,
        'chart_rows': list(zip(labels, values)),
        'month_details': month_details,
        'chart_ticks': chart_ticks,
    }


@app.route('/')
def index():
    user_id = g.current_user['id']
    with db_conn() as db:
        appliances, periods, estimated_kwh, latest_period, monthly_kwh, rate, monthly_cost, total_watts, suggestions = dashboard_data(db, user_id)
        readings = db.execute(
            'SELECT * FROM meter_readings WHERE user_id=? ORDER BY reading_date DESC LIMIT 5',
            (user_id,)
        ).fetchall()
        rates = db.execute(
            'SELECT * FROM rates WHERE user_id=? ORDER BY effective_date DESC LIMIT 4',
            (user_id,)
        ).fetchall()
    chart_data = monthly_chart_data(periods, appliance_usage_data(appliances))
    return render_template('dashboard.html', appliances=appliances, periods=periods, estimated_kwh=estimated_kwh, monthly_kwh=monthly_kwh,
        latest_period=latest_period, rate=rate, monthly_cost=monthly_cost, total_watts=total_watts,
        suggestions=suggestions, readings=readings, rates=rates, **chart_data)


@app.get('/weather')
def weather_page():
    user_id = g.current_user['id']
    with db_conn() as db:
        cooling_appliances = [
            dict(row) for row in db.execute(
                'SELECT name,wattage,hours_per_day,quantity FROM appliances '
                'WHERE user_id=? AND category=? ORDER BY name COLLATE NOCASE',
                (user_id, 'Cooling')
            ).fetchall()
        ]
        rate = current_rate(db, user_id)
    return render_template(
        'weather.html',
        cooling_appliances=cooling_appliances,
        rate=rate,
    )


# ---------------------------------------------------------------------------
# Energy planner: an AI assistant powered by the Google Gemini API.
# The API key stays on the server (GEMINI_API_KEY); the browser never sees it.
# ---------------------------------------------------------------------------
GEMINI_API_URL = 'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
# Flash-Lite answers in a few seconds; the bigger Flash models can take over a minute on the free tier.
GEMINI_DEFAULT_MODEL = 'gemini-3.5-flash-lite'
# Tried in order when the chosen model is overloaded, rate-limited or too slow.
GEMINI_FALLBACK_MODELS = ('gemini-3.1-flash-lite',)
GEMINI_TIMEOUT = 25               # seconds to wait for one model before trying the next
ASSISTANT_MAX_MESSAGE = 1000      # characters per question
ASSISTANT_MAX_HISTORY = 10        # earlier messages sent back for context
ASSISTANT_RATE_LIMIT = (20, 600)  # at most 20 questions per 10 minutes per account
_assistant_requests = defaultdict(deque)

ASSISTANT_INSTRUCTIONS = """You are the WattWise Energy Planner, a friendly assistant inside a household electricity tracker used in the Philippines.
Help the household plan and reduce their electricity use and bill.
- Base every answer on the HOUSEHOLD DATA below. Do not invent appliances, readings or rates that are not listed; if data is missing, say what to add in WattWise (Appliances, Meter readings or Electricity rates).
- WattWise only stores appliances, meter readings and electricity rates. For anything else (household size, budget, schedule), ask the user in the chat; never tell them to add it in WattWise.
- Money is in Philippine pesos (PHP / ₱). Show short calculations, e.g. 0.9 kW x 1 h x 30 days x rate.
- Prefer practical, actionable plans: daily schedules, which appliances to cut first, budget targets, step-by-step lists.
- All figures are estimates. They exclude taxes, fixed charges and other bill items; never promise exact savings.
- If a question is not about household electricity or energy use, politely steer back to energy planning.
- Keep answers concise: short paragraphs or bullet lists, about 200 words unless the user asks for a detailed plan."""


class AssistantError(Exception):
    def __init__(self, message, status=502, retryable=False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable  # True when another model may still answer


def gemini_settings():
    api_key = os.environ.get('GEMINI_API_KEY', '').strip()
    model = os.environ.get('GEMINI_MODEL', '').strip() or GEMINI_DEFAULT_MODEL
    return api_key, model


def assistant_household_context(db, user_id):
    """A plain-text summary of the account's data for the assistant. No username or password."""
    appliances, periods, estimated_kwh, latest_period, monthly_kwh, rate, monthly_cost, total_watts, suggestions = dashboard_data(db, user_id)
    daily_cost = monthly_cost / DAYS_PER_MONTH
    lines = [
        f'Today: {date.today().isoformat()}',
        f'Electricity rate: PHP {rate:.4f} per kWh',
        f"Estimated monthly usage: {monthly_kwh:.2f} kWh ({'30-day equivalent from the latest meter interval' if latest_period else 'appliance-based estimate'})",
        f'Estimated bill: PHP {monthly_cost:,.2f} per month (about PHP {daily_cost:,.2f} per day, PHP {daily_cost * DAYS_PER_YEAR:,.2f} per year)',
        f'Appliance-based estimate: {estimated_kwh:.2f} kWh per month',
        '',
        'Appliances (name | category | watts | hours per day | quantity | kWh per day | kWh per month | PHP per month):',
    ]
    usage = appliance_usage_data(appliances)
    if usage:
        for item in usage:
            lines.append(
                f"- {item['name']} | {item['category']} | {item['wattage']:.1f} W | {item['hours_per_day']:.2f} h | "
                f"{item['quantity']} | {item['daily_kwh']:.2f} | {item['monthly_kwh']:.2f} | {item['monthly_kwh'] * rate:,.2f}"
            )
    else:
        lines.append('- none registered yet')
    lines += ['', 'Recent meter intervals (start to end | days | kWh):']
    if periods:
        lines += [f"- {p['start']} to {p['end']} | {p['days']} | {p['kwh']:.2f}" for p in periods[-6:]]
    else:
        lines.append('- fewer than two meter readings recorded')
    return '\n'.join(lines)


def ask_gemini(api_key, model, system_text, contents):
    """Send one request to Gemini's generateContent endpoint and return the reply text."""
    body = json.dumps({
        'systemInstruction': {'parts': [{'text': system_text}]},
        'contents': contents,
        'generationConfig': {
            'temperature': 0.4,
            'maxOutputTokens': 2048,
            # Low thinking keeps answers fast; the household data already gives the model what it needs.
            'thinkingConfig': {'thinkingLevel': 'low'},
        },
    }).encode('utf-8')
    req = urllib.request.Request(
        GEMINI_API_URL.format(model=quote(model, safe='-._')),
        data=body,
        headers={'Content-Type': 'application/json', 'x-goog-api-key': api_key},
        method='POST',
    )
    try:
        with urllib.request.urlopen(req, timeout=GEMINI_TIMEOUT) as response:
            data = json.load(response)
    except urllib.error.HTTPError as exc:
        app.logger.warning('Gemini API (%s) returned HTTP %s: %s', model, exc.code, exc.read(500).decode('utf-8', 'replace'))
        if exc.code in (429, 500, 503, 504):
            raise AssistantError('Gemini is busy right now. Please try again in a minute.', 503, retryable=True)
        if exc.code == 404:
            raise AssistantError('The Gemini model is not available. Set GEMINI_MODEL to a current model.', 502, retryable=True)
        raise AssistantError('The energy planner could not answer right now. Please try again later.')
    except TimeoutError as exc:
        app.logger.warning('Gemini API (%s) timed out: %s', model, exc)
        raise AssistantError('Gemini is taking too long to answer. Please try again in a minute.', 504, retryable=True)
    except (urllib.error.URLError, ValueError) as exc:
        app.logger.warning('Gemini API (%s) request failed: %s', model, exc)
        if isinstance(getattr(exc, 'reason', None), TimeoutError):
            raise AssistantError('Gemini is taking too long to answer. Please try again in a minute.', 504, retryable=True)
        raise AssistantError('The energy planner could not be reached. Check the internet connection and try again.')
    parts = ((data.get('candidates') or [{}])[0].get('content') or {}).get('parts') or []
    text = ''.join(part.get('text', '') for part in parts if not part.get('thought')).strip()
    if not text:
        raise AssistantError('The energy planner did not return an answer. Try asking in a different way.')
    return text


def ask_with_fallback(api_key, model, system_text, contents):
    """Ask the chosen model; if it is busy or too slow, try the fallback models in order."""
    models = [model] + [m for m in GEMINI_FALLBACK_MODELS if m != model]
    for index, name in enumerate(models):
        try:
            return ask_gemini(api_key, name, system_text, contents)
        except AssistantError as exc:
            if not exc.retryable or index == len(models) - 1:
                raise
            app.logger.info('Gemini model %s unavailable, trying %s', name, models[index + 1])


def assistant_rate_limited(user_id):
    limit, window = app.config.get('ASSISTANT_RATE_LIMIT', ASSISTANT_RATE_LIMIT)
    now = time.monotonic()
    recent = _assistant_requests[user_id]
    while recent and now - recent[0] > window:
        recent.popleft()
    if len(recent) >= limit:
        return True
    recent.append(now)
    return False


@app.get('/assistant')
def assistant_page():
    api_key, _ = gemini_settings()
    user_id = g.current_user['id']
    with db_conn() as db:
        *_, monthly_cost, _, suggestions = dashboard_data(db, user_id)
        settings = db.execute(
            'SELECT monthly_savings_goal,selected_appliance_ids FROM planner_settings WHERE user_id=?',
            (user_id,)
        ).fetchone()
    if settings:
        planner_goal = float(settings['monthly_savings_goal'])
        selected_ids = set(json.loads(settings['selected_appliance_ids']))
    else:
        planner_goal = round(max(monthly_cost * 0.1, 1.0), 2)
        selected_ids = set()
    requested_action = request.args.get('action', type=int)
    suggestion_ids = {suggestion['appliance_id'] for suggestion in suggestions}
    if requested_action in suggestion_ids:
        selected_ids.add(requested_action)
    planner_actions = [
        {**suggestion, 'selected': suggestion['appliance_id'] in selected_ids}
        for suggestion in suggestions
    ]
    planned_savings = sum(
        action['saving'] for action in planner_actions if action['selected']
    )
    goal_coverage = round(planned_savings / planner_goal * 100) if planner_goal else 0
    return render_template(
        'assistant.html',
        assistant_enabled=bool(api_key),
        max_message=ASSISTANT_MAX_MESSAGE,
        planner_actions=planner_actions,
        planner_goal=planner_goal,
        planned_savings=planned_savings,
        goal_coverage=goal_coverage,
    )


@app.post('/assistant/plan')
def save_planner_goal():
    user_id = g.current_user['id']
    try:
        monthly_goal = float(request.form.get('monthly_savings_goal', '').strip())
    except ValueError:
        flash('Enter a valid monthly savings goal.', 'error')
        return redirect(url_for('assistant_page'))
    if not math.isfinite(monthly_goal) or monthly_goal <= 0 or monthly_goal > 1000000:
        flash('Your monthly savings goal must be greater than ₱0 and no more than ₱1,000,000.', 'error')
        return redirect(url_for('assistant_page'))
    try:
        selected_ids = {int(value) for value in request.form.getlist('selected_appliance_ids')}
    except ValueError:
        flash('One or more selected planner actions are invalid.', 'error')
        return redirect(url_for('assistant_page'))

    with db_conn() as db:
        *_, suggestions = dashboard_data(db, user_id)
        available_ids = {suggestion['appliance_id'] for suggestion in suggestions}
        if not selected_ids.issubset(available_ids):
            flash('One or more selected planner actions are no longer available. Please review your plan.', 'error')
            return redirect(url_for('assistant_page'))
        db.execute(
            'INSERT INTO planner_settings(user_id,monthly_savings_goal,selected_appliance_ids) '
            'VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET '
            'monthly_savings_goal=excluded.monthly_savings_goal, '
            'selected_appliance_ids=excluded.selected_appliance_ids, '
            'updated_at=CURRENT_TIMESTAMP',
            (user_id, monthly_goal, json.dumps(sorted(selected_ids)))
        )
    flash('Your savings plan has been saved.', 'success')
    return redirect(url_for('assistant_page'))


@app.post('/api/assistant')
def api_assistant():
    payload, error = api_object()
    if error:
        return error
    message = payload.get('message')
    if not isinstance(message, str) or not message.strip():
        return api_error('Please type a question.', 400)
    message = message.strip()
    if len(message) > ASSISTANT_MAX_MESSAGE:
        return api_error(f'Questions must be {ASSISTANT_MAX_MESSAGE} characters or fewer.', 400)
    history = payload.get('history', [])
    if not isinstance(history, list):
        return api_error('History must be a list.', 400)
    contents = []
    for turn in history[-ASSISTANT_MAX_HISTORY:]:
        if not isinstance(turn, dict) or turn.get('role') not in ('user', 'model') or not isinstance(turn.get('text'), str):
            return api_error('Each history entry needs a role (user or model) and text.', 400)
        contents.append({'role': turn['role'], 'parts': [{'text': turn['text'][:4000]}]})
    contents.append({'role': 'user', 'parts': [{'text': message}]})

    api_key, model = gemini_settings()
    if not api_key:
        return api_error('The energy planner is not set up yet. Add GEMINI_API_KEY to the server environment.', 503)
    user_id = g.current_user['id']
    if assistant_rate_limited(user_id):
        return api_error('You have asked a lot of questions in a short time. Please wait a few minutes.', 429)
    with db_conn() as db:
        context = assistant_household_context(db, user_id)
    try:
        reply = ask_with_fallback(api_key, model, f'{ASSISTANT_INSTRUCTIONS}\n\nHOUSEHOLD DATA\n{context}', contents)
    except AssistantError as exc:
        return api_error(str(exc), exc.status)
    return jsonify(reply=reply)


@app.route('/architecture')
def architecture_page():
    return render_template('architecture.html')


@app.get('/api/appliances')
def api_appliances():
    user_id = g.current_user['id']
    with db_conn() as db:
        rows = db.execute(
            'SELECT * FROM appliances WHERE user_id=? ORDER BY name COLLATE NOCASE, id',
            (user_id,)
        ).fetchall()
    return jsonify(appliances=[api_record(row) for row in rows])


@app.post('/api/appliances')
def api_create_appliance():
    payload, error = api_object()
    if error is not None:
        return error
    appliance, error = validate_appliance_payload(payload)
    if error:
        return api_error(error, 400)
    user_id = g.current_user['id']
    with db_conn() as db:
        try:
            cursor = db.execute(
                'INSERT INTO appliances(user_id,name,wattage,hours_per_day,quantity,category) '
                'VALUES(?,?,?,?,?,?)',
                (user_id, appliance['name'], appliance['wattage'], appliance['hours_per_day'],
                 appliance['quantity'], appliance['category'])
            )
        except sqlite3.IntegrityError:
            return api_error('Appliance could not be created with those values.', 409)
        row = db.execute(
            'SELECT * FROM appliances WHERE id=? AND user_id=?',
            (cursor.lastrowid, user_id)
        ).fetchone()
    return jsonify(appliance=api_record(row)), 201, {
        'Location': url_for('api_appliance_item', item_id=row['id'])
    }


@app.get('/api/appliances/<int:item_id>')
def api_appliance_item(item_id):
    user_id = g.current_user['id']
    with db_conn() as db:
        row = db.execute(
            'SELECT * FROM appliances WHERE id=? AND user_id=?',
            (item_id, user_id)
        ).fetchone()
    if row is None:
        return api_error('Appliance not found.', 404)
    return jsonify(appliance=api_record(row))


@app.put('/api/appliances/<int:item_id>')
def api_update_appliance(item_id):
    payload, error = api_object()
    if error is not None:
        return error
    appliance, error = validate_appliance_payload(payload)
    if error:
        return api_error(error, 400)
    user_id = g.current_user['id']
    with db_conn() as db:
        if db.execute(
            'SELECT 1 FROM appliances WHERE id=? AND user_id=?', (item_id, user_id)
        ).fetchone() is None:
            return api_error('Appliance not found.', 404)
        db.execute(
            'UPDATE appliances SET name=?,wattage=?,hours_per_day=?,quantity=?,category=? '
            'WHERE id=? AND user_id=?',
            (appliance['name'], appliance['wattage'], appliance['hours_per_day'],
             appliance['quantity'], appliance['category'], item_id, user_id)
        )
        row = db.execute(
            'SELECT * FROM appliances WHERE id=? AND user_id=?', (item_id, user_id)
        ).fetchone()
    return jsonify(appliance=api_record(row))


@app.delete('/api/appliances/<int:item_id>')
def api_delete_appliance(item_id):
    user_id = g.current_user['id']
    with db_conn() as db:
        cursor = db.execute(
            'DELETE FROM appliances WHERE id=? AND user_id=?', (item_id, user_id)
        )
        if cursor.rowcount == 0:
            return api_error('Appliance not found.', 404)
    return '', 204


@app.get('/api/readings')
def api_readings():
    user_id = g.current_user['id']
    with db_conn() as db:
        rows = db.execute(
            'SELECT * FROM meter_readings WHERE user_id=? ORDER BY reading_date DESC',
            (user_id,)
        ).fetchall()
    return jsonify(readings=[api_record(row) for row in rows])


@app.post('/api/readings')
def api_create_reading():
    payload, error = api_object()
    if error is not None:
        return error
    reading, error = validate_reading_payload(payload)
    if error:
        return api_error(error, 400)
    user_id = g.current_user['id']
    with db_conn() as db:
        if db.execute(
            'SELECT 1 FROM meter_readings WHERE user_id=? AND reading_date=?',
            (user_id, reading['reading_date'])
        ).fetchone():
            return api_error('A reading already exists for that date.', 409)
        order_error = reading_order_error(
            db, user_id, reading['reading_date'], reading['reading_kwh']
        )
        if order_error:
            return api_error(order_error, 409)
        try:
            cursor = db.execute(
                'INSERT INTO meter_readings(user_id,reading_date,reading_kwh,note) VALUES(?,?,?,?)',
                (user_id, reading['reading_date'], reading['reading_kwh'], reading['note'])
            )
        except sqlite3.IntegrityError:
            return api_error('A reading already exists for that date.', 409)
        row = db.execute(
            'SELECT * FROM meter_readings WHERE id=? AND user_id=?',
            (cursor.lastrowid, user_id)
        ).fetchone()
    return jsonify(reading=api_record(row)), 201, {
        'Location': url_for('api_reading_item', reading_id=row['id'])
    }


@app.get('/api/readings/<int:reading_id>')
def api_reading_item(reading_id):
    user_id = g.current_user['id']
    with db_conn() as db:
        row = db.execute(
            'SELECT * FROM meter_readings WHERE id=? AND user_id=?',
            (reading_id, user_id)
        ).fetchone()
    if row is None:
        return api_error('Reading not found.', 404)
    return jsonify(reading=api_record(row))


@app.put('/api/readings/<int:reading_id>')
def api_update_reading(reading_id):
    payload, error = api_object()
    if error is not None:
        return error
    reading, error = validate_reading_payload(payload)
    if error:
        return api_error(error, 400)
    user_id = g.current_user['id']
    with db_conn() as db:
        if db.execute(
            'SELECT 1 FROM meter_readings WHERE id=? AND user_id=?',
            (reading_id, user_id)
        ).fetchone() is None:
            return api_error('Reading not found.', 404)
        duplicate = db.execute(
            'SELECT 1 FROM meter_readings WHERE user_id=? AND reading_date=? AND id<>?',
            (user_id, reading['reading_date'], reading_id)
        ).fetchone()
        if duplicate:
            return api_error('A reading already exists for that date.', 409)
        order_error = reading_order_error(
            db, user_id, reading['reading_date'], reading['reading_kwh'], exclude_id=reading_id
        )
        if order_error:
            return api_error(order_error, 409)
        try:
            db.execute(
                'UPDATE meter_readings SET reading_date=?,reading_kwh=?,note=? '
                'WHERE id=? AND user_id=?',
                (reading['reading_date'], reading['reading_kwh'], reading['note'], reading_id, user_id)
            )
        except sqlite3.IntegrityError:
            return api_error('A reading already exists for that date.', 409)
        row = db.execute(
            'SELECT * FROM meter_readings WHERE id=? AND user_id=?',
            (reading_id, user_id)
        ).fetchone()
    return jsonify(reading=api_record(row))


@app.delete('/api/readings/<int:reading_id>')
def api_delete_reading(reading_id):
    user_id = g.current_user['id']
    with db_conn() as db:
        cursor = db.execute(
            'DELETE FROM meter_readings WHERE id=? AND user_id=?', (reading_id, user_id)
        )
        if cursor.rowcount == 0:
            return api_error('Reading not found.', 404)
    return '', 204


@app.get('/api/rates')
def api_rates():
    user_id = g.current_user['id']
    with db_conn() as db:
        rows = db.execute(
            'SELECT * FROM rates WHERE user_id=? ORDER BY effective_date DESC',
            (user_id,)
        ).fetchall()
    return jsonify(rates=[api_record(row) for row in rows])


@app.post('/api/rates')
def api_create_rate():
    payload, error = api_object()
    if error is not None:
        return error
    rate, error = validate_rate_payload(payload)
    if error:
        return api_error(error, 400)
    user_id = g.current_user['id']
    with db_conn() as db:
        if db.execute(
            'SELECT 1 FROM rates WHERE user_id=? AND effective_date=?',
            (user_id, rate['effective_date'])
        ).fetchone():
            return api_error('A rate already exists for that effective date.', 409)
        try:
            cursor = db.execute(
                'INSERT INTO rates(user_id,effective_date,rate_per_kwh) VALUES(?,?,?)',
                (user_id, rate['effective_date'], rate['rate_per_kwh'])
            )
        except sqlite3.IntegrityError:
            return api_error('A rate already exists for that effective date.', 409)
        row = db.execute(
            'SELECT * FROM rates WHERE id=? AND user_id=?', (cursor.lastrowid, user_id)
        ).fetchone()
    return jsonify(rate=api_record(row)), 201, {
        'Location': url_for('api_rate_item', rate_id=row['id'])
    }


@app.get('/api/rates/<int:rate_id>')
def api_rate_item(rate_id):
    user_id = g.current_user['id']
    with db_conn() as db:
        row = db.execute(
            'SELECT * FROM rates WHERE id=? AND user_id=?', (rate_id, user_id)
        ).fetchone()
    if row is None:
        return api_error('Rate not found.', 404)
    return jsonify(rate=api_record(row))


@app.put('/api/rates/<int:rate_id>')
def api_update_rate(rate_id):
    payload, error = api_object()
    if error is not None:
        return error
    rate, error = validate_rate_payload(payload)
    if error:
        return api_error(error, 400)
    user_id = g.current_user['id']
    with db_conn() as db:
        if db.execute(
            'SELECT 1 FROM rates WHERE id=? AND user_id=?', (rate_id, user_id)
        ).fetchone() is None:
            return api_error('Rate not found.', 404)
        duplicate = db.execute(
            'SELECT 1 FROM rates WHERE user_id=? AND effective_date=? AND id<>?',
            (user_id, rate['effective_date'], rate_id)
        ).fetchone()
        if duplicate:
            return api_error('A rate already exists for that effective date.', 409)
        try:
            db.execute(
                'UPDATE rates SET effective_date=?,rate_per_kwh=? WHERE id=? AND user_id=?',
                (rate['effective_date'], rate['rate_per_kwh'], rate_id, user_id)
            )
        except sqlite3.IntegrityError:
            return api_error('A rate already exists for that effective date.', 409)
        row = db.execute(
            'SELECT * FROM rates WHERE id=? AND user_id=?', (rate_id, user_id)
        ).fetchone()
    return jsonify(rate=api_record(row))


@app.delete('/api/rates/<int:rate_id>')
def api_delete_rate(rate_id):
    user_id = g.current_user['id']
    with db_conn() as db:
        if db.execute(
            'SELECT 1 FROM rates WHERE id=? AND user_id=?', (rate_id, user_id)
        ).fetchone() is None:
            return api_error('Rate not found.', 404)
        count = db.execute('SELECT COUNT(*) FROM rates WHERE user_id=?', (user_id,)).fetchone()[0]
        if count <= 1:
            return api_error('At least one electricity rate must remain.', 409)
        db.execute('DELETE FROM rates WHERE id=? AND user_id=?', (rate_id, user_id))
    return '', 204


@app.route('/appliances', methods=['GET', 'POST'])
def appliances_page():
    user_id = g.current_user['id']
    with db_conn() as db:
        if request.method == 'POST':
            try:
                name = request.form['name'].strip()
                wattage = float(request.form['wattage'])
                hours = float(request.form['hours_per_day'])
                quantity = int(request.form.get('quantity', 1))
                category = request.form.get('category', 'Other')
                if not name or wattage <= 0 or not 0 <= hours <= 24 or quantity < 1:
                    raise ValueError
                db.execute(
                    'INSERT INTO appliances(user_id,name,wattage,hours_per_day,quantity,category) '
                    'VALUES(?,?,?,?,?,?)',
                    (user_id,name,wattage,hours,quantity,category)
                )
                db.commit(); flash('Appliance added successfully.', 'success')
            except (ValueError, KeyError):
                flash('Check the appliance details. Wattage must be positive, hours 0–24, and quantity at least 1.', 'error')
            return redirect(url_for('appliances_page'))
        total_appliances = db.execute(
            'SELECT COUNT(*) FROM appliances WHERE user_id=?', (user_id,)
        ).fetchone()[0]
        search = request.args.get('q', '').strip()[:80]
        selected_category = request.args.get('category', '').strip()
        sort_by = request.args.get('sort', 'name')
        sort_direction = request.args.get('direction', 'asc').lower()
        sort_columns = {
            'name': 'name COLLATE NOCASE',
            'category': 'category COLLATE NOCASE',
            'monthly_use': 'wattage * hours_per_day * quantity'
        }
        if sort_by not in sort_columns:
            sort_by = 'name'
        if sort_direction not in {'asc', 'desc'}:
            sort_direction = 'asc'
        categories = [
            row['category'] for row in db.execute(
                'SELECT DISTINCT category FROM appliances WHERE user_id=? '
                'ORDER BY category COLLATE NOCASE',
                (user_id,)
            ).fetchall()
        ]
        if selected_category not in categories:
            selected_category = ''

        filters = ['user_id = ?']
        filter_values = [user_id]
        if search:
            filters.append('(name LIKE ? COLLATE NOCASE OR category LIKE ? COLLATE NOCASE)')
            filter_values.extend((f'%{search}%', f'%{search}%'))
        if selected_category:
            filters.append('category = ?')
            filter_values.append(selected_category)
        where_clause = f" WHERE {' AND '.join(filters)}"
        filtered_count = db.execute(
            f'SELECT COUNT(*) FROM appliances{where_clause}', filter_values
        ).fetchone()[0]
        page_size = 6
        total_pages = max(1, (filtered_count + page_size - 1) // page_size)
        page = request.args.get('page', default=1, type=int) or 1
        page = min(max(page, 1), total_pages)
        offset = (page - 1) * page_size
        rows = db.execute(
            f'SELECT * FROM appliances{where_clause} '
            f'ORDER BY {sort_columns[sort_by]} {sort_direction.upper()}, id ASC LIMIT ? OFFSET ?',
            (*filter_values, page_size, offset)
        ).fetchall()
    first_page = max(1, page - 2)
    last_page = min(total_pages, page + 2)
    return render_template(
        'appliances.html',
        appliances=rows,
        total_appliances=total_appliances,
        filtered_count=filtered_count,
        search=search,
        selected_category=selected_category,
        categories=categories,
        sort_by=sort_by,
        sort_direction=sort_direction,
        page=page,
        total_pages=total_pages,
        page_numbers=range(first_page, last_page + 1),
        first_item=offset + 1 if filtered_count else 0,
        last_item=offset + len(rows)
    )


@app.post('/appliances/<int:item_id>/delete')
def delete_appliance(item_id):
    user_id = g.current_user['id']
    with db_conn() as db:
        db.execute(
            'DELETE FROM appliances WHERE id=? AND user_id=?', (item_id, user_id)
        )
        db.commit()
    flash('Appliance removed.', 'success'); return redirect(url_for('appliances_page'))


@app.route('/readings', methods=['GET', 'POST'])
def readings_page():
    user_id = g.current_user['id']
    with db_conn() as db:
        if request.method == 'POST':
            try:
                reading_date = request.form['reading_date']
                value = float(request.form['reading_kwh'])
                note = request.form.get('note', '').strip()
                if value < 0: raise ValueError
                order_error = reading_order_error(db, user_id, reading_date, value)
                if order_error:
                    flash('Reading must not be lower than the previous reading or higher than the next reading.', 'error')
                else:
                    db.execute(
                        'INSERT INTO meter_readings(user_id,reading_date,reading_kwh,note) '
                        'VALUES(?,?,?,?)',
                        (user_id,reading_date,value,note)
                    )
                    db.commit()
                    flash('Meter reading saved.', 'success')
            except sqlite3.IntegrityError:
                flash('A reading already exists for that date.', 'error')
            except (ValueError, KeyError): flash('Enter a valid date and non-negative meter reading.', 'error')
            return redirect(url_for('readings_page'))
        rows = db.execute(
            'SELECT * FROM meter_readings WHERE user_id=? ORDER BY reading_date DESC',
            (user_id,)
        ).fetchall()
        periods = meter_periods(db, user_id)
    return render_template('readings.html', readings=rows, periods=list(reversed(periods)))


@app.post('/readings/<int:reading_id>/delete')
def delete_reading(reading_id):
    user_id = g.current_user['id']
    with db_conn() as db:
        db.execute(
            'DELETE FROM meter_readings WHERE id=? AND user_id=?',
            (reading_id, user_id)
        )
        db.commit()
    flash('Meter reading removed.', 'success'); return redirect(url_for('readings_page'))


@app.route('/rates', methods=['GET', 'POST'])
def rates_page():
    user_id = g.current_user['id']
    with db_conn() as db:
        if request.method == 'POST':
            try:
                effective = request.form['effective_date']; rate = float(request.form['rate_per_kwh'])
                if rate < 0: raise ValueError
                db.execute(
                    'INSERT INTO rates(user_id,effective_date,rate_per_kwh) VALUES(?,?,?)',
                    (user_id,effective,rate)
                )
                db.commit()
                flash('Electricity rate saved.', 'success')
            except sqlite3.IntegrityError: flash('A rate already exists for that effective date.', 'error')
            except (ValueError, KeyError): flash('Enter a valid effective date and non-negative rate.', 'error')
            return redirect(url_for('rates_page'))
        rows = db.execute(
            'SELECT * FROM rates WHERE user_id=? ORDER BY effective_date DESC',
            (user_id,)
        ).fetchall()
    return render_template('rates.html', rates=rows)


@app.post('/rates/<int:rate_id>/delete')
def delete_rate(rate_id):
    user_id = g.current_user['id']
    with db_conn() as db:
        count = db.execute('SELECT COUNT(*) FROM rates WHERE user_id=?', (user_id,)).fetchone()[0]
        if count <= 1: flash('Keep at least one electricity rate.', 'error')
        else:
            db.execute(
                'DELETE FROM rates WHERE id=? AND user_id=?', (rate_id, user_id)
            )
            db.commit()
            flash('Rate removed.', 'success')
    return redirect(url_for('rates_page'))


@app.route('/reports')
def reports_page():
    user_id = g.current_user['id']
    with db_conn() as db:
        appliances, periods, estimated_kwh, latest_period, monthly_kwh, rate, monthly_cost, total_watts, suggestions = dashboard_data(db, user_id)
        rows = db.execute(
            'SELECT * FROM appliances WHERE user_id=? '
            'ORDER BY wattage * hours_per_day * quantity DESC',
            (user_id,)
        ).fetchall()
    appliance_usage = appliance_usage_data(rows)
    max_appliance_kwh = max((item['monthly_kwh'] for item in appliance_usage), default=0)
    daily_report, annual_report = meter_usage_report_data(periods)
    chart_data = monthly_chart_data(periods, appliance_usage)
    return render_template('reports.html', periods=periods, appliances=rows,
        appliance_usage=appliance_usage, max_appliance_kwh=max_appliance_kwh,
        daily_report=daily_report, annual_report=annual_report,
        estimated_kwh=estimated_kwh, monthly_kwh=monthly_kwh, rate=rate, monthly_cost=monthly_cost, latest_period=latest_period,
        **chart_data)


@app.route('/chart/monthly.png')
def monthly_chart():
    # Matplotlib chart generated from recorded meter intervals.
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    user_id = g.current_user['id']
    with db_conn() as db:
        monthly = {}
        for period in meter_periods(db, user_id):
            key = period['end'][:7]
            monthly[key] = monthly.get(key, 0) + period['kwh']
    labels = sorted(monthly)[-12:]
    values = [monthly[key] for key in labels]
    fig, ax = plt.subplots(figsize=(10, 3.8), dpi=160)
    fig.patch.set_facecolor('#ffffff')
    ax.set_facecolor('#ffffff')
    if labels:
        colors = ['#dfeacb'] * len(values)
        colors[-1] = '#4f7d32'
        bars = ax.bar(range(len(labels)), values, color=colors, width=0.62, zorder=3)
        ax.bar_label(bars, fmt='%.1f', padding=4, fontsize=8, color='#43563a', fontweight='bold')
        ax.set_xticks(range(len(labels)))
        ax.set_xticklabels([date.fromisoformat(f'{label}-01').strftime('%b\n%y') for label in labels])
        ax.set_ylim(bottom=0, top=max(values) * 1.2 if max(values) else 1)
    else:
        ax.text(.5, .5, 'Add two or more meter readings to see a trend', ha='center', va='center', color='#8291a1', transform=ax.transAxes)
        ax.set_xticks([]); ax.set_yticks([])
    ax.spines[['top', 'right', 'left']].set_visible(False)
    ax.spines['bottom'].set_color('#dfe7d4')
    ax.tick_params(axis='x', labelsize=8, colors='#617653', length=0, pad=9)
    ax.tick_params(axis='y', labelsize=8, colors='#899681', length=0, pad=7)
    ax.grid(axis='y', color='#e9eee1', linewidth=.8, zorder=0)
    ax.set_axisbelow(True)
    ax.set_ylabel('Energy consumption · kWh', fontsize=9, color='#617653', labelpad=10)
    fig.tight_layout(pad=1.8)
    output = io.BytesIO(); fig.savefig(output, format='png', bbox_inches='tight', facecolor=fig.get_facecolor()); plt.close(fig); output.seek(0)
    return send_file(output, mimetype='image/png')


@app.route('/export/appliances.csv')
def export_appliances():
    user_id = g.current_user['id']
    with db_conn() as db:
        rows = db.execute(
            'SELECT name,category,wattage,hours_per_day,quantity FROM appliances '
            'WHERE user_id=? ORDER BY name',
            (user_id,)
        ).fetchall()
    output = io.StringIO(); writer = csv.writer(output); writer.writerow(['Appliance','Category','Wattage (W)','Hours per day','Quantity'])
    writer.writerows([tuple(r) for r in rows])
    return send_file(io.BytesIO(output.getvalue().encode('utf-8-sig')), mimetype='text/csv', as_attachment=True, download_name='wattwise-appliances.csv')


REPORT_DISCLAIMER = (
    'Estimates exclude taxes, fixed charges, adjustments, discounts and other line items '
    'that may appear on an actual utility bill. Monthly figures use a 30-day month and '
    'annual figures a 365-day year.'
)


def report_export_data(user_id):
    """Everything the Reports page shows, gathered once for the CSV and PDF downloads."""
    with db_conn() as db:
        appliances, periods, estimated_kwh, latest_period, monthly_kwh, rate, monthly_cost, total_watts, suggestions = dashboard_data(db, user_id)
        username = db.execute('SELECT username FROM users WHERE id=?', (user_id,)).fetchone()['username']
    appliance_usage = appliance_usage_data(appliances)
    for item in appliance_usage:
        item['monthly_cost'] = round(item['monthly_kwh'] * rate, 2)
    monthly_totals = {}
    for period in periods:
        key = period['end'][:7]
        monthly_totals[key] = round(monthly_totals.get(key, 0) + period['kwh'], 2)
    estimated_daily_kwh = estimated_kwh / DAYS_PER_MONTH
    daily_cost = monthly_cost / DAYS_PER_MONTH
    return {
        'generated': datetime.now().strftime('%Y-%m-%d %H:%M'),
        'username': username,
        'rate': rate,
        'bill_basis': '30-day equivalent from latest meter interval' if latest_period else 'Appliance-based estimate',
        'monthly_kwh': monthly_kwh,
        'monthly_cost': monthly_cost,
        'daily_cost': daily_cost,
        'annual_cost': daily_cost * DAYS_PER_YEAR,
        'estimated_daily_kwh': estimated_daily_kwh,
        'estimated_kwh': estimated_kwh,
        'estimated_annual_kwh': estimated_daily_kwh * DAYS_PER_YEAR,
        'appliance_usage': appliance_usage,
        'periods': periods,
        'monthly_totals': [(key, monthly_totals[key]) for key in sorted(monthly_totals)],
    }


def report_filename(extension):
    return f'wattwise-report-{date.today().isoformat()}.{extension}'


@app.route('/export/report.csv')
def export_report_csv():
    data = report_export_data(g.current_user['id'])
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(['WattWise electricity report'])
    writer.writerow(['Generated', data['generated']])
    writer.writerow(['Account', data['username']])
    writer.writerow([])
    writer.writerow(['SUMMARY'])
    writer.writerow(['Electricity rate (PHP/kWh)', f"{data['rate']:.4f}"])
    writer.writerow(['Estimated monthly usage (kWh)', f"{data['monthly_kwh']:.2f}", data['bill_basis']])
    writer.writerow(['Estimated bill - daily (PHP)', f"{data['daily_cost']:.2f}"])
    writer.writerow(['Estimated bill - monthly (PHP)', f"{data['monthly_cost']:.2f}"])
    writer.writerow(['Estimated bill - annual (PHP)', f"{data['annual_cost']:.2f}"])
    writer.writerow(['Appliance estimate - daily (kWh)', f"{data['estimated_daily_kwh']:.2f}"])
    writer.writerow(['Appliance estimate - monthly (kWh)', f"{data['estimated_kwh']:.2f}"])
    writer.writerow(['Appliance estimate - annual (kWh)', f"{data['estimated_annual_kwh']:.2f}"])
    writer.writerow([])
    writer.writerow(['APPLIANCE BREAKDOWN'])
    writer.writerow(['Appliance', 'Category', 'Wattage (W)', 'Hours per day', 'Quantity',
                     'Daily kWh', 'Monthly kWh', 'Annual kWh', 'Monthly cost (PHP)'])
    for item in data['appliance_usage']:
        writer.writerow([item['name'], item['category'], f"{item['wattage']:.1f}", f"{item['hours_per_day']:.2f}",
                         item['quantity'], f"{item['daily_kwh']:.2f}", f"{item['monthly_kwh']:.2f}",
                         f"{item['annual_kwh']:.2f}", f"{item['monthly_cost']:.2f}"])
    if data['appliance_usage']:
        writer.writerow(['Total', '', '', '', '', f"{data['estimated_daily_kwh']:.2f}", f"{data['estimated_kwh']:.2f}",
                         f"{data['estimated_annual_kwh']:.2f}", f"{data['estimated_kwh'] * data['rate']:.2f}"])
    writer.writerow([])
    writer.writerow(['METER INTERVALS'])
    writer.writerow(['Start date', 'End date', 'Days', 'Consumption (kWh)'])
    for period in data['periods']:
        writer.writerow([period['start'], period['end'], period['days'], f"{period['kwh']:.2f}"])
    writer.writerow([])
    writer.writerow(['Note', REPORT_DISCLAIMER])
    return send_file(io.BytesIO(output.getvalue().encode('utf-8-sig')), mimetype='text/csv',
                     as_attachment=True, download_name=report_filename('csv'))


def _pdf_table(ax, header, rows, col_widths, number_columns, total_row=None):
    """Draw a styled table that fills the given axes."""
    ax.axis('off')
    cell_text = [list(row) for row in rows] + ([list(total_row)] if total_row else [])
    if not cell_text:
        ax.text(0, 0.95, 'No records yet.', fontsize=9, color='#758397', va='top', transform=ax.transAxes)
        return
    table = ax.table(cellText=cell_text, colLabels=header, colWidths=col_widths, loc='upper left', cellLoc='left')
    table.auto_set_font_size(False)
    table.set_fontsize(8)
    table.scale(1, 1.45)
    last_row = len(cell_text)
    for (row, col), cell in table.get_celld().items():
        cell.set_edgecolor('#dfe7d4')
        if col in number_columns:
            cell.get_text().set_horizontalalignment('right')
        if row == 0:
            cell.set_facecolor('#4f7d32')
            cell.get_text().set_color('#ffffff')
            cell.get_text().set_fontweight('bold')
        elif total_row and row == last_row:
            cell.set_facecolor('#edf4df')
            cell.get_text().set_fontweight('bold')
        elif row % 2 == 0:
            cell.set_facecolor('#f7faf2')


@app.route('/export/report.pdf')
def export_report_pdf():
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    data = report_export_data(g.current_user['id'])
    page_size = (8.27, 11.69)  # A4 portrait, in inches
    green, ink, muted = '#2f5d1d', '#182536', '#758397'
    rows_per_page = 24
    appliance_rows = [
        (item['name'][:28], item['category'][:16], f"{item['wattage']:.1f}", f"{item['hours_per_day']:.2f}",
         str(item['quantity']), f"{item['daily_kwh']:.2f}", f"{item['monthly_kwh']:.2f}", f"{item['annual_kwh']:,.2f}")
        for item in data['appliance_usage']
    ]
    appliance_total = ('Total', '', '', '', '', f"{data['estimated_daily_kwh']:.2f}",
                       f"{data['estimated_kwh']:.2f}", f"{data['estimated_annual_kwh']:,.2f}") if appliance_rows else None
    chunks = [appliance_rows[i:i + rows_per_page] for i in range(0, len(appliance_rows), rows_per_page)] or [[]]
    pages = len(chunks) + 1

    def page_frame(fig, page_number):
        fig.text(0.07, 0.955, 'WattWise electricity report', fontsize=17, fontweight='bold', color=green)
        fig.text(0.07, 0.935, f"Account: {data['username']}   ·   Generated: {data['generated']}", fontsize=8.5, color=muted)
        fig.add_artist(plt.Line2D([0.07, 0.93], [0.925, 0.925], color='#4f7d32', linewidth=1.5))
        fig.text(0.07, 0.03, REPORT_DISCLAIMER, fontsize=6.5, color=muted, wrap=True)
        fig.text(0.93, 0.015, f'Page {page_number} of {pages}', fontsize=7, color=muted, ha='right')

    output = io.BytesIO()
    with PdfPages(output) as pdf:
        for index, chunk in enumerate(chunks):
            fig = plt.figure(figsize=page_size)
            page_frame(fig, index + 1)
            top = 0.89
            if index == 0:
                summary = [
                    ('ESTIMATED BILL', f"PHP {data['monthly_cost']:,.2f} / month",
                     f"Daily ≈ PHP {data['daily_cost']:,.2f}   ·   Annual ≈ PHP {data['annual_cost']:,.2f}"),
                    ('MONTHLY USAGE', f"{data['monthly_kwh']:,.2f} kWh", data['bill_basis']),
                    ('APPLIANCE ESTIMATE', f"{data['estimated_kwh']:,.2f} kWh / month",
                     f"Daily ≈ {data['estimated_daily_kwh']:,.2f} kWh   ·   Annual ≈ {data['estimated_annual_kwh']:,.2f} kWh"),
                    ('ELECTRICITY RATE', f"PHP {data['rate']:.4f} / kWh", 'Editable in electricity rates'),
                ]
                for i, (label, value, foot) in enumerate(summary):
                    x = 0.07 + (i % 2) * 0.44
                    y = top - (i // 2) * 0.085
                    fig.add_artist(plt.Rectangle((x, y - 0.07), 0.42, 0.075, transform=fig.transFigure,
                                                 facecolor='#f3f8ec', edgecolor='#dce7ce', linewidth=0.8))
                    fig.text(x + 0.015, y - 0.017, label, fontsize=7, fontweight='bold', color='#617653')
                    fig.text(x + 0.015, y - 0.041, value, fontsize=12, fontweight='bold', color=ink)
                    fig.text(x + 0.015, y - 0.06, foot, fontsize=6.8, color=muted)
                top -= 0.2
            fig.text(0.07, top, 'Appliance breakdown' + (' (continued)' if index else ''), fontsize=12, fontweight='bold', color=ink)
            table_ax = fig.add_axes([0.07, 0.08, 0.86, top - 0.095])
            _pdf_table(table_ax,
                       ['Appliance', 'Category', 'Watts', 'Hrs/day', 'Qty', 'Daily kWh', 'Monthly kWh', 'Annual kWh'],
                       chunk, [0.24, 0.15, 0.08, 0.09, 0.06, 0.12, 0.13, 0.13], {2, 3, 4, 5, 6, 7},
                       total_row=appliance_total if index == len(chunks) - 1 else None)
            pdf.savefig(fig)
            plt.close(fig)

        # Last page: recorded monthly consumption and meter intervals.
        fig = plt.figure(figsize=page_size)
        page_frame(fig, pages)
        fig.text(0.07, 0.89, 'Recorded monthly consumption', fontsize=12, fontweight='bold', color=ink)
        chart_ax = fig.add_axes([0.1, 0.62, 0.83, 0.24])
        months = data['monthly_totals'][-12:]
        if months:
            values = [value for _, value in months]
            colors = ['#dfeacb'] * len(values)
            colors[-1] = '#4f7d32'
            bars = chart_ax.bar(range(len(values)), values, color=colors, width=0.62, zorder=3)
            chart_ax.bar_label(bars, fmt='%.1f', padding=3, fontsize=7, color='#43563a', fontweight='bold')
            chart_ax.set_xticks(range(len(values)))
            chart_ax.set_xticklabels([date.fromisoformat(f'{key}-01').strftime('%b %y') for key, _ in months], fontsize=7)
            chart_ax.set_ylim(0, max(values) * 1.2 if max(values) else 1)
            chart_ax.set_ylabel('kWh', fontsize=8, color='#617653')
        else:
            chart_ax.text(.5, .5, 'Add two or more meter readings to see a trend', ha='center', va='center',
                          color=muted, fontsize=9, transform=chart_ax.transAxes)
            chart_ax.set_xticks([]); chart_ax.set_yticks([])
        chart_ax.spines[['top', 'right', 'left']].set_visible(False)
        chart_ax.spines['bottom'].set_color('#dfe7d4')
        chart_ax.tick_params(length=0, labelsize=7, colors='#617653')
        chart_ax.grid(axis='y', color='#e9eee1', linewidth=.8, zorder=0)
        fig.text(0.07, 0.56, 'Meter intervals', fontsize=12, fontweight='bold', color=ink)
        interval_rows = [(p['start'], p['end'], str(p['days']), f"{p['kwh']:.2f}") for p in data['periods'][-20:]]
        _pdf_table(fig.add_axes([0.07, 0.08, 0.6, 0.465]), ['Start date', 'End date', 'Days', 'kWh'],
                   interval_rows, [0.3, 0.3, 0.15, 0.25], {2, 3})
        pdf.savefig(fig)
        plt.close(fig)
    output.seek(0)
    return send_file(output, mimetype='application/pdf', as_attachment=True, download_name=report_filename('pdf'))


@app.route('/health')
def health(): return jsonify(status='ok')


@app.context_processor
def inject_globals():
    api_key, _ = gemini_settings()
    return {
        'today': date.today().isoformat(),
        'current_year': date.today().year,
        'csrf_token': csrf_token,
        'assistant_enabled': bool(api_key),
        'assistant_max_message': ASSISTANT_MAX_MESSAGE,
        'DAYS_PER_MONTH': DAYS_PER_MONTH,
        'DAYS_PER_YEAR': DAYS_PER_YEAR,
    }


def validated_username(username):
    normalized = username.strip().lower()
    if not re.fullmatch(r'[a-z0-9_.-]{3,32}', normalized):
        raise click.ClickException('Username must be 3-32 characters using letters, numbers, dots, underscores, or hyphens.')
    return normalized


def prompted_password():
    password = click.prompt('Password', hide_input=True, confirmation_prompt=True)
    if not 12 <= len(password) <= 128:
        raise click.ClickException('Password must be between 12 and 128 characters.')
    return password


@app.cli.command('create-user')
@click.argument('username')
def create_user(username):
    """Create a user account; passwords are stored as salted hashes."""
    username = validated_username(username)
    password_hash = generate_password_hash(prompted_password())
    try:
        with db_conn() as db:
            create_account(db, username, password_hash)
    except sqlite3.IntegrityError as error:
        raise click.ClickException(f'Username "{username}" already exists.') from error
    click.echo(f'Created user "{username}".')


@app.cli.command('set-password')
@click.argument('username')
def set_password(username):
    """Set a new password for an existing user account."""
    username = validated_username(username)
    password_hash = generate_password_hash(prompted_password())
    with db_conn() as db:
        cursor = db.execute(
            'UPDATE users SET password_hash=? WHERE username=?',
            (password_hash, username)
        )
        if cursor.rowcount == 0:
            raise click.ClickException(f'User "{username}" does not exist.')
    click.echo(f'Updated password for "{username}".')

init_db()
if __name__ == '__main__':
    # Use a configurable localhost port. Port 5000 can be reserved by
    # Windows or another application on some machines.
    host = os.environ.get('WATTWISE_HOST', '127.0.0.1')
    port = int(os.environ.get('PORT', os.environ.get('WATTWISE_PORT', '8000')))
    app.run(host=host, port=port, debug=False, use_reloader=False)
