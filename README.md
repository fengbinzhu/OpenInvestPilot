# OpenInvestPilot

This repository contains a static frontend snapshot of [OpenInvestPilot](https://openinvestpilot.ai/) from 2026-12-16. The page includes its CSS and JavaScript in `index.html`. The production Cloudflare analytics script has been omitted.

## Run locally

From the repository root, run the following with Python 3.

```sh
python -m http.server 8000 --bind 127.0.0.1
```

Open [http://127.0.0.1:8000/](http://127.0.0.1:8000/) and select **Try demo / Log in** → **Continue as Alex**. No build step is required.

## Demo scope

- Accounts, saved strategies and comments are stored in the current browser. Use demo credentials only.
- Backtests and paper trading use synthetic data. This snapshot contains no trading backend, live data feed or model service.
- Some institution logos are loaded from external sites and may be unavailable offline.
