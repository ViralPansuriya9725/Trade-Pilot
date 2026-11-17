"""
Options Analytical Engine: Black-Scholes Greeks & Implied Volatility (IV).
Calculates Delta, Gamma, Theta, Vega, Rho, and numerical IV for European options.
"""

import math
from typing import Tuple, Optional


def norm_cdf(x: float) -> float:
    """Standard normal cumulative distribution function approximation."""
    return (1.0 + math.erf(x / math.sqrt(2.0))) / 2.0


def norm_pdf(x: float) -> float:
    """Standard normal probability density function."""
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


class BlackScholesGreeks:
    @staticmethod
    def calculate_price(
        option_type: str,  # 'CE' or 'PE'
        spot: float,
        strike: float,
        time_to_expiry_years: float,
        risk_free_rate: float,
        volatility: float
    ) -> float:
        if time_to_expiry_years <= 0 or volatility <= 0:
            if option_type == "CE":
                return max(0.0, spot - strike)
            else:
                return max(0.0, strike - spot)

        d1 = (math.log(spot / strike) + (risk_free_rate + 0.5 * volatility * volatility) * time_to_expiry_years) / (volatility * math.sqrt(time_to_expiry_years))
        d2 = d1 - volatility * math.sqrt(time_to_expiry_years)

        if option_type == "CE":
            return spot * norm_cdf(d1) - strike * math.exp(-risk_free_rate * time_to_expiry_years) * norm_cdf(d2)
        else:
            return strike * math.exp(-risk_free_rate * time_to_expiry_years) * norm_cdf(-d2) - spot * norm_cdf(-d1)

    @staticmethod
    def calculate_greeks(
        option_type: str,  # 'CE' or 'PE'
        spot: float,
        strike: float,
        time_to_expiry_years: float,
        risk_free_rate: float = 0.07,  # 7% RBI benchmark risk-free rate
        volatility: float = 0.15
    ) -> Tuple[float, float, float, float]:
        """
        Calculates (Delta, Gamma, Theta, Vega).
        Theta returned as 1-day decay in currency points.
        Vega returned as 1% IV change in currency points.
        """
        if time_to_expiry_years <= 0 or volatility <= 0:
            delta = 1.0 if (option_type == "CE" and spot > strike) else (
                -1.0 if (option_type == "PE" and spot < strike) else 0.0
            )
            return delta, 0.0, 0.0, 0.0

        sqrt_t = math.sqrt(time_to_expiry_years)
        d1 = (math.log(spot / strike) + (risk_free_rate + 0.5 * volatility * volatility) * time_to_expiry_years) / (volatility * sqrt_t)
        d2 = d1 - volatility * sqrt_t

        pdf_d1 = norm_pdf(d1)

        # Delta
        if option_type == "CE":
            delta = norm_cdf(d1)
        else:
            delta = norm_cdf(d1) - 1.0

        # Gamma (identical for Call and Put)
        gamma = pdf_d1 / (spot * volatility * sqrt_t)

        # Theta (per day decay)
        term1 = -(spot * pdf_d1 * volatility) / (2.0 * sqrt_t)
        if option_type == "CE":
            term2 = -risk_free_rate * strike * math.exp(-risk_free_rate * time_to_expiry_years) * norm_cdf(d2)
            theta_annual = term1 + term2
        else:
            term2 = risk_free_rate * strike * math.exp(-risk_free_rate * time_to_expiry_years) * norm_cdf(-d2)
            theta_annual = term1 + term2
        theta_daily = theta_annual / 365.0

        # Vega (per 1% IV change = 0.01)
        vega = spot * sqrt_t * pdf_d1 * 0.01

        return round(delta, 4), round(gamma, 6), round(theta_daily, 2), round(vega, 2)

    @staticmethod
    def calculate_implied_volatility(
        option_type: str,
        market_price: float,
        spot: float,
        strike: float,
        time_to_expiry_years: float,
        risk_free_rate: float = 0.07,
        max_iterations: int = 50,
        precision: float = 1e-4
    ) -> float:
        """
        Solves for Implied Volatility via Newton-Raphson method with bisection fallback.
        """
        if market_price <= 0 or time_to_expiry_years <= 0:
            return 0.15

        # Lower bound check for intrinsic value
        intrinsic = max(0.0, spot - strike) if option_type == "CE" else max(0.0, strike - spot)
        if market_price < intrinsic:
            return 0.05

        # Newton-Raphson search
        sigma = 0.20  # initial 20% volatility seed
        for _ in range(max_iterations):
            price = BlackScholesGreeks.calculate_price(option_type, spot, strike, time_to_expiry_years, risk_free_rate, sigma)
            diff = price - market_price

            if abs(diff) < precision:
                return round(sigma, 4)

            # Vega derivative
            d1 = (math.log(spot / strike) + (risk_free_rate + 0.5 * sigma * sigma) * time_to_expiry_years) / (sigma * math.sqrt(time_to_expiry_years))
            vega = spot * math.sqrt(time_to_expiry_years) * norm_pdf(d1)

            if vega < 1e-8:
                break

            sigma -= diff / vega
            if sigma <= 0.001 or sigma > 5.0:
                break

        # Bisection Fallback
        low, high = 0.01, 3.0
        for _ in range(30):
            mid = (low + high) / 2.0
            price = BlackScholesGreeks.calculate_price(option_type, spot, strike, time_to_expiry_years, risk_free_rate, mid)
            diff = price - market_price

            if abs(diff) < precision:
                return round(mid, 4)

            if diff > 0:
                high = mid
            else:
                low = mid

        return round((low + high) / 2.0, 4)
