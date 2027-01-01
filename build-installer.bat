:inicio
@echo off
rem Gera o instalador do Kyron: pelo workflow do GitHub ou localmente, neste PC.
rem A logica esta nos .ps1 de build-aux\windows; este arquivo existe para dar dois cliques.

title Kyron - build do instalador
echo [1] Online: gera a pre-release pelo GitHub Actions e faz o git pull
echo [2] Local: compila e empacota neste PC (precisa de internet)
echo [3] Online urgente: aceita versoes publicadas ha menos de 7 dias
echo [4] Local urgente: aceita versoes publicadas ha menos de 7 dias
choice /c 1234 /n /m "Escolha de 1 a 4: "
rem choice devolve 0 se interrompido: so o 1 e o 3 explicitos disparam o workflow.
rem 255 e erro do choice (sem teclado): nada roda.
if errorlevel 5 exit /b 1
if errorlevel 4 (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build-aux\windows\build-installer.ps1" -Urgente
) else if errorlevel 3 (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build-aux\windows\instalador-online.ps1" -Urgente
) else if errorlevel 2 (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build-aux\windows\build-installer.ps1"
) else if errorlevel 1 (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build-aux\windows\instalador-online.ps1"
)

echo Feito. Feche para finalizar ou pressione qualquer tecla para reiniciar o processo novamente.
pause
goto inicio
