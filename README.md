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
6. Configure a stable session-signing key:
   ```powershell
   $env:SECRET_KEY = py -c "import secrets; print(secrets.token_hex(32))"
   ```
   Save the generated `SECRET_KEY` outside the repository and reuse it when restarting the app.
7. Start the application:
   ```powershell
   python app.py
   ```
8. Open `http://127.0.0.1:8000` and choose **Create an account**.

## Run on macOS / Linux
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
python app.py
```
Then open `http://127.0.0.1:8000` and choose **Create an account**.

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
- Personal monthly savings goals with selectable appliance actions linked from Overview suggestions
- Dedicated Weather & usage outlook page with an optional 7-day Open-Meteo forecast
- Schedule-based daily energy and cost estimates for registered Cooling-category appliances, highlighted alongside warm forecast days
- Appliance CSV export
- Responsive mobile and desktop UI

The weather planner requests browser location only after the user selects **Get my 7-day forecast**, rounds coordinates before sending them directly to Open-Meteo, and does not store location or change bill and meter calculations. Cooling-appliance estimates use saved appliance schedules, not predicted or measured future use; forecast days with a high of at least 30°C are marked as potentially warm. Open-Meteo's free API is intended for non-commercial use; see [its usage terms](https://open-meteo.com/en/pricing).

## RESTful API

The API provides JSON CRUD for appliances, cumulative meter readings, and effective-dated electricity rates. The Appliances page uses the appliance API for creating and deleting records; existing HTML form routes remain available as a fallback. All tracker pages and API endpoints require a signed-in account; login, static assets, and `/health` are public. API clients use the session cookie established through `/login`; include the CSRF token from the authenticated page's `<meta name="csrf-token">` in the `X-CSRF-Token` header for `POST`, `PUT`, and `DELETE`. All write requests require `Content-Type: application/json`. `PUT` replaces the complete resource representation.

| Method | Path | Description | Request body | Sample response | Access |
|---|---|---|---|---|---|
| GET | `/api/appliances` | List appliances | — | `200 {"appliances":[{"id":1,"name":"Fan","wattage":75.0,"hours_per_day":8.0,"quantity":1,"category":"Cooling","created_at":"2026-12-10 08:00:00"}]}` | Signed-in account |
| GET | `/api/appliances/<id>` | Get one appliance | — | `200 {"appliance":{"id":1,"name":"Fan","wattage":75.0,"hours_per_day":8.0,"quantity":1,"category":"Cooling","created_at":"2026-12-10 08:00:00"}}` | Signed-in account |
| POST | `/api/appliances` | Create appliance | `{"name":"Fan","wattage":75,"hours_per_day":8,"quantity":1,"category":"Cooling"}` | `201 {"appliance":{"id":1,"name":"Fan","wattage":75.0,"hours_per_day":8.0,"quantity":1,"category":"Cooling","created_at":"2026-12-10 08:00:00"}}` plus `Location` header | Signed-in account; CSRF header |
| PUT | `/api/appliances/<id>` | Replace appliance | Same fields as create | `200 {"appliance":{"id":1,"name":"Ceiling fan","wattage":75.0,"hours_per_day":8.0,"quantity":1,"category":"Cooling","created_at":"2026-12-10 08:00:00"}}` | Signed-in account; CSRF header |
| DELETE | `/api/appliances/<id>` | Delete appliance | — | `204` with an empty body | Signed-in account; CSRF header |
| GET | `/api/readings` | List readings, newest first | — | `200 {"readings":[{"id":1,"reading_date":"2026-11-01","reading_kwh":1000.0,"note":""}]}` | Signed-in account |
| GET | `/api/readings/<id>` | Get one reading | — | `200 {"reading":{"id":1,"reading_date":"2026-11-01","reading_kwh":1000.0,"note":""}}` | Signed-in account |
| POST | `/api/readings` | Create reading | `{"reading_date":"2026-11-01","reading_kwh":1000,"note":"Start"}` | `201 {"reading":{"id":1,"reading_date":"2026-11-01","reading_kwh":1000.0,"note":"Start"}}` plus `Location` header | Signed-in account; CSRF header |
| PUT | `/api/readings/<id>` | Replace reading | Same fields as create | `200 {"reading":{"id":1,"reading_date":"2026-11-01","reading_kwh":1050.0,"note":"Updated"}}` | Signed-in account; CSRF header |
| DELETE | `/api/readings/<id>` | Delete reading | — | `204` with an empty body | Signed-in account; CSRF header |
| GET | `/api/rates` | List rates, newest first | — | `200 {"rates":[{"id":1,"effective_date":"2026-11-01","rate_per_kwh":13.2655}]}` | Signed-in account |
| GET | `/api/rates/<id>` | Get one rate | — | `200 {"rate":{"id":1,"effective_date":"2026-11-01","rate_per_kwh":13.2655}}` | Signed-in account |
| POST | `/api/rates` | Create rate | `{"effective_date":"2026-11-01","rate_per_kwh":13.2655}` | `201 {"rate":{"id":1,"effective_date":"2026-11-01","rate_per_kwh":13.2655}}` plus `Location` header | Signed-in account; CSRF header |
| PUT | `/api/rates/<id>` | Replace rate | Same fields as create | `200 {"rate":{"id":1,"effective_date":"2026-11-01","rate_per_kwh":13.5}}` | Signed-in account; CSRF header |
| DELETE | `/api/rates/<id>` | Delete rate; the final saved rate cannot be deleted | — | `204` with an empty body; `409` if it is the last rate | Signed-in account; CSRF header |

Validation errors return `400`, missing resources return `404`, and duplicate dates, out-of-order meter readings, or attempts to remove the last rate return `409`. Errors use `{"error":"..."}`. For example, `POST /api/appliances` with a zero wattage returns `400 {"error":"Wattage must be greater than 0."}`.

## Authentication

The login screen includes a **Use demo account** button with sample appliances,
meter readings, and a reference electricity rate. It creates the isolated
`demo` account on first use; credentials are `demo` / `demo123456789`.

Users can create an account from the sign-in page. Appliances, meter readings, and rates are isolated by account. The first account adopts any existing records from before account ownership; later accounts start with empty records and their own default electricity rate. There is no role hierarchy; each account controls its own records.

```powershell
python -m flask --app app create-user <username>
python -m flask --app app set-password <username>
```

The CLI commands are optional account-management alternatives; Flask initializes the SQLite schema automatically. Usernames are 3–32 letters, numbers, dots, underscores, or hyphens. Passwords must be 12–128 characters; Werkzeug stores a salted password hash, not the password. Login uses a signed session cookie with `HttpOnly` and `SameSite=Lax`; state-changing form and API requests require a CSRF token. Configure a stable, unpredictable `SECRET_KEY` in the environment. For HTTPS deployments, set `WATTWISE_COOKIE_SECURE=1`. Keep the app behind HTTPS and do not expose the Flask development server directly to the internet.

## AI energy planner (Gemini)
The **Energy planner** page includes an account-saved monthly savings goal and selectable appliance actions based on the same estimates shown in Overview. Its optional chatbot helps plan electricity use (saving plans, daily schedules, and which appliance to cut first) using the Google Gemini API and the signed-in account's appliances, meter intervals and rate.

1. Create a free API key at [Google AI Studio](https://aistudio.google.com/apikey).
2. Set it in the environment before starting the app (never commit it):
   ```powershell
   $env:GEMINI_API_KEY = "your-key-here"
   python app.py
   ```
   On Render, add `GEMINI_API_KEY` under **Environment**.
3. Optional: `GEMINI_MODEL` picks another model (default `gemini-3.5-flash-lite`, which answers in a few seconds). If the model is busy or slow, the app automatically retries with `gemini-3.1-flash-lite`.

The key stays on the server; the browser calls `POST /api/assistant` (login and CSRF token required), and the server calls Gemini. Each account can ask 20 questions per 10 minutes. The username and password are never sent to Gemini. Without a key the page still loads and explains how to set it up.

## Important setup note
The initial electricity rate is **₱13.2655/kWh as a sample value only**. Replace it with the rate applicable to your household bill under **Electricity rates**. The bill estimate is a simplified estimate and excludes fixed charges, taxes, adjustments, discounts and other provider-specific bill items.

## Data storage
SQLite database file `wattwise.db` is created automatically in the project folder on first run. Keep a backup of this file to preserve accounts and their records.

## Technology
Python, Flask, SQLite, HTML, CSS, JavaScript for navigation, chart interactions, table search/sorting, and live appliance estimates, pytest. No Node.js backend.

## Access WattWise here:
https://watt-wise-pow4.onrender.com/

