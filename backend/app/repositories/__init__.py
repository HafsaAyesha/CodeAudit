"""Data-access layer: database queries for each table group.

Functions here read and write models but never commit; the calling service owns the
transaction. They import only app.models and app.core.
"""
