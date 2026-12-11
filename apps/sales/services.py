from django.db import transaction

from .models import Contact, Customer, Lead, Opportunity


class LeadNotConvertible(Exception):
    pass


@transaction.atomic
def convert_lead(lead, *, fallback_owner, customer, new_customer_name,
                 title, expected_value, expected_close_date):
    """Turn a lead into (customer +) contact + opportunity, all or nothing."""
    # Lock the lead row so two people can't convert it at the same time.
    lead = Lead.objects.select_for_update().get(pk=lead.pk)
    if lead.status in (Lead.Status.CONVERTED, Lead.Status.LOST):
        raise LeadNotConvertible(f"This lead is already {lead.get_status_display().lower()}.")

    owner = lead.owner or fallback_owner
    if customer is None:
        customer = Customer.objects.create(
            name=new_customer_name.strip(),
            email=lead.email,
            phone=lead.phone,
            status=Customer.Status.PROSPECT,
            owner=owner,
        )
    Contact.objects.create(
        customer=customer,
        first_name=lead.first_name,
        last_name=lead.last_name,
        email=lead.email,
        phone=lead.phone,
        is_primary=not customer.contacts.exists(),
    )
    opportunity = Opportunity.objects.create(
        title=title,
        customer=customer,
        expected_value=expected_value,
        expected_close_date=expected_close_date,
        owner=owner,
        source_lead=lead,
    )
    lead.status = Lead.Status.CONVERTED
    lead.save()
    return opportunity