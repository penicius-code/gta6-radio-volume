@echo off
rem Radio volume keys for GTA VI under VODKA: Numpad - quieter, Numpad + louder, Numpad . off / back.
rem Starts the helper without a window, at below-normal priority. It ends by itself when the game and the
rem launcher are closed (with --stay it keeps waiting for the next game start instead).
rem Starting it twice does nothing. Stop it with stop-radiovol.cmd.
start "" /belownormal pyw -3 -I "%~dp0radiovol.py"
