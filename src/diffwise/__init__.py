"""Diffwise: AST-aware code review core (stdlib only)."""
from .detectors import Finding, detect
from .diffparse import FileDiff, parse_diff
from .ranking import RankedReview, ReviewConfig, rank
from .review import render_json, render_markdown, review_diff, review_source

__all__ = ["FileDiff", "Finding", "RankedReview", "ReviewConfig", "detect",
           "parse_diff", "rank", "render_json", "render_markdown",
           "review_diff", "review_source"]
__version__ = "0.1.0"
