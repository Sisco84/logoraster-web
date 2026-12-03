@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  echo No se encuentra Python. Instala Python 3.11 o superior.
  pause
  exit /b 1
)
py -3 -c "import fastapi,uvicorn,numpy,PIL,scipy,multipart,sqlalchemy,argon2" >nul 2>nul
if errorlevel 1 (
  echo Instalando dependencias de LogoRaster Web...
  py -3 -m pip install -r requirements-web.txt
  if errorlevel 1 (
    echo No se pudieron instalar las dependencias.
    pause
    exit /b 1
  )
)
echo Iniciando LogoRaster Web en http://127.0.0.1:8765
echo Cierra esta ventana para detener el servidor.
start "" /min cmd /c "timeout /t 2 /nobreak ^>nul ^& start http://127.0.0.1:8765"
py -3 app.py
pause
