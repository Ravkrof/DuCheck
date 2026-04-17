@echo off
REM Windows launcher for the DuCheck frontend
cd /d "%~dp0frontend"
if not exist node_modules (
    npm install
)
npm run dev
