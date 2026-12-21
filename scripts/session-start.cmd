:; sh "$(dirname -- "$0")/cb" next --hook 2>/dev/null; exit 0
@echo off
rem One file, two readers: the first line is for sh (Mac, Linux, Git Bash), the rest is for Windows.
call "%~dp0cb.cmd" next --hook 2>nul
exit /b 0
