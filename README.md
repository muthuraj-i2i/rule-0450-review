# 0450 Rule Review

A small two-page web app for reviewing the rule for trauma arrivals without
prenotification, where every trauma charge bills under revenue code 0450. A hospital can
combine the activation, critical care and other ED charges into one 0450 line. The app
shows how the proposed rule (the "80/20" rule) reads those lines.

1. **CDM**: the client's 0450 prices. These are the trauma activation tiers, critical
   care (99291, 99292) and ED visit levels (99281-99285).
2. **Scenario and finding**: enter the registry values (activation level, critical care
   minutes) and the claim's 0450 lines (CPT/HCPCS, units, amount). Use **Add service line**
   for each extra 0450 line. The page shows whether activation and critical care are
   captured, and why. Other revenue codes on the claim do not change the finding, so the
   page takes 0450 lines only.

The sidebar on page 2 holds the open questions as options, so a reviewer can see how each
choice changes the finding:

- The acceptance level: the rolled-up 0450 total must be at least this % of the expected amount.
- Where a shortfall goes when no line shows which service is short.
- Whether a 0450 line at exactly an ED visit price counts as an ED visit or as trauma.

The rule is in `rule_engine.py`. The "How the rule reads the 0450 lines" panel on page 2
describes it in plain language.

## Run locally

Requires Python 3.11 or later.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run app.py
```

The app opens at http://localhost:8501.

## Run the tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

## Share it with reviewers

Each reviewer gets their own session. The app stores no data: inputs live only in the
browser session and are lost when the tab closes.

- **Docker** (any server or cloud VM):

  ```bash
  docker build -t rule-0450-review .
  docker run -p 8501:8501 rule-0450-review
  ```

- **Streamlit Community Cloud**: push this folder to a GitHub repository, then deploy
  `app.py` from share.streamlit.io. You can limit access to named viewers by email.

Usage statistics to Streamlit are turned off in `.streamlit/config.toml`.
