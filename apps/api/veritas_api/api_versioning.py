"""API contract version constants.

The product release and the HTTP API contract are versioned separately:

* The deployable product (API service, web console and root workspace) uses the
  2.0.0 release train and Git tags v2.0.0-rc.N / v2.0.0.
* The public HTTP contract keeps its major version in the URL (/v1).
  API_SPEC_VERSION is the semantic version of the OpenAPI contract and is
  exposed in info.version and /v1/version.
* The ledger event and bundle formats have their own spec versions.

See docs/VERSIONING.md for the compatibility and deprecation policy.
"""

from __future__ import annotations

from typing import Final

API_MAJOR: Final = "v1"
API_SPEC_VERSION: Final = "1.0.0"
EVENT_SPEC_VERSION: Final = "vl:event:v1"
DEPRECATION_POLICY_URL: Final = (
    "https://github.com/crastatelvin/VeritasLayer/blob/master/docs/VERSIONING.md#deprecation-policy"
)
