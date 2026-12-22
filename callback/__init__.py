"""Callback engine: the code behind the slash commands.

    callback <command> [options]     (or scripts/cb <command>; scripts\\cb on Windows)

install.sh and install.ps1 give it a private Python with python-jobspy (Indeed, LinkedIn and others), PyYAML, Playwright and
pypdf, a browser when the computer has none, and the `callback` command. The code itself runs on the standard library alone
(Python 3.9+), which is what the tests and Lite mode rely on.
"""
__version__ = "0.4.0"
