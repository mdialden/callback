"""Callback engine: the code behind the slash commands.

Run from the repo root:  python3 -m callback <command> [options]   (or scripts/cb <command>)
Stdlib only. Optional extras are used when installed: PyYAML (faster YAML), python-jobspy
(Indeed, LinkedIn, Glassdoor search), Chrome or Chromium (PDF build and tab filling), pdftotext
(PDF read-back for the ATS gate).
"""
__version__ = "0.3.0"
