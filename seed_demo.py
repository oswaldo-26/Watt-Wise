"""Insert realistic Filipino household demo data into WattWise.

Safe to run more than once: existing appliance and meter-reading records are
left untouched. The script only seeds a table when that table is empty.
"""
from datetime import date
import sqlite3

import app as wattwise

DEMO_RATE = 13.2655  # CENPELCO residential rate shown by the user; VAT-exclusive
RATE_EFFECTIVE_DATE = "2026-11-01"

APPLIANCES = [
    ("Split-type air conditioner", 900, 6.0, 1, "Cooling"),
    ("Two-door refrigerator", 120, 24.0, 1, "Kitchen"),
    ("Electric fan", 55, 10.0, 2, "Cooling"),
    ("Rice cooker", 700, 1.2, 1, "Kitchen"),
    ("LED lights", 9, 5.0, 6, "Lighting"),
    ("LED television", 80, 4.0, 1, "Entertainment"),
    ("Laptop", 65, 5.0, 1, "Electronics"),
    ("Washing machine", 500, 0.22, 1, "Laundry"),
]

# Cumulative meter readings (kWh). Intervals are plausible household totals:
# 292.5 kWh in October, 305.5 kWh in November, then 92 kWh over 9 days in Dec.
READINGS = [
    ("2026-10-01", 8450.0, "Demo opening meter reading"),
    ("2026-10-31", 8742.5, "Demo end-of-October reading"),
    ("2026-11-30", 9048.0, "Demo end-of-November reading"),
    ("2026-12-09", 9140.0, "Demo latest reading"),
]


def seed_demo_data():
    wattwise.init_db()
    with wattwise.db_conn() as db:
        user = db.execute('SELECT id FROM users ORDER BY id LIMIT 1').fetchone()
        if user is None:
            raise RuntimeError('Create a WattWise account before seeding demo data.')
        user_id = user['id']

        # Keep the requested November reference rate and make it active for
        # the current December demo period as well. Only replace the app's
        # untouched original ₱12.00 placeholder; preserve other user rates.
        db.execute(
            "INSERT INTO rates(user_id,effective_date,rate_per_kwh) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id,effective_date) DO UPDATE SET rate_per_kwh=excluded.rate_per_kwh",
            (user_id, RATE_EFFECTIVE_DATE, DEMO_RATE),
        )
        db.execute(
            "UPDATE rates SET rate_per_kwh=? WHERE user_id=? AND effective_date='2026-12-01' AND rate_per_kwh=12.0",
            (DEMO_RATE, user_id),
        )

        appliance_count = db.execute(
            "SELECT COUNT(*) FROM appliances WHERE user_id=?", (user_id,)
        ).fetchone()[0]
        if appliance_count == 0:
            db.executemany(
                "INSERT INTO appliances(user_id,name,wattage,hours_per_day,quantity,category) "
                "VALUES(?,?,?,?,?,?)",
                [(user_id, *appliance) for appliance in APPLIANCES],
            )
            print(f"Added {len(APPLIANCES)} sample appliances.")
        else:
            print(f"Kept existing appliance records ({appliance_count}); no appliance samples added.")

        reading_count = db.execute(
            "SELECT COUNT(*) FROM meter_readings WHERE user_id=?", (user_id,)
        ).fetchone()[0]
        if reading_count == 0:
            db.executemany(
                "INSERT INTO meter_readings(user_id,reading_date,reading_kwh,note) "
                "VALUES(?,?,?,?)",
                [(user_id, *reading) for reading in READINGS],
            )
            print(f"Added {len(READINGS)} sample meter readings.")
        else:
            print(f"Kept existing meter readings ({reading_count}); no meter samples added.")

        print(f"CENPELCO residential reference rate set to ₱{DEMO_RATE:.4f}/kWh (VAT-exclusive).")


if __name__ == "__main__":
    seed_demo_data()
    print("Demo data setup complete. Start the app with: python app.py")
