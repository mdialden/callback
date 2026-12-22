#!/usr/bin/env python3
"""ATS gate (shim). The code lives in callback/ats.py.

Usage:
  callback ats resume.html [--pdf resume.pdf] [--posting posting.txt --record me/record.md]
                               [--expect "Name,Phone,Email"] [--min 85] [--max-pages 1]
                               [--guidance step_by_step|some_help|just_do_it] [--json]
  callback ats templates/resume.html --template
  callback ats --templates      (render every template with the demo personas; each must score 95+)

Structure score 0-100 (critical issues fail it whatever the score), PDF read-back (pdftotext or pypdf when
installed), and keyword coverage: covered, can be added from your record, or never add.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from callback.ats import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
