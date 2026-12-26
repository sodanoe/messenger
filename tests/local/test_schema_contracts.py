"""Bounded OpenAPI property-based checks against a disposable authenticated API."""
import os

from hypothesis import HealthCheck, settings
import schemathesis
from schemathesis.generation.meta import ParameterLocation
from schemathesis.checks import (
    content_type_conformance,
    negative_data_rejection,
    not_a_server_error,
    response_schema_conformance,
    status_code_conformance,
)

from tests.local.guard import require_local_qa

# Guard before schema loading, not merely before the first generated HTTP call.
require_local_qa(os.environ)
BASE = os.environ["BASE_URL"]
SAFE_READS = (
    "/contacts", "/contacts/blocked", "/users/me", "/users/me/notifications",
    "/users/me/dnd", "/users/directory", "/users/search", "/users/me/blocked",
    "/users/me/avatar", "/users/me/avatar/history", "/media/policy", "/emojis/",
    "/chats/", "/channels/", "/mentions/", "/saved/", "/threads/following",
)
schema = schemathesis.openapi.from_url(BASE + "/openapi.json").include(method="GET", path=list(SAFE_READS))


@schema.parametrize()
@settings(max_examples=12, deadline=None, database=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
def test_authenticated_openapi_reads(case, local_users):
    # Do not silently restore a header when Schemathesis is deliberately
    # testing an invalid or missing credential. Query-negative cases still
    # have a real ordinary user's token, and auth-negative cases must fail.
    header_component = case.meta.components.get(ParameterLocation.HEADER) if case.meta else None
    headers = {} if header_component and header_component.mode.is_negative else local_users["member"]["headers"]
    case.call_and_validate(
        base_url=BASE,
        headers=headers,
        timeout=5,
        checks=[not_a_server_error, status_code_conformance, content_type_conformance,
                response_schema_conformance, negative_data_rejection],
    )
