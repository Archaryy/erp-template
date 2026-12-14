import secrets

from django.db import migrations, models

import apps.marketing.models


def give_each_campaign_a_token(apps, schema_editor):
    # Step 2: every campaign that already exists gets its own random token.
    Campaign = apps.get_model("marketing", "Campaign")
    for campaign in Campaign.objects.all():
        campaign.capture_token = secrets.token_urlsafe(16)
        campaign.save(update_fields=["capture_token"])


class Migration(migrations.Migration):

    dependencies = [
        ("marketing", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="campaign",
            name="capture_enabled",
            field=models.BooleanField(default=False),
        ),
        # Step 1: add the token column empty and NOT unique yet.
        migrations.AddField(
            model_name="campaign",
            name="capture_token",
            field=models.CharField(max_length=32, null=True),
        ),
        # Step 2: fill it in, one different value per row.
        migrations.RunPython(give_each_campaign_a_token, migrations.RunPython.noop),
        # Step 3: now that every row has its own value, make it unique.
        migrations.AlterField(
            model_name="campaign",
            name="capture_token",
            field=models.CharField(
                default=apps.marketing.models.generate_token,
                max_length=32,
                unique=True,
            ),
        ),
    ]
