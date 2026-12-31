@echo off
python "%~dp0pepakura_cli.py" %*
set RC=%ERRORLEVEL%
if %RC%==9009 (
    py -3 "%~dp0pepakura_cli.py" %*
    set RC=%ERRORLEVEL%
)
exit /b %RC%
