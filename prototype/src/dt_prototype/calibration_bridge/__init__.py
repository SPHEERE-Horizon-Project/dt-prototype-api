"""Bridge calibration: physical parameters estimated from meters through the tool's own balance equations.

``extract`` (B1) prepares the measured periods, the monthly balance rows of the
metered building and the exact attribution of every metered series to the
heating and cooling paths. ``estimate`` (B2) solves the bounded least-squares
problem and its uncertainty. ``dt-calibrate --method bridge`` (``calibration.py``)
runs them. See ``docs/calibration.md`` (bridge method).
"""
