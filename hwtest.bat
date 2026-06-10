@echo off
REM Run hardware tests using Windows Python (required for USB/GPIB instrument access).
REM Usage: hwtest.bat tests/hardware/test_nrp67t_hw.py --bench benches/example_nrp67t.yaml
python -m pytest %*
