from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import UploadedFile
from django.utils import timezone

from . import admins, branding, clock, modules
from .management.commands.seed_roles import ROLES
from .models import CompanyProfile, TemporaryPassword


class CompanyProfileForm(forms.ModelForm):
    timezone = forms.ChoiceField(help_text=CompanyProfile._meta.get_field("timezone").help_text)
    modules_on = forms.MultipleChoiceField(
        choices=[(key, m.label) for key, m in modules.MODULES.items()],
        widget=forms.CheckboxSelectMultiple, required=False, label="Modules in use",
        help_text="A module that is off disappears for everyone. Its data is kept for when you turn it back on.",
    )

    class Meta:
        model = CompanyProfile
        fields = ["name", "currency", "timezone", "fiscal_year_start_month", "allow_self_approval", "modules_on", "logo", "brand_colour"]
        labels = {"fiscal_year_start_month": "Fiscal year starts in"}
        help_texts = {"fiscal_year_start_month": "Used for the yearly report in Accounting."}
        widgets = {
            "logo": forms.ClearableFileInput(attrs={"accept": ".png,.jpg,.jpeg"}),
            "brand_colour": forms.TextInput(attrs={"placeholder": "#1e3a8a"}),
        }

    def clean_logo(self):
        logo = self.cleaned_data.get("logo")
        if isinstance(logo, UploadedFile):  # only a new upload; the stored one was checked before
            branding.check_logo(logo)
        return logo

    def __init__(self, *args, only=None, **kwargs):
        """only=[...] keeps just those fields (one step of the setup wizard); the rest stay as they are."""
        super().__init__(*args, **kwargs)
        if only is not None:
            for name in list(self.fields):
                if name not in only:
                    del self.fields[name]
        if "timezone" in self.fields:
            self.fields["timezone"].choices = clock.choices(self.instance.timezone)
        if "modules_on" in self.fields:
            on = modules.switches(self.instance)
            self.fields["modules_on"].initial = [key for key, is_on in on.items() if is_on]

    def clean_currency(self):
        return self.cleaned_data["currency"].strip().upper()

    def clean_modules_on(self):
        on_keys = self.cleaned_data["modules_on"]
        for problem in modules.problems(on_keys):
            raise forms.ValidationError(problem)
        return on_keys

    def save(self, commit=True):
        if "modules_on" in self.fields:
            on_keys = self.cleaned_data["modules_on"]
            self.instance.modules_off = [key for key in modules.MODULES if key not in on_keys]
        return super().save(commit=commit)

    def clean_brand_colour(self):
        return self.cleaned_data["brand_colour"].strip().lower()

def role_field():
    return forms.ModelChoiceField(
        queryset=Group.objects.order_by("name"),
        required=False,
        empty_label="(no role)",
        label="Role",
    )


class RoleNameForm(forms.Form):
    """The name of a role you make yourself."""

    name = forms.CharField(max_length=150)

    def __init__(self, *args, role=None, **kwargs):
        self.role = role
        super().__init__(*args, **kwargs)
        if role:
            self.fields["name"].initial = role.name

    def clean_name(self):
        name = self.cleaned_data["name"]
        others = Group.objects.exclude(pk=self.role.pk) if self.role else Group.objects.all()
        # Built-in names are taken even before seed_roles has run.
        if others.filter(name__iexact=name).exists() or name.lower() in {built_in.lower() for built_in in ROLES}:
            raise forms.ValidationError("There is already a role with this name.")
        return name


class RoleCreateForm(RoleNameForm):
    copy_from = forms.ModelChoiceField(
        queryset=Group.objects.order_by("name"), required=False, empty_label="(nothing)", label="Start with what this role may do",
        help_text="You can change everything on the next page.",
    )


class ExtraAccessForm(forms.Form):
    """Why and how long. What it allows is ticked in the boxes of the Roles page."""

    reason = forms.CharField(max_length=200, widget=forms.TextInput(attrs={"placeholder": "e.g. covers for Sari during leave"}))
    starts_on = forms.DateField(label="First day", initial=timezone.localdate, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    ends_on = forms.DateField(label="Last day", help_text="After this day it stops by itself.", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))


class UserCreateForm(UserCreationForm):
    role = role_field()
    temporary = forms.BooleanField(
        required=False, initial=True,
        label="Make them choose a new password at first login",
        help_text="Leave ticked when you will tell them this password.",
    )

    class Meta:
        model = User
        fields = ("username", "first_name", "last_name", "email")

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            role = self.cleaned_data["role"]
            user.groups.set([role] if role else [])
        return user


class UserEditForm(forms.ModelForm):
    role = role_field()
    temporary = forms.BooleanField(required=False, label="Make them choose a new password at next login")

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "is_active")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["role"].initial = self.instance.groups.first()
            self.fields["temporary"].initial = TemporaryPassword.objects.filter(user=self.instance).exists()

    def clean(self):
        cleaned = super().clean()
        if admins.would_lock_everyone_out(self.instance, is_active=cleaned.get("is_active"), role=cleaned.get("role")):
            raise forms.ValidationError(
                "This is the only login that can manage users, so it must stay active and keep an admin role. "
                "Make someone else an admin first."
            )
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            role = self.cleaned_data["role"]
            user.groups.set([role] if role else [])
        return user