# Verify Good Home in ASI:Work

Open this source directory in ASI:Work and paste:

> Run the Good Home demo using local fictional data. Use a fresh temporary SQLite path via GOOD_HOME_DB and reuse that path for each command. First run python3 -m unittest -v. Then run python3 demo.py 'Set watch: small adult dog, cat-friendly, within 30 miles of San Francisco', python3 demo.py 'Demo next day', and python3 demo.py 'New matches'. Tell me which dogs appeared in each result and whether any were recommended twice. Use only the local demo and do not read credentials.

Expected results are Miso and Pepper, then Olive, then no new matches. This workflow runs without an adoption data key.

## Run a saved watch daily in Work

To test the native scheduler, create a watch once with `python3 demo.py` using its default database. In ASI:Work, open **Scheduled** and set a daily task at 8 a.m. Pacific to run `python3 demo.py --daily` in this directory. Read new results with `python3 demo.py "New matches"`. The same database and deduplication logic are used on every run. Work needs the desktop app open and the computer awake to run scheduled tasks.

[ASI:Work scheduling guide](https://docs.asi1.ai/documentation/getting-started/asi-work#do-more-with-work)
