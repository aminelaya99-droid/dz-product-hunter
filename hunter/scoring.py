"""Profit per delivered COD order, and the 100-point product score."""

from dataclasses import dataclass

MIN_MARGIN = 0.20
READY, OK, NO = "ready", "ok", "no"
VERDICTS = {READY: "جاهز للتيست", OK: "مقبول", NO: "غير منصوح"}


@dataclass(frozen=True)
class Rates:
    confirm_pct: float = 60
    deliver_pct: float = 65
    cpa_usd: float = 0.60
    usd_rate: float = 260
    confirm_cost: float = 100
    packaging: float = 30
    return_cost: float = 200
    other_cost: float = 0

    @property
    def orders_to_delivered(self):
        return self.confirm_pct / 100 * self.deliver_pct / 100

    @property
    def ads(self):
        return self.cpa_usd * self.usd_rate / self.orders_to_delivered

    @property
    def confirmation(self):
        return self.confirm_cost / (self.deliver_pct / 100)

    @property
    def returns(self):
        deliver = self.deliver_pct / 100
        return self.return_cost * (1 - deliver) / deliver

    @property
    def without_ads(self):
        return self.confirmation + self.returns + self.packaging + self.other_cost

    @property
    def total(self):
        return self.ads + self.without_ads


@dataclass(frozen=True)
class Profit:
    sell: float
    product_cost: float
    costs: float
    net: float
    margin: float
    break_even: float
    max_cpa_usd: float

    @property
    def margin_pct(self):
        return self.margin * 100

    @property
    def weak(self):
        return self.margin < MIN_MARGIN


def profit(rates, wholesale, sell, units=1):
    product_cost = wholesale * units
    net = sell - product_cost - rates.total
    before_ads = sell - product_cost - rates.without_ads
    return Profit(
        sell=sell,
        product_cost=product_cost,
        costs=rates.total,
        net=net,
        margin=net / sell,
        break_even=product_cost + rates.total,
        max_cpa_usd=max(0, before_ads * rates.orders_to_delivered / rates.usd_rate),
    )


def margin_points(margin):
    return max(0, min(25, round(margin * 50)))


def competition_points(pages):
    """Points out of 20 from the number of Algerian pages advertising the product."""
    table = [20, 19, 18, 18, 15, 13, 12]
    return table[pages] if pages < len(table) else max(0, 17 - pages)


def verdict(score, margin):
    if margin < MIN_MARGIN or score < 60:
        return NO
    return READY if score >= 75 else OK
