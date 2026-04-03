"""
Import all built-in instrument drivers so they self-register
with the driver registry on package import.

To add a new driver:
  1. Create the driver file (e.g. instruments/vna/my_vna.py)
  2. Call registry.register("MyVNA", MyVNA) at the bottom of that file
  3. Add the import here
"""

# VNA drivers
import loadpull.instruments.vna.zva
# import loadpull.instruments.vna.pna

# Tuner drivers
import loadpull.instruments.tuner.focus

# Power supply drivers
import loadpull.instruments.power_supply.n6705c
import loadpull.instruments.power_supply.e36232a

# DMM drivers
import loadpull.instruments.dmm.k34400a

# Power meter drivers
import loadpull.instruments.power_meter.nrp67t
import loadpull.instruments.power_meter.hp437b
