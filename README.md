# Engineering Data Analytics Web Application (GRD-03)

**Grid Frequency Volatility Analytics: Peak versus Overnight Demand in Great Britain**

- Student: Rheiver John D. Mendoza (TUPM-26-1250), BSECE-1C
- Course: Computer Programming 1, Technological University of the Philippines Manila (Instructor: Engr. Gilfred Allen M. Madrigal)
- Topic ID: **GRD-03**, Pillar 10 Smart Grid and Power Telemetry, Concept 03 Grid Frequency Volatility

A Flask web application with accounts (sign up, sign in, sign out) and a protected research dashboard. A Python pipeline loads the
dataset, applies a unique filter, cleans the data, computes statistics with NumPy and produces three static graphs and two playable animations.

## Dataset

| Item | Value |
|---|---|
| Source | System Frequency, National Energy System Operator (NESO), Great Britain |
| URL | https://www.neso.energy/data-portal/system-frequency-data |
| File used | `fnew-2026-1.csv` (January 2026, monthly CSV) |
| Licence | NESO Open Data Licence (check the licence page for the attribution terms) |
| Variables | timestamp in GMT and system frequency in Hz, one reading per second |
| Derived | deviation from 50 Hz (mHz), rate of change (mHz/s), 1-minute and 10-minute volatility (std, mHz) |

**Unique filter (applied in Python, `analysis/pipeline.py`, stage 3):** keep 2026-01-05 to 2026-01-20 (16 days), then keep only two daily windows,
**Peak 16:00-20:00** and **Overnight 01:00-05:00** (GMT). These two windows are the comparison groups. Cleaning (missing, duplicate and invalid-range removal) is applied after the filter.

### Getting the data (exact steps)

1. Open the NESO page above and find `fnew-2026-1.csv`.
2. Download it and save it as `data/raw/fnew-2026-1.csv` (do not edit it).
3. If your instructor approves another file or period, change `DATASET_FILENAME`, `FILTER_START` and `FILTER_END` in `analysis/config.py`.

The raw file is large, so `.gitignore` excludes `data/raw/*.csv`. The cleaned subset (`data/cleaned/cleaned_subset.csv`) is included in the repository.

## What was retained from Laboratory Activity 10, and what is new

Retained: Flask app structure (`app.py`, `models.py`, `forms.py`), Jinja2 templates with a shared `base.html`, Flask-WTF validated forms,
Flask-SQLAlchemy with SQLite, Flask-Login sessions, password hashing, flash messages, 404 handler, the TUP logo and the protected-page pattern.

New: password confirmation and stronger validation, POST + CSRF sign-out, animated Sign Up / Sign In / Sign Out pages, secret key kept outside the code,
the `analysis/` package (load, standardize, filter, clean, analyze, visualize, export), the research dashboard, dataset view, protected output files and downloads.

## Setup (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

macOS/Linux: `source .venv/bin/activate`.

### Secret key and database

- The secret key is **not** in the source code. Either copy `.env.example` to `.env` and put your own long random value in `SECRET_KEY`,
  or do nothing: on first start the app generates a random key and stores it in `instance/secret_key.txt` (ignored by Git).
- The account database (`instance/app.db`) is created empty automatically on first start. No user accounts are included in the repository.

### Run

```powershell
python app.py
```

Open http://127.0.0.1:5000 in a browser.

## Using the application

1. **Create an account:** Sign Up, enter an email, a password (8+ characters with a letter and a number) and confirm it.
2. **Sign in:** you are taken to the protected Research Dashboard.
3. **Regenerate the analysis:** press **Run Analysis**. It reads `data/raw/fnew-2026-1.csv` and rebuilds every table, graph and animation
   (about 10-20 seconds). You can also run `python main.py` in the terminal.
4. **Play the animations:** use Play and Pause under each animation (Slower / Faster change the speed; the slider selects a frame).
5. **Sign out:** press Sign Out (a POST request with a CSRF token). The animated confirmation page links back to Sign In, and opening a protected URL directly asks you to sign in again.

## Folder structure

```
app.py, models.py, forms.py     Flask application, account model, validated forms
main.py                         optional command-line pipeline runner
analysis/                       config, pipeline (load/standardize/filter/clean/analyze), stats (NumPy), visuals
templates/, static/             Jinja2 pages, CSS (public assets only)
data/raw/                       original dataset (not committed; see above)
data/cleaned/                   cleaned, filtered subset
outputs/static/                 three static graphs (PNG), served only to signed-in users
outputs/animations/              two playable animations (HTML), served only to signed-in users
outputs/tables/                  numerical results and cleaning summary (CSV and JSON)
```

## Known limitations

- One month and one power system: findings describe this sample only.
- One-second readings are autocorrelated, so the number of seconds overstates the number of independent observations.
- The groups are defined by clock time (GMT), not by measured demand.
- Correlation is association, not causation; statistical outliers are flagged, not removed, and are not automatically faults.
- Processing time was measured on one computer for one dataset size; scalability was not measured.
- Interface animations (login pages) are separate from the two data animations.
