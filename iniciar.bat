@echo off
setlocal
cd /d "%~dp0"
title Monitor de Enchente

rem ---------- 1) Python ----------
set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY where python >nul 2>&1 && set "PY=python"
if not defined PY (
  echo Python nao encontrado.
  echo Instale em https://www.python.org/downloads/ e marque "Add python.exe to PATH".
  goto fim
)

rem ---------- 2) ambiente virtual + dependencias ----------
if not exist ".venv\Scripts\python.exe" (
  echo Criando ambiente virtual...
  %PY% -m venv .venv || goto erro
)
echo Verificando dependencias...
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || goto erro

rem ---------- 3) configuracao (token do bot) ----------
if not exist config.json (
  copy config.example.json config.json >nul
  echo.
  echo Primeira execucao: vai abrir o config.json.
  echo Troque COLE_O_TOKEN_DO_BOTFATHER_AQUI pelo token do bot, salve e feche o Bloco de Notas.
  pause
  notepad config.json
)
findstr /c:"COLE_O_TOKEN" config.json >nul && (
  echo.
  echo AVISO: o token ainda nao foi preenchido em config.json.
  echo O painel abre, mas nenhuma mensagem sera enviada ao Telegram.
  echo.
)

rem ---------- 4) abre o navegador e roda ----------
start "" cmd /c "timeout /t 3 >nul & start http://localhost:8000"
".venv\Scripts\python.exe" servidor.py %*
goto fim

:erro
echo.
echo Algo deu errado na instalacao. Veja a mensagem acima.

:fim
echo.
pause
