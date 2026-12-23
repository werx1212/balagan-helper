@echo off
chcp 65001 >nul
title Помощник: Балаган безумия
cd /d "%~dp0"

if not exist advisor.py (
    echo Рядом нет файлов программы. Сначала распакуй весь архив, потом открой start.bat из распакованной папки.
    goto fail
)

if exist .venv\Scripts\python.exe goto libraries

call :find_python
if defined PYTHON goto create

echo Программе нужен Python, это бесплатный язык программирования. На компьютере его нет или он старый.
choice /c YN /m "Установить Python 3.13 сейчас? Y - да, N - нет"
if errorlevel 2 goto no_python
winget install --exact --id Python.Python.3.13 --scope user
call :find_python
if not defined PYTHON goto no_python

:create
echo Готовлю программу к первому запуску. Это займёт несколько минут, окно не закрывай.
%PYTHON% -m venv .venv
if errorlevel 1 goto fail

:libraries
fc /b requirements.txt .venv\installed.txt >nul 2>&1
if not errorlevel 1 goto run
echo Скачиваю нужные библиотеки.
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
    echo Библиотеки не установились. Проверь интернет и открой start.bat ещё раз.
    goto fail
)
copy /y requirements.txt .venv\installed.txt >nul

:run
start "" .venv\Scripts\pythonw.exe advisor.py
exit /b 0

:find_python
set "PYTHON="
for %%P in ("py -3" "python" "%LocalAppData%\Programs\Python\Python313\python.exe") do if not defined PYTHON call :try_python %%P
exit /b 0

:try_python
set "CANDIDATE=%~1"
if exist "%~1" set CANDIDATE="%~1"
%CANDIDATE% -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 set PYTHON=%CANDIDATE%
exit /b 0

:no_python
echo Установи Python с сайта https://www.python.org/downloads/ и открой start.bat ещё раз.

:fail
echo.
pause
exit /b 1
