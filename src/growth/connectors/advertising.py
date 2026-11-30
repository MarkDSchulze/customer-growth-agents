"""Read-only advertising reporting connectors and normalization.

Each connector retrieves approved account/campaign-level reporting and normalizes it into
``AdPerformanceRow``. No connector can mutate budgets, bids, campaigns, audiences or targeting:
every outbound request passes an ``OperationGuard`` whose allow-list contains only reporting
reads (and, for Google Ads, a GAQL body pattern that admits only SELECT queries against
reporting resources). Values are never converted between currencies.
"""

import json
import re
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, Protocol
from urllib.parse import quote

import httpx
from pydantic import Field, SecretStr, model_validator

from growth.adapters import PermanentVendorError
from growth.connectors.contract import Operation, OperationGuard, classify
from growth.connectors.http import guarded_json, new_client
from growth.contracts import DTO, Currency

Level = Literal["account", "campaign", "ad_group", "keyword", "ad"]
MAX_DAYS = 93
REPORT_BYTES = 4 * 1024 * 1024
MAX_ROWS = 20000


class ReportRequest(DTO):
    level: Level = "campaign"
    since: date
    until: date

    @model_validator(mode="after")
    def window(self) -> "ReportRequest":
        if self.until < self.since or (self.until - self.since).days >= MAX_DAYS:
            raise ValueError("REPORT_WINDOW_INVALID")
        if self.until > date.today():
            raise ValueError("REPORT_WINDOW_IN_FUTURE")
        return self


class AdPerformanceRow(DTO):
    provider: Literal["google_ads", "meta", "linkedin", "synthetic"]
    level: Level
    accountRef: str
    entityRef: str
    entityName: str | None = None
    date: date
    timezone: str
    currency: Currency
    spend: Decimal = Field(ge=0)
    impressions: int = Field(ge=0)
    clicks: int = Field(ge=0)
    conversions: Decimal = Field(ge=0)
    conversionValue: Decimal | None = Field(default=None, ge=0)
    costPerConversion: Decimal | None = None
    ctr: float | None = None
    attribution: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def derived(self) -> "AdPerformanceRow":
        # Derived metrics are recomputed identically for every provider for comparability.
        self.ctr = self.clicks / self.impressions if self.impressions else None
        self.costPerConversion = (
            (self.spend / self.conversions).quantize(Decimal("0.01")) if self.conversions else None
        )
        return self


class AdReportingConnector(Protocol):
    provider: str

    def report(self, request: ReportRequest) -> list[AdPerformanceRow]: ...


def _decimal(value: object, default: str = "0") -> Decimal:
    try:
        result = Decimal(str(value if value is not None else default))
    except InvalidOperation:
        raise PermanentVendorError("PROVIDER_SCHEMA_INVALID") from None
    if result < 0 or not result.is_finite():
        raise PermanentVendorError("PROVIDER_SCHEMA_INVALID")
    return result


def _int(value: object) -> int:
    try:
        result = int(str(value if value is not None else "0"))
    except ValueError:
        raise PermanentVendorError("PROVIDER_SCHEMA_INVALID") from None
    if result < 0:
        raise PermanentVendorError("PROVIDER_SCHEMA_INVALID")
    return result


def _read(call: Any) -> Any:
    try:
        return call()
    except PermanentVendorError:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        raise classify(exc) from None


# --- Google Ads -----------------------------------------------------------------------------


class GoogleAdsConfig(DTO):
    customerId: str = Field(pattern=r"^[0-9]{10}$")
    loginCustomerId: str | None = Field(default=None, pattern=r"^[0-9]{10}$")
    developerToken: SecretStr
    accessToken: SecretStr
    apiVersion: str = Field(default="v21", pattern=r"^v[0-9]{2}$")


GAQL_LEVELS: dict[str, tuple[str, str, str]] = {
    # level: (resource, id field, name field)
    "account": ("customer", "customer.id", "customer.descriptive_name"),
    "campaign": ("campaign", "campaign.id", "campaign.name"),
    "ad_group": ("ad_group", "ad_group.id", "ad_group.name"),
    "keyword": (
        "keyword_view",
        "ad_group_criterion.criterion_id",
        "ad_group_criterion.keyword.text",
    ),
}
GAQL_METRICS = (
    "metrics.cost_micros, metrics.impressions, metrics.clicks, "
    "metrics.conversions, metrics.conversions_value"
)
GAQL_BODY = (
    r'\{"query": "SELECT [a-z_., ]+ FROM (customer|campaign|ad_group|keyword_view) '
    r"WHERE segments\.date BETWEEN '\d{4}-\d{2}-\d{2}' AND '\d{4}-\d{2}-\d{2}'\"\}"
    r'|\{"query": "SELECT conversion_action\.[a-z_., ]+ FROM conversion_action '
    r"WHERE conversion_action\.include_in_conversions_metric = TRUE\"\}"
)


def _camel(path: str) -> list[str]:
    return [re.sub(r"_([a-z])", lambda m: m.group(1).upper(), p) for p in path.split(".")]


def _dig(row: dict[str, Any], path: str) -> Any:
    value: Any = row
    for part in _camel(path):
        value = value.get(part) if isinstance(value, dict) else None
    return value


class GoogleAdsReporting:
    """Google Ads API searchStream with fixed GAQL templates. Reporting reads only."""

    provider = "google_ads"
    origin = "https://googleads.googleapis.com"

    def __init__(self, config: GoogleAdsConfig, client: httpx.Client | None = None):
        self.config, self.client = config, client or new_client(15)
        self.url = (
            f"{self.origin}/{config.apiVersion}/customers/"
            f"{config.customerId}/googleAds:searchStream"
        )
        self.guard = OperationGuard(
            self.origin,
            (
                Operation(
                    name="search_stream_report",
                    method="POST",
                    path=re.escape(httpx.URL(self.url).path),
                    body_pattern=GAQL_BODY,
                ),
            ),
        )

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.config.accessToken.get_secret_value()}",
            "developer-token": self.config.developerToken.get_secret_value(),
        }
        if self.config.loginCustomerId:
            headers["login-customer-id"] = self.config.loginCustomerId
        return headers

    def _stream(self, query: str) -> list[dict[str, Any]]:
        value = _read(
            lambda: guarded_json(
                self.client,
                self.guard,
                "POST",
                self.url,
                json_body={"query": query},
                headers=self._headers(),
                max_bytes=REPORT_BYTES,
            )
        )
        if not isinstance(value, list):
            raise PermanentVendorError("PROVIDER_SCHEMA_INVALID")
        results: list[dict[str, Any]] = []
        for batch in value:
            if not isinstance(batch, dict) or not isinstance(batch.get("results", []), list):
                raise PermanentVendorError("PROVIDER_SCHEMA_INVALID")
            results.extend(r for r in batch.get("results", []) if isinstance(r, dict))
        if len(results) > MAX_ROWS:
            raise PermanentVendorError("REPORT_TOO_LARGE")
        return results

    def attribution_models(self) -> dict[str, str]:
        rows = self._stream(
            "SELECT conversion_action.name, "
            "conversion_action.attribution_model_settings.attribution_model "
            "FROM conversion_action WHERE conversion_action.include_in_conversions_metric = TRUE"
        )
        return {
            str(_dig(r, "conversion_action.name")): str(
                _dig(r, "conversion_action.attribution_model_settings.attribution_model")
            )
            for r in rows[:20]
        }

    def report(self, request: ReportRequest) -> list[AdPerformanceRow]:
        if request.level not in GAQL_LEVELS:
            raise PermanentVendorError("REPORT_LEVEL_UNSUPPORTED")
        resource, id_field, name_field = GAQL_LEVELS[request.level]
        fields = ", ".join(
            dict.fromkeys(
                [
                    "customer.id",
                    "customer.currency_code",
                    "customer.time_zone",
                    id_field,
                    name_field,
                    "segments.date",
                ]
            )
        )
        # GAQL (not SQL) built only from fixed templates and validated ``date`` values; the
        # operation guard additionally pins the body to a SELECT on reporting resources.
        query = (
            f"SELECT {fields}, {GAQL_METRICS} FROM {resource} WHERE segments.date "  # nosec B608
            f"BETWEEN '{request.since.isoformat()}' AND '{request.until.isoformat()}'"
        )
        try:
            models = self.attribution_models()
        except PermanentVendorError:
            models = {}
        attribution = {
            "source": "google_ads",
            "conversionsMetric": "metrics.conversions (actions included in Conversions)",
            "valueMetric": "metrics.conversions_value",
            "models": "; ".join(f"{k}={v}" for k, v in sorted(models.items())) or "unavailable",
            "dateSegment": "segments.date in account time zone",
        }
        rows = []
        for r in self._stream(query):
            micros = _decimal(_dig(r, "metrics.cost_micros"))
            rows.append(
                AdPerformanceRow(
                    provider="google_ads",
                    level=request.level,
                    accountRef=str(_dig(r, "customer.id") or self.config.customerId),
                    entityRef=str(_dig(r, id_field)),
                    entityName=_dig(r, name_field),
                    date=date.fromisoformat(str(_dig(r, "segments.date"))),
                    timezone=str(_dig(r, "customer.time_zone") or "unknown"),
                    currency=str(_dig(r, "customer.currency_code")),
                    spend=(micros / Decimal(1_000_000)).quantize(Decimal("0.01")),
                    impressions=_int(_dig(r, "metrics.impressions")),
                    clicks=_int(_dig(r, "metrics.clicks")),
                    conversions=_decimal(_dig(r, "metrics.conversions")),
                    conversionValue=_decimal(_dig(r, "metrics.conversions_value")),
                    attribution=attribution,
                )
            )
        return rows


# --- Meta Marketing API ---------------------------------------------------------------------


AttributionWindow = Literal["1d_click", "7d_click", "28d_click", "1d_view", "7d_view"]


class MetaConfig(DTO):
    adAccountId: str = Field(pattern=r"^[0-9]{6,20}$")
    accessToken: SecretStr
    apiVersion: str = Field(default="v24.0", pattern=r"^v[0-9]{2}\.0$")
    conversionActionTypes: list[str] = Field(
        default_factory=lambda: ["offsite_conversion.fb_pixel_purchase"],
        min_length=1,
        max_length=10,
    )
    attributionWindows: list[AttributionWindow] = Field(
        default_factory=lambda: list[AttributionWindow](["7d_click", "1d_view"]), min_length=1
    )

    @model_validator(mode="after")
    def action_types(self) -> "MetaConfig":
        if any(not re.fullmatch(r"[a-z0-9_.]{2,80}", a) for a in self.conversionActionTypes):
            raise ValueError("META_ACTION_TYPE_INVALID")
        return self


META_LEVELS = {
    "account": ("account_id", "account_name"),
    "campaign": ("campaign_id", "campaign_name"),
    "ad_group": ("adset_id", "adset_name"),
    "ad": ("ad_id", "ad_name"),
}


class MetaAdsInsights:
    """Ads Insights reads (ads_read). No campaign, budget, bid or audience mutation."""

    provider = "meta"
    origin = "https://graph.facebook.com"
    max_pages = 20

    def __init__(self, config: MetaConfig, client: httpx.Client | None = None):
        self.config, self.client = config, client or new_client(15)
        account = f"/{config.apiVersion}/act_{config.adAccountId}"
        self.base = self.origin + account
        self.guard = OperationGuard(
            self.origin,
            (
                Operation(name="ads_insights", method="GET", path=re.escape(account) + "/insights"),
                Operation(name="ad_account_metadata", method="GET", path=re.escape(account)),
            ),
        )

    def _get(self, url: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.config.accessToken.get_secret_value()}"}
        value = _read(
            lambda: guarded_json(
                self.client,
                self.guard,
                "GET",
                url,
                params=params,
                headers=headers,
                max_bytes=REPORT_BYTES,
            )
        )
        if not isinstance(value, dict):
            raise PermanentVendorError("PROVIDER_SCHEMA_INVALID")
        return value

    def report(self, request: ReportRequest) -> list[AdPerformanceRow]:
        if request.level not in META_LEVELS:
            raise PermanentVendorError("REPORT_LEVEL_UNSUPPORTED")
        account = self._get(self.base, {"fields": "currency,timezone_name"})
        currency, timezone = account.get("currency"), account.get("timezone_name") or "unknown"
        id_field, name_field = META_LEVELS[request.level]
        level = {"ad_group": "adset"}.get(request.level, request.level)
        params: dict[str, Any] | None = {
            "level": level,
            "time_increment": "1",
            "limit": "500",
            "time_range": json.dumps(
                {"since": request.since.isoformat(), "until": request.until.isoformat()}
            ),
            "action_attribution_windows": json.dumps(self.config.attributionWindows),
            "fields": ",".join(
                [
                    "account_id",
                    id_field,
                    name_field,
                    "spend",
                    "impressions",
                    "clicks",
                    "actions",
                    "action_values",
                    "date_start",
                ]
            ),
        }
        url, rows, pages = f"{self.base}/insights", [], 0
        attribution = {
            "source": "meta",
            "attributionWindows": ",".join(self.config.attributionWindows),
            "conversionActionTypes": ",".join(self.config.conversionActionTypes),
            "dateSegment": "date_start in ad account time zone",
        }
        while url and pages < self.max_pages:
            page = self._get(url, params)
            pages += 1
            for r in page.get("data", []):
                if not isinstance(r, dict):
                    raise PermanentVendorError("PROVIDER_SCHEMA_INVALID")
                actions = {
                    a.get("action_type"): a.get("value")
                    for a in r.get("actions") or []
                    if isinstance(a, dict)
                }
                values = {
                    a.get("action_type"): a.get("value")
                    for a in r.get("action_values") or []
                    if isinstance(a, dict)
                }
                types = self.config.conversionActionTypes
                rows.append(
                    AdPerformanceRow(
                        provider="meta",
                        level=request.level,
                        accountRef=str(r.get("account_id") or self.config.adAccountId),
                        entityRef=str(r.get(id_field)),
                        entityName=r.get(name_field),
                        date=date.fromisoformat(str(r.get("date_start"))),
                        timezone=str(timezone),
                        currency=str(currency),
                        spend=_decimal(r.get("spend")),
                        impressions=_int(r.get("impressions")),
                        clicks=_int(r.get("clicks")),
                        conversions=sum((_decimal(actions.get(t)) for t in types), Decimal(0)),
                        conversionValue=sum((_decimal(values.get(t)) for t in types), Decimal(0)),
                        attribution=attribution,
                    )
                )
            # Follow cursor pagination only on the guarded insights path (checked again).
            nxt = (
                page.get("paging", {}).get("next") if isinstance(page.get("paging"), dict) else None
            )
            url, params = (nxt, None) if isinstance(nxt, str) else ("", None)
            if len(rows) > MAX_ROWS:
                raise PermanentVendorError("REPORT_TOO_LARGE")
        return rows


# --- LinkedIn Marketing API -----------------------------------------------------------------


class LinkedInConfig(DTO):
    adAccountId: str = Field(pattern=r"^[0-9]{5,20}$")
    accessToken: SecretStr
    apiVersion: str = Field(default="202511", pattern=r"^20[0-9]{4}$")


class LinkedInAdAnalytics:
    """Ad Analytics finder (q=analytics) and ad account currency. Reporting reads only."""

    provider = "linkedin"
    origin = "https://api.linkedin.com"

    def __init__(self, config: LinkedInConfig, client: httpx.Client | None = None):
        self.config, self.client = config, client or new_client(15)
        self.guard = OperationGuard(
            self.origin,
            (
                Operation(name="ad_analytics", method="GET", path=r"/rest/adAnalytics"),
                Operation(
                    name="ad_account",
                    method="GET",
                    path=r"/rest/adAccounts/" + re.escape(config.adAccountId),
                ),
            ),
        )

    def _get(self, url: str) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.config.accessToken.get_secret_value()}",
            "LinkedIn-Version": self.config.apiVersion,
            "X-Restli-Protocol-Version": "2.0.0",
        }
        value = _read(
            lambda: guarded_json(
                self.client, self.guard, "GET", url, headers=headers, max_bytes=REPORT_BYTES
            )
        )
        if not isinstance(value, dict):
            raise PermanentVendorError("PROVIDER_SCHEMA_INVALID")
        return value

    def report(self, request: ReportRequest) -> list[AdPerformanceRow]:
        if request.level not in ("account", "campaign"):
            raise PermanentVendorError("REPORT_LEVEL_UNSUPPORTED")
        account = self._get(f"{self.origin}/rest/adAccounts/{self.config.adAccountId}")
        currency = account.get("currency")

        def restli(d: date) -> str:
            return f"(year:{d.year},month:{d.month},day:{d.day})"

        urn = quote(f"urn:li:sponsoredAccount:{self.config.adAccountId}", safe="")
        # Rest.li 2.0 syntax must not be percent-encoded except inside URNs.
        url = (
            f"{self.origin}/rest/adAnalytics?q=analytics&pivot="
            f"{'ACCOUNT' if request.level == 'account' else 'CAMPAIGN'}"
            f"&timeGranularity=DAILY&dateRange=(start:{restli(request.since)},"
            f"end:{restli(request.until)})&accounts=List({urn})&fields=costInLocalCurrency,"
            "impressions,clicks,externalWebsiteConversions,conversionValueInLocalCurrency,"
            "dateRange,pivotValues"
        )
        attribution = {
            "source": "linkedin",
            "conversionsMetric": "externalWebsiteConversions",
            "windows": "per conversion rule in Campaign Manager",
            "dateSegment": "dateRange in UTC",
        }
        rows = []
        for r in self._get(url).get("elements", []):
            if not isinstance(r, dict):
                raise PermanentVendorError("PROVIDER_SCHEMA_INVALID")
            start = (r.get("dateRange") or {}).get("start") or {}
            pivots = r.get("pivotValues") or ["unknown"]
            rows.append(
                AdPerformanceRow(
                    provider="linkedin",
                    level=request.level,
                    accountRef=self.config.adAccountId,
                    entityRef=str(pivots[0]).rsplit(":", 1)[-1],
                    date=date(int(start["year"]), int(start["month"]), int(start["day"])),
                    timezone="UTC",
                    currency=str(currency),
                    spend=_decimal(r.get("costInLocalCurrency")),
                    impressions=_int(r.get("impressions")),
                    clicks=_int(r.get("clicks")),
                    conversions=_decimal(r.get("externalWebsiteConversions")),
                    conversionValue=_decimal(r.get("conversionValueInLocalCurrency")),
                    attribution=attribution,
                )
            )
        return rows


# --- Synthetic mock (local development, CI, disabled providers) -----------------------------


class SyntheticAdReporting:
    """Deterministic synthetic reporting for the fictional demo retailer's campaigns.
    Clearly labelled synthetic; never real media performance."""

    provider = "synthetic"

    def report(self, request: ReportRequest) -> list[AdPerformanceRow]:
        from growth.enterprise.demo_data import CAMPAIGNS

        rows = []
        days = (request.until - request.since).days + 1
        for c in CAMPAIGNS:
            for offset in range(days):
                day = request.since + timedelta(days=offset)
                # A small deterministic weekly wave keeps daily rows realistic but repeatable.
                wave = 1 + 0.08 * ((day.toordinal() % 7) - 3) / 3
                spend = Decimal(str(round(c["dailySpend"] * wave, 2)))
                clicks = int(spend / Decimal("1.6"))
                impressions = int(clicks / c["ctr"])
                conversions = Decimal(str(round(clicks * c["cvr"], 1)))
                rows.append(
                    AdPerformanceRow(
                        provider="synthetic",
                        level="campaign",
                        accountRef="summit-and-pine-ads",
                        entityRef=c["ref"],
                        entityName=c["name"],
                        date=day,
                        timezone="UTC",
                        currency="USD",
                        spend=spend,
                        impressions=impressions,
                        clicks=clicks,
                        conversions=conversions,
                        conversionValue=(conversions * Decimal(c["aov"])).quantize(Decimal("0.01")),
                        attribution={
                            "source": "synthetic",
                            "channel": c["channel"],
                            "note": "synthetic data",
                        },
                    )
                )
        return rows


CHANNEL = {
    "google_ads": "paid_search",
    "meta": "paid_social",
    "linkedin": "paid_social",
    "synthetic": "paid_search",
}


def summarize(rows: list[AdPerformanceRow]) -> dict[str, Any]:
    """Totals per currency. Currencies are never combined."""
    totals: dict[str, dict[str, Decimal | int]] = {}
    for r in rows:
        t = totals.setdefault(
            r.currency,
            {
                "spend": Decimal(0),
                "impressions": 0,
                "clicks": 0,
                "conversions": Decimal(0),
                "conversionValue": Decimal(0),
            },
        )
        t["spend"] += r.spend
        t["impressions"] += r.impressions
        t["clicks"] += r.clicks
        t["conversions"] += r.conversions
        t["conversionValue"] += r.conversionValue or 0
    return {
        currency: {
            **{k: str(v) if isinstance(v, Decimal) else v for k, v in t.items()},
            "ctr": (int(t["clicks"]) / int(t["impressions"])) if t["impressions"] else None,
            "costPerConversion": str(
                (Decimal(t["spend"]) / Decimal(t["conversions"])).quantize(Decimal("0.01"))
            )
            if t["conversions"]
            else None,
        }
        for currency, t in totals.items()
    }


class AdReportingProfile(DTO):
    region: Literal["us-east-1", "eu-west-1", "ap-southeast-2"]
    googleAds: GoogleAdsConfig | None = None
    meta: MetaConfig | None = None
    linkedin: LinkedInConfig | None = None


class AdReportingRegistry:
    """Per-tenant read-only reporting credentials; synthetic reporting in development only."""

    def __init__(self, profiles_json: str, region: str, development: bool):
        raw = json.loads(profiles_json or "{}")
        if not isinstance(raw, dict):
            raise ValueError("AD_REPORTING_PROFILES_INVALID")
        self.profiles = {t: AdReportingProfile.model_validate(v) for t, v in raw.items()}
        if any(p.region != region for p in self.profiles.values()):
            raise ValueError("AD_REPORTING_REGION_MISMATCH")
        self.development = development

    def available(self, tenant: str) -> list[str]:
        p = self.profiles.get(tenant)
        names = [
            n
            for n, c in (
                ("google_ads", p and p.googleAds),
                ("meta", p and p.meta),
                ("linkedin", p and p.linkedin),
            )
            if c
        ]
        return names + (["synthetic"] if self.development else [])

    def connector(self, tenant: str, provider: str) -> AdReportingConnector:
        p = self.profiles.get(tenant)
        if provider == "synthetic" and self.development:
            return SyntheticAdReporting()
        if p and provider == "google_ads" and p.googleAds:
            return GoogleAdsReporting(p.googleAds)
        if p and provider == "meta" and p.meta:
            return MetaAdsInsights(p.meta)
        if p and provider == "linkedin" and p.linkedin:
            return LinkedInAdAnalytics(p.linkedin)
        raise PermanentVendorError("REPORTING_PROVIDER_NOT_CONFIGURED")
