"""Python client for the RentNumber API v1.

Docs: https://rentnumber.net/api-docs
Only uses the Python standard library.
"""
from .client import RentNumber, RentNumberError, PriceTooHigh, ConnectionFailed, Timeout

__all__ = ["RentNumber", "RentNumberError", "PriceTooHigh", "ConnectionFailed", "Timeout"]
__version__ = "0.1.0"
