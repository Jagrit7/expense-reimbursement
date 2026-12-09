from decimal import Decimal

from django import forms

from accounts.models import Role, User

from .models import ExpenseLine, Report


class ReportForm(forms.ModelForm):
    class Meta:
        model = Report
        fields = ["title", "period_start", "period_end"]
        widgets = {
            "title": forms.TextInput(attrs={"class": "form-control"}),
            "period_start": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "period_end": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
        }

    def clean(self):
        cleaned_data = super().clean()
        start, end = cleaned_data.get("period_start"), cleaned_data.get("period_end")
        if start and end and end < start:
            self.add_error("period_end", "The end date can't be before the start date.")
        return cleaned_data


class LineForm(forms.ModelForm):
    # max_digits=9 keeps the value within the integer amount_cents column.
    amount = forms.DecimalField(
        max_digits=9,
        decimal_places=2,
        min_value=Decimal("0.01"),
        error_messages={"min_value": "The amount must be greater than zero."},
        widget=forms.NumberInput(attrs={"step": "0.01", "class": "form-control"}),
    )

    class Meta:
        model = ExpenseLine
        fields = ["date", "amount", "category", "description"]
        widgets = {
            "date": forms.DateInput(attrs={"type": "date", "class": "form-control"}),
            "category": forms.Select(attrs={"class": "form-select"}),
            "description": forms.TextInput(attrs={"class": "form-control"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.initial["amount"] = Decimal(self.instance.amount_cents).scaleb(-2)

    def save(self, commit=True):
        self.instance.amount_cents = int(self.cleaned_data["amount"] * 100)
        return super().save(commit)


class ApproversForm(forms.Form):
    approvers = forms.ModelMultipleChoiceField(
        queryset=User.objects.none(), required=False, widget=forms.CheckboxSelectMultiple
    )

    def __init__(self, *args, owner, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["approvers"].queryset = (
            User.objects.filter(role=Role.APPROVER, is_active=True).exclude(pk=owner.pk).order_by("full_name")
        )
        self.fields["approvers"].label_from_instance = lambda user: user.full_name
