"""Conservative, offline policy checking. Public API: check(reference, answer)."""

from .checker import analyze, check

__version__ = "0.2.0"

__all__ = ["analyze", "check", "__version__"]
