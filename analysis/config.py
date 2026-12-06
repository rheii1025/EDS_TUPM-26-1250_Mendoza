"""Central configuration for the research pipeline.

Nothing secret lives here. Change the values in the "Dataset and unique filter"
section if the instructor approves a different dataset or subset.
"""
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# ---- Folders -----------------------------------------------------------------
DATA_RAW_DIR = BASE_DIR / "data" / "raw"        # original dataset (never modified)
DATA_CLEAN_DIR = BASE_DIR / "data" / "cleaned"  # cleaned, filtered subset
OUT_DIR = BASE_DIR / "outputs"
OUT_STATIC = OUT_DIR / "static"                 # static graphs (PNG)
OUT_ANIM = OUT_DIR / "animations"               # playable animations (HTML)
OUT_TABLES = OUT_DIR / "tables"                 # numerical results and cleaning summary
SUMMARY_FILE = OUT_TABLES / "summary.json"

# ---- Project identity --------------------------------------------------------
PROJECT_TITLE = "Grid Frequency Volatility Analytics: Peak versus Overnight Demand in Great Britain"
TOPIC_ID = "GRD-03"
TOPIC_NAME = "Grid Frequency Volatility"
PILLAR = "Pillar 10: Smart Grid and Power Telemetry"
STUDENT_NAME = "Rheiver John D. Mendoza"
STUDENT_ID = "TUPM-26-1250"
SECTION = "BSECE-1C"
COURSE = "Computer Programming 1, Technological University of the Philippines Manila"
RESEARCH_QUESTION = (
    "Does short-term grid frequency volatility differ between the evening peak-demand "
    "window and the overnight low-demand window, and how are mean frequency deviation "
    "and volatility related?"
)

# ---- Dataset and unique filter -----------------------------------------------
DATASET_FILENAME = "fnew-2026-1.csv"
DATASET_SOURCE = "System Frequency, National Energy System Operator (NESO), Great Britain"
DATASET_URL = "https://www.neso.energy/data-portal/system-frequency-data"
DATASET_LICENSE = "NESO Open Data Licence"
DATASET_NOTE = "Measured system frequency, 1-second interval, timestamps in GMT."

# Column names are detected by name first, then by position (1st = time, 2nd = frequency).
TIME_COLUMN_CANDIDATES = ("dtm", "datetime", "timestamp", "time", "date")
FREQ_COLUMN_CANDIDATES = ("f", "frequency", "freq", "frequency_hz", "hz")

NOMINAL_HZ = 50.0
VALID_RANGE_HZ = (45.0, 55.0)      # readings outside this range are treated as invalid

FILTER_START = "2026-01-05"        # first day kept (inclusive)
FILTER_END = "2026-01-20"          # last day kept (inclusive); 16 days
# Comparison groups: name -> (start_hour, end_hour) with the end hour excluded.
GROUPS = {"Peak": (16, 20), "Overnight": (1, 5)}
GROUP_LABELS = {"Peak": "Peak (16:00-20:00)", "Overnight": "Overnight (01:00-05:00)"}
GROUP_COLORS = {"Peak": "#D55E00", "Overnight": "#0072B2"}   # colour-blind-safe pair

# ---- Statistics conventions --------------------------------------------------
DDOF = 1                 # sample variance and standard deviation (divide by n - 1)
IQR_FACTOR = 1.5         # IQR outlier rule: outside [Q1 - 1.5 IQR, Q3 + 1.5 IQR]
MIN_OBS_1MIN = 30        # minimum valid seconds for a 1-minute window to be used
MIN_OBS_10MIN = 300      # minimum valid seconds for a 10-minute window to be used
MIN_ROWS_REQUIRED = 1000 # minimum cleaned rows for the analysis to run
MIN_ROWS_PER_GROUP = 500
PREVIEW_ROWS = 10
