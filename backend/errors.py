"""
Errors the use cases raise, in their own words.

A use case says what went wrong ("no such experiment", "these inputs are
impossible"), not how a web client should be told: HTTP status codes belong
to the outer ring.  backend/api.py turns each of these into a response.
"""


class NotFound(Exception):
    """The thing asked for does not exist, or is not the caller's to see (HTTP 404)."""


class InvalidInput(Exception):
    """The request is well-formed but asks for something impossible (HTTP 422)."""
