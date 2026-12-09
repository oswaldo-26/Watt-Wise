import json
import re
import pytest
import app as wattwise

@pytest.fixture()
def client(tmp_path, monkeypatch):
    db = tmp_path / 'test.db'
    monkeypatch.setattr(wattwise, 'DB_PATH', db)
    wattwise.init_db()
    wattwise.app.config.update(TESTING=True)
    with wattwise.app.test_client() as client:
        yield client


def test_dashboard_loads(client):
    response = client.get('/')
    assert response.status_code == 200
    assert b'WattWise' in response.data


def test_header_navigation_shows_page_links_and_active_page(client):
    response = client.get('/rates')
    assert response.status_code == 200
    assert b'aria-label="Page navigation"' in response.data
    for path in (b'href="/"', b'href="/appliances"', b'href="/readings"', b'href="/rates"', b'href="/reports"'):
        assert path in response.data
    assert b'aria-current="page">Electricity rates</a>' in response.data


def test_add_appliance_and_estimate(client):
    response = client.post('/appliances', data={'name':'Electric fan','wattage':'75','hours_per_day':'8','quantity':'2','category':'Cooling'}, follow_redirects=True)
    assert response.status_code == 200
    with wattwise.db_conn() as db:
        assert db.execute('SELECT COUNT(*) FROM appliances').fetchone()[0] == 1
        assert wattwise.appliance_estimate(db) == 36.0


def test_appliances_page_has_card_layout_and_add_modal(client):
    response = client.post('/appliances', data={'name':'Electric fan','wattage':'75','hours_per_day':'8','quantity':'2','category':'Cooling'}, follow_redirects=True)
    assert b'appliance-card-grid' in response.data
    assert b'appliance-card' in response.data
    assert b'applianceModal' in response.data
    assert b'id="openApplianceModal"' in response.data


def test_appliances_pagination_shows_six_per_page(client):
    with wattwise.db_conn() as db:
        db.executemany(
            'INSERT INTO appliances(name,wattage,hours_per_day,quantity,category) VALUES(?,?,?,?,?)',
            [(f'Appliance {i}', 100, 1, 1, 'Other') for i in range(1, 8)]
        )

    first_page = client.get('/appliances')
    assert first_page.data.count(b'class="appliance-card"') == 6
    assert b'Showing 1\xe2\x80\x936 of 7' in first_page.data
    assert b'Appliance 7' not in first_page.data

    second_page = client.get('/appliances?page=2')
    assert second_page.data.count(b'class="appliance-card"') == 1
    assert b'Appliance 7' in second_page.data
    assert b'Showing 7\xe2\x80\x937 of 7' in second_page.data


def test_appliance_search_category_and_sort_filters_all_pages(client):
    with wattwise.db_conn() as db:
        db.executemany(
            'INSERT INTO appliances(name,wattage,hours_per_day,quantity,category) VALUES(?,?,?,?,?)',
            [
                ('Portable fan', 75, 8, 2, 'Cooling'),
                ('Ceiling fan', 50, 5, 1, 'Cooling'),
                ('Blender', 300, 1, 1, 'Kitchen'),
            ]
        )

    response = client.get('/appliances?q=fan&category=Cooling&sort=monthly_use&direction=desc')
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert '2 of 3 appliances' in html
    assert html.count('class="appliance-card"') == 2
    assert html.index('Portable fan') < html.index('Ceiling fan')
    assert 'Blender' not in html
    assert 'value="fan"' in html
    assert 'value="Cooling" selected' in html

    no_matches = client.get('/appliances?q=not-found')
    assert b'No appliances match these filters' in no_matches.data
    assert b'Your appliance list is empty' not in no_matches.data


def test_appliance_filters_are_applied_before_pagination_and_preserved(client):
    with wattwise.db_conn() as db:
        db.executemany(
            'INSERT INTO appliances(name,wattage,hours_per_day,quantity,category) VALUES(?,?,?,?,?)',
            [(f'Fan {index}', 50 + index, 2, 1, 'Cooling') for index in range(1, 8)]
        )
        db.execute(
            'INSERT INTO appliances(name,wattage,hours_per_day,quantity,category) VALUES(?,?,?,?,?)',
            ('Kitchen fan', 100, 2, 1, 'Kitchen')
        )

    first_page = client.get('/appliances?q=fan&category=Cooling&sort=monthly_use&direction=desc')
    assert b'Showing 1\xe2\x80\x936 of 7' in first_page.data
    assert b'Kitchen fan' not in first_page.data
    assert b'q=fan&amp;category=Cooling&amp;sort=monthly_use&amp;direction=desc' in first_page.data

    second_page = client.get('/appliances?q=fan&category=Cooling&sort=monthly_use&direction=desc&page=2')
    assert b'Showing 7\xe2\x80\x937 of 7' in second_page.data
    assert b'Fan 1' in second_page.data


def test_meter_reading_interval(client):
    client.post('/readings', data={'reading_date':'2026-12-01','reading_kwh':'1000','note':''})
    client.post('/readings', data={'reading_date':'2026-12-31','reading_kwh':'1125.5','note':''})
    with wattwise.db_conn() as db:
        periods = wattwise.meter_periods(db)
    assert len(periods) == 1
    assert periods[0]['kwh'] == 125.5


def test_reject_decreasing_meter_reading(client):
    client.post('/readings', data={'reading_date':'2026-12-01','reading_kwh':'1000','note':''})
    response = client.post('/readings', data={'reading_date':'2026-12-02','reading_kwh':'900','note':''}, follow_redirects=True)
    assert b'must not be lower' in response.data
    with wattwise.db_conn() as db:
        assert db.execute('SELECT COUNT(*) FROM meter_readings').fetchone()[0] == 1


def test_rate_effective_date(client):
    client.post('/rates', data={'effective_date':'2026-12-10','rate_per_kwh':'13.25'})
    with wattwise.db_conn() as db:
        assert wattwise.current_rate(db, '2026-12-10') == 13.25


def test_reports_visualizes_estimated_appliance_usage(client):
    with wattwise.db_conn() as db:
        db.executemany(
            'INSERT INTO appliances(name,wattage,hours_per_day,quantity,category) VALUES(?,?,?,?,?)',
            [
                ('High use appliance', 200, 2, 1, 'Other'),
                ('Low use appliance', 100, 1, 1, 'Other'),
            ]
        )

    response = client.get('/reports')
    assert response.status_code == 200
    assert b'appliance-usage-chart' in response.data
    assert b'High use appliance' in response.data
    assert b'12.00' in response.data
    assert b'width:100.00%' in response.data
    assert b'Low use appliance' in response.data
    assert b'width:25.00%' in response.data


def test_monthly_chart_returns_png_for_meter_history(client):
    with wattwise.db_conn() as db:
        db.executemany(
            'INSERT INTO meter_readings(reading_date,reading_kwh) VALUES(?,?)',
            [('2026-01-01', 100), ('2026-02-01', 150)]
        )

    response = client.get('/chart/monthly.png')
    assert response.status_code == 200
    assert response.mimetype == 'image/png'
    assert response.data.startswith(b'\x89PNG\r\n\x1a\n')


def test_reports_month_bar_includes_meter_intervals_and_top_appliances(client):
    with wattwise.db_conn() as db:
        db.executemany(
            'INSERT INTO meter_readings(reading_date,reading_kwh) VALUES(?,?)',
            [
                ('2026-01-01', 1000),
                ('2026-02-01', 1100),
                ('2026-02-15', 1125),
                ('2026-03-01', 1300),
            ]
        )
        db.executemany(
            'INSERT INTO appliances(name,wattage,hours_per_day,quantity,category) VALUES(?,?,?,?,?)',
            [
                ('High use', 200, 2, 1, 'Other'),
                ('Medium use', 100, 2, 1, 'Other'),
                ('Low use', 100, 1, 1, 'Other'),
                ('Fourth place', 50, 1, 1, 'Other'),
            ]
        )

    response = client.get('/reports')
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'class="monthly-bar"' in html
    assert 'aria-controls="monthDetailsDialog"' in html
    assert 'id="monthDetailsDialog"' in html
    assert 'data-month="2026-02"' in html
    assert 'Show February 2026 details, 125.00 kilowatt-hours' in html
    assert '>250</span>' in html
    assert '>0</span>' in html
    data_script = re.search(
        r'<script id="monthDetailsData" type="application/json">(.*?)</script>',
        html
    )
    assert data_script
    month_data = json.loads(data_script.group(1))
    february = next(month for month in month_data if month['key'] == '2026-02')
    assert february['kwh'] == 125
    assert len(february['intervals']) == 2
    assert february['intervals'][0]['start_kwh'] == 1000
    assert february['intervals'][0]['end_kwh'] == 1100
    assert [item['name'] for item in february['top_appliances']] == [
        'High use', 'Medium use', 'Low use'
    ]


def test_dashboard_and_reports_share_monthly_chart_and_details(client):
    with wattwise.db_conn() as db:
        db.executemany(
            'INSERT INTO meter_readings(reading_date,reading_kwh) VALUES(?,?)',
            [
                ('2026-01-15', 1000),
                ('2026-02-01', 1050),
                ('2026-02-14', 1120),
                ('2026-03-01', 1200),
            ]
        )
        db.execute(
            'INSERT INTO appliances(name,wattage,hours_per_day,quantity,category) VALUES(?,?,?,?,?)',
            ('Refrigerator', 100, 2, 1, 'Kitchen')
        )

    dashboard = client.get('/').get_data(as_text=True)
    reports = client.get('/reports').get_data(as_text=True)
    chart_data_pattern = r'<script id="monthDetailsData" type="application/json">(.*?)</script>'
    dashboard_data = json.loads(re.search(chart_data_pattern, dashboard).group(1))
    reports_data = json.loads(re.search(chart_data_pattern, reports).group(1))

    assert dashboard.count('class="monthly-bar"') == 2
    assert reports.count('class="monthly-bar"') == 2
    assert 'id="monthDetailsDialog"' in dashboard
    assert 'id="monthDetailsDialog"' in reports
    assert [(month['key'], month['kwh']) for month in dashboard_data] == [
        ('2026-02', 120),
        ('2026-03', 80),
    ]
    assert dashboard_data == reports_data
