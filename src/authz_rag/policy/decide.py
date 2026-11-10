"""
Decide whether to allow or deny a request based on the policy.
"""

from __future__ import annotations

from datetime import date

from authz_rag.labels.model import Label, classification_rank
from authz_rag.policy import Decision, Principal


def can_access(principal: Principal, label: Label, now: date) -> Decision:
    """Return a decision about whether the principal can access the label.

    The decision is based on the principal's clearance, tenants, entitlements,
    and groups, as well as effective dates.

    Args:
        principal: The principal making the request.
        label: The label being accessed.
        now: The current date.

    Returns:
        A Decision object indicating whether access is allowed or denied.
    """

    deny_groups_overlap = principal.groups.intersection(label.deny_groups)
    if deny_groups_overlap:
        return Decision(
            allowed=False,
            rule_id="pdp:groups",
            reason=f"Denied explicitly for group(s) {sorted(deny_groups_overlap)}",
        )

    if label.tenant not in principal.tenants:
        return Decision(
            allowed=False,
            rule_id="pdp:tenant",
            reason=f"A label tenant {label.tenant} is not in principal tenants {sorted(principal.tenants)}",
        )

    if label.entitlement not in principal.entitlements:
        return Decision(
            allowed=False,
            rule_id="pdp:entitlement",
            reason=f"A label entitlement {label.entitlement} is not in principal entitlements {sorted(principal.entitlements)}",
        )

    if classification_rank(principal.clearance) < classification_rank(
        label.classification
    ):
        return Decision(
            allowed=False,
            rule_id="pdp:classification",
            reason=f"Principal clearance {principal.clearance} "
            f"is lower than label classification {label.classification}",
        )

    if label.effective_date is not None and now < label.effective_date:
        return Decision(
            allowed=False,
            rule_id="pdp:date",
            reason=f"Current date {now} is before label effective date {label.effective_date}",
        )

    return Decision(
        allowed=True, reason="Allowed as no rules were violated", rule_id="pdp:allow"
    )
