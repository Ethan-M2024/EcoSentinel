# Development Guide

## Setup

```bash
git clone <repo>
cd EcoSentinel
pip install -r requirements.txt
```

Python ≥ 3.10. The heavyweight dependencies (rasterio/GDAL) install cleanly
from wheels on macOS/Linux; on Apple Silicon, conda-forge also works well.

No accounts or API keys are required for any data source. Optional email
alerts use SMTP settings — copy `.env.example` to `.env` and fill the
`ECOSENTINEL_SMTP_*` values.

## Running

| Command | What |
|---|---|
| `./run_web.sh` | Web app + API at :8000 (opens browser when ready) |
| `./run_api.sh` | API only, with auto-reload |
| `./run_dashboard.sh` | Optional Streamlit analytics dashboard at :8501 |
| `./run_watchtower_check.sh` | One headless monitor check (for cron) |

CLI equivalents: `python -m ecosentinel.cli api|dashboard|init-db|check-monitors|search-scenes|train-classifier`
(with `PYTHONPATH=src`), or `pip install -e .` for the `ecosentinel` entry point.

## Tests

```bash
pytest          # 171 tests, fully offline, ~8 s
pytest tests/test_api_core.py -v        # one suite
pytest -k watchtower                    # by keyword
```

Layout:

| File | Covers |
|---|---|
| `test_indices*.py` | Spectral index math |
| `test_preprocess.py` | Cloud masking, normalization, reshaping |
| `test_classifier.py` | Land-cover Random Forest |
| `test_carbon.py` | Biomass/carbon model |
| `test_change_detection.py` | Change engine + severity |
| `test_watchtower.py` | Monitor logic (imagery mocked) |
| `test_database.py` / `test_cache.py` | Persistence layers |
| `test_stac_helpers.py` | Tile selection, hillshade, masks |
| `test_api_*.py` | Every REST route via TestClient, network mocked |

Conventions (see `tests/conftest.py`): every test gets an isolated DuckDB +
cache dir automatically; `mock_imagery` patches all network calls in the
analysis routes; `FakeScene`/`synth_dataset` build georeferenced fixtures.
Tests must never touch the network.

## Configuration

`ecosentinel/config.py` reads environment / `.env` with the `ECOSENTINEL_`
prefix: `DB_PATH`, `DATA_DIR`, `STAC_URL`, `API_HOST`, `API_PORT`,
`SMTP_HOST/PORT/USER/PASS/FROM`.

## Adding things

**A new spectral index:** implement in `processing/indices.py`, register in
`INDEX_FUNCS`/`INDEX_STYLE`/`_bands_for_index` (`api/routes/analysis.py`),
add the `<option>` in `web/static/index.html`, and a math test.

**A new data source:** follow the pattern in `ingestion/stac_client.py` —
a search function returning `Scene` objects and a loader returning
`(array, bounds)`. Wire a route + a mocked API test.

**A new route:** schema in `api/schemas.py`, route in `api/routes/`, tests in
`tests/test_api_*.py` covering the happy path, validation 422s, and the
empty-data 404.

## Gotchas

- Browser caches `app.js` aggressively — hard-refresh (Cmd+Shift+R) after
  frontend edits.
- `s3://` DEM assets need `AWS_NO_SIGN_REQUEST=YES` (set automatically on
  import of `stac_client`).
- The USGS National Map API is flaky under rapid calls; the client retries
  with backoff.
- DuckDB allows one writer process — don't run two servers on one DB file.
