"""Analyser implementations. Each module registers itself on import."""

from app.business.services.analysis.analysers import architecture, ml, se_standards, static  # noqa: F401
