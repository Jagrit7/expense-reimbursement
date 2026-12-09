from decimal import Decimal

from django import forms
from django.db.models import Case, F, When

from accounts.models import Role, User

from .models import ExpenseLine, Report, Status
from .services import visible_reports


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


SORT_KEYS = {
    "submitted": F("submitted_at"),
    # Status.values is declared in lifecycle order, so its position is the sort key.
    "status": Case(*[When(status=status, then=rank) for rank, status in enumerate(Status.values)]),
    "total": F("total_cents"),
}


class ReportFilterForm(forms.Form):
    q = forms.CharField(
        required=False, widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Search titles"})
    )
    status = forms.ChoiceField(
        choices=[("", "Any status"), *Status.choices],
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    owner = forms.ModelChoiceField(
        queryset=User.objects.none(),
        required=False,
        empty_label="Any owner",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    approver = forms.ModelChoiceField(
        queryset=User.objects.none(),
        required=False,
        empty_label="Any approver",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    sort = forms.ChoiceField(
        choices=[
            ("-submitted", "Newest submitted"),
            ("submitted", "Oldest submitted"),
            ("status", "Status, draft to paid"),
            ("-status", "Status, paid to draft"),
            ("-total", "Highest total"),
            ("total", "Lowest total"),
        ],
        required=False,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    archived = forms.BooleanField(
        required=False, label="Archived only", widget=forms.CheckboxInput(attrs={"class": "form-check-input"})
    )

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.visible = visible_reports(user)
        # Offer only people who appear on reports this user can see.
        self.fields["owner"].queryset = User.objects.filter(pk__in=self.visible.values("owner")).order_by("full_name")
        self.fields["approver"].queryset = (
            User.objects.filter(pk__in=self.visible.values("approvers")).order_by("full_name")
        )
        for name in ["owner", "approver"]:
            self.fields[name].label_from_instance = lambda user: user.full_name
        if not user.is_approver:
            del self.fields["owner"]

    def reports(self):
        # An invalid value is left out of cleaned_data, so that filter is simply not applied.
        self.is_valid()
        data = self.cleaned_data
        reports = self.visible.filter(archived_at__isnull=not data.get("archived"))
        if data.get("q"):
            reports = reports.filter(title__icontains=data["q"])
        if data.get("status"):
            reports = reports.filter(status=data["status"])
        if data.get("owner"):
            reports = reports.filter(owner=data["owner"])
        if data.get("approver"):
            reports = reports.filter(approvers=data["approver"])
        sort = data.get("sort") or "-submitted"
        key = SORT_KEYS[sort.lstrip("-")]
        order = key.desc(nulls_last=True) if sort.startswith("-") else key.asc(nulls_last=True)
        return reports.select_related("owner").order_by(order, "-pk")
