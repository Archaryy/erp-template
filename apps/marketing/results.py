from decimal import Decimal
from django.db.models import Sum
from apps.sales.models import Lead, Opportunity, money

def campaign_results(campaign):
    """What did this campaign bring in? Counts and values only, never the leads' names."""
    leads = campaign.leads.all()
    deals = Opportunity.objects.filter(source_lead__campaign=campaign)
    won = deals.filter(stage=Opportunity.Stage.WON)
    open_deals = deals.exclude(stage__in=[Opportunity.Stage.WON, Opportunity.Stage.LOST])

    lead_count = leads.count()
    won_value = won.aggregate(total=Sum("expected_value"))["total"] or Decimal("0")
    open_value = open_deals.aggregate(total=Sum("expected_value"))["total"] or Decimal("0")
    return {
        "leads": lead_count,
        "converted": leads.filter(status=Lead.Status.CONVERTED).count(),
        "deals_won": won.count(),
        "won_value": won_value,
        "open_value": open_value,
        # Not defined without leads / without a budget: None means "show a dash".
        "cost_per_lead": money(campaign.budget / lead_count) if lead_count and campaign.budget else None,
        "return_on_budget": (
            money(won_value / campaign.budget) if campaign.budget else None
        ),
    }