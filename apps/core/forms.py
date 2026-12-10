from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import Group, User

from .models import CompanyProfile


class CompanyProfileForm(forms.ModelForm):
    class Meta:
        model = CompanyProfile
        fields = ["name", "currency", "timezone", "fiscal_year_start_month", "allow_self_approval"]

def role_field():
    return forms.ModelChoiceField(
        queryset=Group.objects.order_by("name"),
        required=False,
        empty_label="(no role)",
        label="Role",
    )


class UserCreateForm(UserCreationForm):
    role = role_field()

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

    class Meta:
        model = User
        fields = ("first_name", "last_name", "email", "is_active")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["role"].initial = self.instance.groups.first()

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit:
            role = self.cleaned_data["role"]
            user.groups.set([role] if role else [])
        return user