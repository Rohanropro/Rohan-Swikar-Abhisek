# FLORA — Nepal Crop & Climate Analytics

A Flask + MySQL/SQLite + Chart.js project for Nepal crop production and climate analysis. Public users can explore annual crop trends, switch between actual values and relative index views, compare ecological regions, provinces and districts, review rainfall/temperature/humidity/solar observations, use an interactive district map, and download filtered results as CSV. Authorized administrators can manage the records.

## 1. Requirements
- Python 3.10 or newer
- MySQL 8.x (optional; SQLite is used automatically if MySQL is unavailable)
- MySQL Workbench (optional)
- Internet connection for the Chart.js and Leaflet CDNs used by charts and the district map

## 2. Optional: Import the database into MySQL

The app uses MySQL when it can connect. If MySQL is not installed or running, it builds a local SQLite copy from the included SQL export and serves the bundled data automatically.
1. Open MySQL Workbench and connect to your local MySQL server.
2. Select **Server → Data Import** (or open the included SQL file and execute it).
3. Import `database/NepalAgriculture.sql`.
4. The SQL export creates/uses the database `nepalagriculture` (lowercase).

## 3. Configure the connection
1. Copy `.env.example` and rename the copy to `.env`.
2. Set `DB_USER` and `DB_PASSWORD` to your MySQL login if using MySQL.
3. Set `FLORA_SECRET_KEY` to a long random secret and keep it stable between restarts.
4. Keep `DB_NAME=nepalagriculture` unless you deliberately renamed the database.

Example:
```env
DB_HOST=localhost
DB_PORT=3306
DB_USER=root
DB_PASSWORD=your_mysql_password
DB_NAME=nepalagriculture
FLORA_SECRET_KEY=use_a_long_random_value
```

## 4. Install and run (Windows PowerShell)
Open PowerShell in this project folder:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python app.py
```

Open **http://127.0.0.1:5000** in your browser.

The default DB_BACKEND setting is auto: MySQL is preferred when it is available, with SQLite used as a fallback. Set DB_BACKEND=mysql to require MySQL or DB_BACKEND=sqlite to always use the bundled local dataset.

## 5. Deploy from GitHub

GitHub Pages only serves static files and cannot run this Flask app. This project includes `render.yaml` for deploying the Flask server from a GitHub repository to Render:

1. Push this project to a GitHub repository.
2. In Render, choose **New → Blueprint**, connect the repository, and apply the settings in `render.yaml`.
3. After the first deploy, open the generated `onrender.com` address. Check `/api/health` if you want to confirm the server is responding.

The included Blueprint uses SQLite and the bundled SQL data so the public analytics pages can start without a separate database. Render's free service uses temporary file storage, so administrator changes to SQLite can be lost after a restart or redeploy. For persistent records, connect a MySQL database and set `DB_BACKEND=mysql` plus the `DB_HOST`, `DB_PORT`, `DB_USER`, `DB_PASSWORD`, and `DB_NAME` environment variables in Render. Never commit `.env` or put database passwords in this repository.

There is no default administrator account. To enable the admin console, create one against the deployed database with `python -m flask --app app create-admin` from a host shell.

## 6. Create an administrator locally

There is no default administrator account. In the activated virtual environment and project folder, run:

```powershell
python -m flask --app app create-admin
```

Enter a username and a password of at least 12 characters when prompted. Open `/admin` to sign in. Passwords are stored as one-way hashes. To reset from the project terminal, run `python -m flask --app app reset-admin-password`. Optional web recovery can be enabled by setting `ADMIN_RESET_TOKEN` in `.env`; without it, recovery is available only from the terminal.

The first application connection adds a province table and assigns districts to Nepal's seven provinces. These schema changes are applied to existing MySQL and SQLite databases. District assignments follow the [National Statistics Office Population Atlas of Nepal 2021](https://giwmscdnone.gov.np/media/pdf_upload/Population%20Atlas%20of%20Nepal_szjjvc5.pdf).

If PowerShell blocks activation, run this once in the same terminal:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

## 7. Check the database
Open these URLs after starting Flask:
- `http://127.0.0.1:5000/api/health` — backend status
- `http://127.0.0.1:5000/api/db-test` — active database backend and visible table names
- `http://127.0.0.1:5000/api/dashboard/summary` — real production totals

A successful `/api/db-test` response should show the active backend and the core tables, including `administrator`, `climaterecord`, `crop`, `district`, `ecologicalregion`, `province`, and `productionrecord`.

## Data notes
- Production uses the supplied schema: `productionrecord`, `crop`, `district`, and `ecologicalregion`.
- Production is measured in metric tonnes; cultivated area is hectares. Yield is shown in kg/hectare.
- Climate source observations are monthly. Annual rainfall is calculated by summing monthly rainfall per district/year; annual temperature is the average of monthly mean temperatures.
- Annual climate summaries also include mean humidity and solar radiation where source values are available. Environmental comparisons match production and climate by district and Nepali calendar year.
- Annual trend charts include a relative index view. The first non-zero year is set to 100 so users can compare percentage movement when raw values make small changes hard to see. Switch back to actual values to read totals and units.
- The seven-province district assignment is added by the application migration. An administrator can maintain crop, province, ecological region, district, production and monthly climate records from the admin console.
- The interactive map uses district boundaries from [Open Knowledge Nepal LocalBoundaries](https://localboundries.oknp.org/about/), licensed CC BY 4.0. Attribution is displayed below the map.
- The supplied climate data has no records for Bara. The district still appears in production analysis.
- The production table contains no season column. The project therefore supports annual analysis only and does not fabricate seasonal values.
- Yield prediction is a basic regression using historical annual yield, rainfall and mean temperature. Future rainfall and temperature may be supplied; blank inputs use the recent matched-year average. It is an estimate, not a validated forecast.
- Database indexes support the main year/location filters. The three-second performance target still depends on the user's machine and MySQL/SQLite configuration; no benchmark result is claimed here.

## Project structure
```text
Flora_Submission_Ready/
├── app.py
├── requirements.txt
├── render.yaml
├── .env.example
├── README.md
├── database/
│   ├── NepalAgriculture.sql
│   ├── migrations.py
│   └── sqlite_fallback.py
├── static/
│   ├── admin.js
│   ├── style.css
│   ├── script.js
│   └── data/
│       ├── nepal_districts.geojson
│       └── README.md
├── templates/
│   ├── admin.html
│   ├── index.html
│   └── portal.html
```
