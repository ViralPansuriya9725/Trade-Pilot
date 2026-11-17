"""
Option Chain Processing Engine.
Calculates PCR, Max Pain, ATM identification, and Greeks across option strikes.
"""

from typing import List, Dict, Any, Tuple
from datetime import datetime, date
import math

from app.schemas.market import OptionChainResponse, OptionStrikeData
from app.options.greeks import BlackScholesGreeks


class OptionChainEngine:
    @staticmethod
    def calculate_max_pain(strikes: List[OptionStrikeData]) -> float:
        """
        Calculates the Max Pain strike (strike where option writers experience minimum cumulative loss).
        Clearly labelled as an analytical theoretical metric.
        """
        if not strikes:
            return 0.0

        min_loss = float("inf")
        max_pain_strike = strikes[0].strike_price

        for target in strikes:
            t_strike = target.strike_price
            total_loss = 0.0

            for s in strikes:
                # Call loss if underlying expires at t_strike
                if t_strike > s.strike_price:
                    call_loss = (t_strike - s.strike_price) * s.ce_oi
                    total_loss += call_loss

                # Put loss if underlying expires at t_strike
                if t_strike < s.strike_price:
                    put_loss = (s.strike_price - t_strike) * s.pe_oi
                    total_loss += put_loss

            if total_loss < min_loss:
                min_loss = total_loss
                max_pain_strike = t_strike

        return max_pain_strike

    @staticmethod
    def calculate_pcr(strikes: List[OptionStrikeData]) -> Tuple[float, float]:
        """Calculates Put-Call Ratio by Open Interest and Volume."""
        total_ce_oi = sum(s.ce_oi for s in strikes)
        total_pe_oi = sum(s.pe_oi for s in strikes)
        total_ce_vol = sum(s.ce_volume for s in strikes)
        total_pe_vol = sum(s.pe_volume for s in strikes)

        pcr_oi = (total_pe_oi / total_ce_oi) if total_ce_oi > 0 else 1.0
        pcr_vol = (total_pe_vol / total_ce_vol) if total_ce_vol > 0 else 1.0

        return round(pcr_oi, 2), round(pcr_vol, 2)

    @staticmethod
    def identify_atm_strike(spot_price: float, strikes: List[float]) -> float:
        """Identifies nearest At-The-Money (ATM) strike price."""
        if not strikes:
            return spot_price
        return min(strikes, key=lambda s: abs(s - spot_price))
