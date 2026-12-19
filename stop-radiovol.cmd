@echo off
rem Asks the running helper to put the radio back to the game's own level and end.
py -3 -I "%~dp0radiovol.py" --stop
