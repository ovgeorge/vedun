from django import forms

from league.models import Market


class ForecastForm(forms.Form):
    p_pct = forms.IntegerField(min_value=1, max_value=99)
    rationale = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Необязательно: ваше обоснование"}),
    )

    def __init__(self, *args, market: Market, **kwargs):
        super().__init__(*args, **kwargs)
        self.market = market
        self.fields["p_pct"].min_value = int(round(market.p_min * 100))
        self.fields["p_pct"].max_value = int(round(market.p_max * 100))


class ResolveForm(forms.Form):
    outcome = forms.ChoiceField(choices=(("yes", "Да"), ("no", "Нет")))
    evidence_url = forms.URLField(required=False)
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 3}))
