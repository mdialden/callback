# Scripts

`install.sh` (Mac, Linux) and `install.ps1` (Windows) in the main folder set everything up. These files support them and the build.

| File | Does |
|---|---|
| cb, cb.cmd | Start Callback from its folder, before the `callback` command is on the PATH. `cb repair` works even when the private Python is broken |
| session-start.cmd | Tells an AI tool where setup stands when a session opens. Does nothing harmful before the install |
| requirements.in, requirements.lock | The packages in the private Python. The lock holds exact versions and checksums |
| init_me.py | Makes `me/` from the templates. The same as `callback init` |
| ats_check.py | The ATS check. The same as `callback ats` |
| build_adapters.py | Builds every harness file from COMMANDS.md, CORE.md and blocks/ (`uv run python scripts/build_adapters.py`) |
| build_starter.py | Builds and rechecks the starter list of employer boards in packs/employers/ (needs python-jobspy to collect) |
| build_places.py | Rebuilds the town positions in packs/places/ from Wikidata (public domain) |
