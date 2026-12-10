from apps.core.models import CompanyProfile


def can_review(user, leave):
    """Who may approve or reject this leave request?"""
    if leave.employee.user_id == user.pk:
        # Your own request: only if the company allows it AND you hold the approver key.
        return (
            CompanyProfile.load().allow_self_approval
            and user.has_perm("hrd.approve_leaverequest")
        )
    if user.has_perm("hrd.approve_leaverequest"):
        return True  # HR
    manager = leave.employee.manager
    return manager is not None and manager.user_id == user.pk  # direct manager