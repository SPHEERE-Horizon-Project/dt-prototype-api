"""Catalogue-driven KPI post-processing of completed exports.

``catalogue`` reads ``kpi_catalogue.csv``; ``settings`` reads the KPI settings;
``streams`` validates and tidies the exports; ``rules`` holds the pure KPI
functions; ``engine`` joins them and writes the result tables. See
``docs/kpi_layer.md``.
"""
