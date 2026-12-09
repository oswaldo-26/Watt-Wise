from flask import Flask, render_template, request, redirect, url_for, flash, send_file, jsonify
from pathlib import Path
from datetime import date, datetime
import math
import sqlite3, csv, io, os
from contextlib import contextmanager

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get('WATTWISE_DB', BASE_DIR / 'wattwise.db'))
app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'change-this-development-secret')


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


def init_db():
    with db_conn() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS appliances (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            wattage REAL NOT NULL CHECK(wattage > 0), hours_per_day REAL NOT NULL CHECK(hours_per_day >= 0 AND hours_per_day <= 24),
            quantity INTEGER NOT NULL DEFAULT 1 CHECK(quantity > 0), category TEXT NOT NULL DEFAULT 'Other',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS meter_readings (
            id INTEGER PRIMARY KEY AUTOINCREMENT, reading_date TEXT NOT NULL UNIQUE,
            reading_kwh REAL NOT NULL CHECK(reading_kwh >= 0), note TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS rates (
            id INTEGER PRIMARY KEY AUTOINCREMENT, effective_date TEXT NOT NULL UNIQUE,
            rate_per_kwh REAL NOT NULL CHECK(rate_per_kwh >= 0)
        );
        ''')
        if db.execute('SELECT COUNT(*) FROM rates').fetchone()[0] == 0:
            db.execute('INSERT INTO rates(effective_date, rate_per_kwh) VALUES (?, ?)', (date.today().replace(day=1).isoformat(), 13.2655))


def current_rate(db, on_date=None):
    on_date = on_date or date.today().isoformat()
    row = db.execute('SELECT rate_per_kwh FROM rates WHERE effective_date <= ? ORDER BY effective_date DESC LIMIT 1', (on_date,)).fetchone()
    if row:
        return float(row['rate_per_kwh'])
    row = db.execute('SELECT rate_per_kwh FROM rates ORDER BY effective_date ASC LIMIT 1').fetchone()
    return float(row['rate_per_kwh']) if row else 0.0


def appliance_estimate(db):
    row = db.execute('SELECT COALESCE(SUM(wattage * hours_per_day * quantity * 30 / 1000.0), 0) AS kwh FROM appliances').fetchone()
    return round(float(row['kwh']), 2)


def meter_periods(db):
    rows = db.execute('SELECT * FROM meter_readings ORDER BY reading_date ASC').fetchall()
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


def dashboard_data(db):
    appliances = db.execute('SELECT * FROM appliances ORDER BY name COLLATE NOCASE').fetchall()
    periods = meter_periods(db)
    estimated_kwh = appliance_estimate(db)
    latest_period = periods[-1] if periods else None
    # Normalize the latest meter interval to a 30-day equivalent for a monthly estimate.
    if latest_period:
        monthly_kwh = latest_period['kwh'] * 30 / latest_period['days'] if latest_period['days'] > 0 else latest_period['kwh']
    else:
        monthly_kwh = estimated_kwh
    monthly_kwh = round(monthly_kwh, 2)
    rate = current_rate(db)
    monthly_cost = monthly_kwh * rate
    total_watts = sum(float(a['wattage']) * int(a['quantity']) for a in appliances)
    top = sorted(appliances, key=lambda a: float(a['wattage']) * float(a['hours_per_day']) * int(a['quantity']), reverse=True)[:3]
    suggestions = []
    for a in top:
        daily = float(a['wattage']) * float(a['hours_per_day']) * int(a['quantity']) / 1000
        if daily > 0:
            suggestions.append({'name': a['name'], 'detail': f"Uses about {daily:.2f} kWh per day. Try reducing usage by 1 hour when practical.", 'saving': round(float(a['wattage']) * int(a['quantity']) / 1000 * 30 * rate, 2)})
    return appliances, periods, estimated_kwh, latest_period, monthly_kwh, rate, monthly_cost, total_watts, suggestions


def appliance_usage_data(appliances):
    usage = [
        {
            'name': appliance['name'],
            'category': appliance['category'],
            'wattage': appliance['wattage'],
            'hours_per_day': appliance['hours_per_day'],
            'quantity': appliance['quantity'],
            'monthly_kwh': round(
                float(appliance['wattage']) * float(appliance['hours_per_day'])
                * int(appliance['quantity']) * 30 / 1000, 2
            ),
        }
        for appliance in appliances
    ]
    usage.sort(key=lambda item: (-item['monthly_kwh'], item['name'].casefold()))
    max_appliance_kwh = max((item['monthly_kwh'] for item in usage), default=0)
    for item in usage:
        item['share'] = item['monthly_kwh'] / max_appliance_kwh * 100 if max_appliance_kwh else 0
    return usage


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
    with db_conn() as db:
        appliances, periods, estimated_kwh, latest_period, monthly_kwh, rate, monthly_cost, total_watts, suggestions = dashboard_data(db)
        readings = db.execute('SELECT * FROM meter_readings ORDER BY reading_date DESC LIMIT 5').fetchall()
        rates = db.execute('SELECT * FROM rates ORDER BY effective_date DESC LIMIT 4').fetchall()
    chart_data = monthly_chart_data(periods, appliance_usage_data(appliances))
    return render_template('dashboard.html', appliances=appliances, periods=periods, estimated_kwh=estimated_kwh, monthly_kwh=monthly_kwh,
        latest_period=latest_period, rate=rate, monthly_cost=monthly_cost, total_watts=total_watts,
        suggestions=suggestions, readings=readings, rates=rates, **chart_data)


@app.route('/appliances', methods=['GET', 'POST'])
def appliances_page():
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
                db.execute('INSERT INTO appliances(name,wattage,hours_per_day,quantity,category) VALUES(?,?,?,?,?)', (name,wattage,hours,quantity,category))
                db.commit(); flash('Appliance added successfully.', 'success')
            except (ValueError, KeyError):
                flash('Check the appliance details. Wattage must be positive, hours 0–24, and quantity at least 1.', 'error')
            return redirect(url_for('appliances_page'))
        total_appliances = db.execute('SELECT COUNT(*) FROM appliances').fetchone()[0]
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
                'SELECT DISTINCT category FROM appliances ORDER BY category COLLATE NOCASE'
            ).fetchall()
        ]
        if selected_category not in categories:
            selected_category = ''

        filters = []
        filter_values = []
        if search:
            filters.append('(name LIKE ? COLLATE NOCASE OR category LIKE ? COLLATE NOCASE)')
            filter_values.extend((f'%{search}%', f'%{search}%'))
        if selected_category:
            filters.append('category = ?')
            filter_values.append(selected_category)
        where_clause = f" WHERE {' AND '.join(filters)}" if filters else ''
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
    with db_conn() as db:
        db.execute('DELETE FROM appliances WHERE id=?', (item_id,)); db.commit()
    flash('Appliance removed.', 'success'); return redirect(url_for('appliances_page'))


@app.route('/readings', methods=['GET', 'POST'])
def readings_page():
    with db_conn() as db:
        if request.method == 'POST':
            try:
                reading_date = request.form['reading_date']
                value = float(request.form['reading_kwh'])
                note = request.form.get('note', '').strip()
                if value < 0: raise ValueError
                previous = db.execute('SELECT reading_kwh FROM meter_readings WHERE reading_date < ? ORDER BY reading_date DESC LIMIT 1', (reading_date,)).fetchone()
                following = db.execute('SELECT reading_kwh FROM meter_readings WHERE reading_date > ? ORDER BY reading_date ASC LIMIT 1', (reading_date,)).fetchone()
                if (previous and value < float(previous['reading_kwh'])) or (following and value > float(following['reading_kwh'])):
                    flash('Reading must not be lower than the previous reading or higher than the next reading.', 'error')
                else:
                    db.execute('INSERT INTO meter_readings(reading_date,reading_kwh,note) VALUES(?,?,?)', (reading_date,value,note)); db.commit()
                    flash('Meter reading saved.', 'success')
            except sqlite3.IntegrityError:
                flash('A reading already exists for that date.', 'error')
            except (ValueError, KeyError): flash('Enter a valid date and non-negative meter reading.', 'error')
            return redirect(url_for('readings_page'))
        rows = db.execute('SELECT * FROM meter_readings ORDER BY reading_date DESC').fetchall()
        periods = meter_periods(db)
    return render_template('readings.html', readings=rows, periods=list(reversed(periods)))


@app.post('/readings/<int:reading_id>/delete')
def delete_reading(reading_id):
    with db_conn() as db:
        db.execute('DELETE FROM meter_readings WHERE id=?', (reading_id,)); db.commit()
    flash('Meter reading removed.', 'success'); return redirect(url_for('readings_page'))


@app.route('/rates', methods=['GET', 'POST'])
def rates_page():
    with db_conn() as db:
        if request.method == 'POST':
            try:
                effective = request.form['effective_date']; rate = float(request.form['rate_per_kwh'])
                if rate < 0: raise ValueError
                db.execute('INSERT INTO rates(effective_date,rate_per_kwh) VALUES(?,?)', (effective,rate)); db.commit()
                flash('Electricity rate saved.', 'success')
            except sqlite3.IntegrityError: flash('A rate already exists for that effective date.', 'error')
            except (ValueError, KeyError): flash('Enter a valid effective date and non-negative rate.', 'error')
            return redirect(url_for('rates_page'))
        rows = db.execute('SELECT * FROM rates ORDER BY effective_date DESC').fetchall()
    return render_template('rates.html', rates=rows)


@app.post('/rates/<int:rate_id>/delete')
def delete_rate(rate_id):
    with db_conn() as db:
        count = db.execute('SELECT COUNT(*) FROM rates').fetchone()[0]
        if count <= 1: flash('Keep at least one electricity rate.', 'error')
        else: db.execute('DELETE FROM rates WHERE id=?', (rate_id,)); db.commit(); flash('Rate removed.', 'success')
    return redirect(url_for('rates_page'))


@app.route('/reports')
def reports_page():
    with db_conn() as db:
        appliances, periods, estimated_kwh, latest_period, monthly_kwh, rate, monthly_cost, total_watts, suggestions = dashboard_data(db)
        rows = db.execute('SELECT * FROM appliances ORDER BY wattage * hours_per_day * quantity DESC').fetchall()
    appliance_usage = appliance_usage_data(rows)
    max_appliance_kwh = max((item['monthly_kwh'] for item in appliance_usage), default=0)
    chart_data = monthly_chart_data(periods, appliance_usage)
    return render_template('reports.html', periods=periods, appliances=rows,
        appliance_usage=appliance_usage, max_appliance_kwh=max_appliance_kwh,
        estimated_kwh=estimated_kwh, monthly_kwh=monthly_kwh, rate=rate, monthly_cost=monthly_cost, latest_period=latest_period,
        **chart_data)


@app.route('/chart/monthly.png')
def monthly_chart():
    # Matplotlib chart generated from recorded meter intervals.
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    with db_conn() as db:
        monthly = {}
        for period in meter_periods(db):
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
    with db_conn() as db: rows = db.execute('SELECT name,category,wattage,hours_per_day,quantity FROM appliances ORDER BY name').fetchall()
    output = io.StringIO(); writer = csv.writer(output); writer.writerow(['Appliance','Category','Wattage (W)','Hours per day','Quantity'])
    writer.writerows([tuple(r) for r in rows])
    return send_file(io.BytesIO(output.getvalue().encode('utf-8-sig')), mimetype='text/csv', as_attachment=True, download_name='wattwise-appliances.csv')


@app.route('/health')
def health(): return jsonify(status='ok')


@app.context_processor
def inject_globals(): return {'today': date.today().isoformat(), 'current_year': date.today().year}

init_db()
if __name__ == '__main__':
    # Use a configurable localhost port. Port 5000 can be reserved by
    # Windows or another application on some machines.
    host = os.environ.get('WATTWISE_HOST', '127.0.0.1')
    port = int(os.environ.get('PORT', os.environ.get('WATTWISE_PORT', '8000')))
    app.run(host=host, port=port, debug=False, use_reloader=False)
