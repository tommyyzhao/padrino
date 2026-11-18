"""Alembic head pin shared by the migration tests.

A new migration bumps this one constant; the migration tests then assert the new head.
"""

EXPECTED_HEAD = "0076"
