"""Caps on one request event, shared by every ingest path (/v1/ingest, OTLP,
proxy logs) so the same event is accepted or rejected whichever way it arrives.

Length caps keep a buggy or hostile client from writing unbounded strings into
indexed TEXT columns (route and service_name are in every aggregate).
"""

# An hour: long downloads and server-sent-event streams are real requests;
# anything longer is a stuck clock or a corrupt value.
MAX_DURATION_MS = 3_600_000
MAX_SERVICE_NAME_LEN = 128
MAX_ROUTE_LEN = 512
MAX_METHOD_LEN = 16
MAX_SHORT_TEXT_LEN = 255  # error_type, host, llm_model
MAX_RELEASE_LEN = 128
MAX_ENVIRONMENT_LEN = 32
MAX_CONSUMER_ID_LEN = 128
MAX_BYTES = 10 * 1024**3  # 10 GiB -- larger is clearly corrupt
MAX_TOKENS = 10_000_000
