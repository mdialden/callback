#!/usr/bin/env python3
"""ATS gate (shim). The code lives in callback/ats.py.

Usage:
  python3 scripts/ats_check.py resume.html [--pdf resume.pdf] [--keywords "a,b"] [--expect "Name,Employer"] [--min 85]
  python3 scripts/ats_check.py templates/resume.html --template
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from callback.ats import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
