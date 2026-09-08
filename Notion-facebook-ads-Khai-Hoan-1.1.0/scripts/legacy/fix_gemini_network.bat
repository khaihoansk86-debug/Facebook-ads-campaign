@echo off
title Sua ket noi Gemini cho Khai Hoan Ads
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Start-Process powershell.exe -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File ""%~dp0..\allow_gemini_firewall.ps1""'"
