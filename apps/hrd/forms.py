from django import forms
from .models import Department, Position

class DepartmentForm(forms.ModelForm):
    class Meta:
        model = Department
        fields=["name", "description", "is_active"]

class PositionForm(forms.ModelForm):
    class Meta:
        model = Position
        fields=["title", "department", "description","is_active"]