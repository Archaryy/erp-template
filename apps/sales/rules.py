from .models import Customer


def visible_customers(user):
    """The row rule: which customers may this user see?

    Holders of the `view_all_customer` key (managers, admins) see everyone.
    Everybody else sees only the customers they own.
    """
    customers = Customer.objects.all()
    if user.has_perm("sales.view_all_customer"):
        return customers
    return customers.filter(owner=user)
