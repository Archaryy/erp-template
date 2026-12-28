from apps.core.models import CompanyProfile
from apps.core.notifications import people_with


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


def can_cancel_approved(user, leave):
    """Taking back approved leave is HR's job (the approver key), with the same rule for your own leave."""
    return user.has_perm("hrd.approve_leaverequest") and can_review(user, leave)


def can_see_payslip(user, slip):
    """HR with the payslip key sees every payslip; everyone else only their own, once published."""
    if user.has_perm("hrd.view_all_payslips"):
        return True
    return slip.employee.user_id == user.pk and slip.status == slip.Status.PUBLISHED


def leave_approvers(leave):
    """Who should hear about a new leave request: the person's manager if they can log in,
    otherwise everyone who holds the approver key. Never the person asking."""
    asker = leave.employee.user_id
    manager = leave.employee.manager
    if manager and manager.user and manager.user.is_active:
        return [manager.user]
    return list(people_with("hrd.approve_leaverequest").exclude(pk=asker))
