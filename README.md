# WattWise — CS-03 Household Electricity Usage Tracker and Bill Estimator

A responsive Flask + SQLite application for recording household appliances, logging cumulative electricity meter readings, maintaining effective-dated electricity rates, estimating bills, reviewing monthly usage and viewing energy-saving suggestions.

## Requirements
- Python 3.10+
- pip

## Run locally (Windows)
1. Extract the project ZIP.
2. Open the extracted `wattwise` folder in VS Code.
3. Open Terminal in that folder.
4. Create a virtual environment:
   ```powershell
   py -m venv .venv
   .venv\Scripts\activate
   ```
5. Install packages:
   ```powershell
   pip install -r requirements.txt
   ```
6. Start the application:
   ```powershell
   python app.py
   ```
7. Open `http://127.0.0.1:5000` in a browser.

## Run on macOS / Linux
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```
Then open `http://127.0.0.1:5000`.

## Run tests
```bash
pytest -q
```

## Features
- Appliance CRUD (name, wattage, daily hours, quantity, category)
- Appliance-based monthly energy estimate: watts × hours/day × quantity × 30 ÷ 1,000
- Cumulative meter reading history with chronological validation
- Meter-to-meter kWh consumption calculations
- Effective-dated electricity rate history
- Bill estimate using latest meter interval when available, otherwise appliance estimate
- Shared interactive monthly consumption chart on Overview and Reports, with a kWh scale, hover values, and clickable month details
- Month details include meter intervals and top appliance estimates based on current settings, not historical appliance data
- Appliance search, category filters, sorting, and filter-aware pagination
- Searchable and sortable data tables
- Live monthly-use preview when adding an appliance
- Rule-based energy-saving suggestions based on the highest estimated daily users
- Appliance CSV export
- Responsive mobile and desktop UI

## Important setup note
The initial electricity rate is **₱13.2655/kWh as a sample value only**. Replace it with the rate applicable to your household bill under **Electricity rates**. The bill estimate is a simplified estimate and excludes fixed charges, taxes, adjustments, discounts and other provider-specific bill items.

## Data storage
SQLite database file `wattwise.db` is created automatically in the project folder on first run. Keep a backup of this file to preserve records.

## Technology
Python, Flask, SQLite, HTML, CSS, JavaScript for navigation, chart interactions, table search/sorting, and live appliance estimates, pytest. No Node.js backend.

## Access WattWise here:
https://watt-wise-pow4.onrender.com/

