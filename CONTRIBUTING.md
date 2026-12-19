# Contributing to SnapSort

Use a disposable folder of synthetic screenshots. Include a case where the correct action is to leave a file alone.

## Reproduce the change

Set up a virtual environment from the repository root. The OCR check requires the RapidOCR extra.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev,rapidocr]"
python -m pytest -q
python scripts/qa_check.py --engine rapidocr
```

## What to include in a pull request

Give the input filename, expected destination and actual destination. For collision handling, show that both files survive a repeated run. Share the OCR engine and operating system.

Start from a new branch off `main`. Keep the change focused and include a regression case for any bug fix. Describe what you ran and which checks you skipped. Use synthetic examples and remove credentials, local paths and customer data from logs before sharing them.
