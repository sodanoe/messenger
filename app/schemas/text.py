"""Text validation shared by HTTP fields that enter PostgreSQL."""
# PostgreSQL UTF-8 TEXT cannot represent U+0000. Reject at the HTTP boundary,
# before any query, rather than producing a database exception / HTTP 500.
NO_NUL_PATTERN = r"^[^\x00]*$"
