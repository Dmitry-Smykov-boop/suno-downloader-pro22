@echo off
cd /d %~dp0
if not exist .env copy .env.example .env
echo Для полного запуска установите Docker Desktop, задайте секреты в .env,
echo затем выполните: docker compose up --build -d
pause
