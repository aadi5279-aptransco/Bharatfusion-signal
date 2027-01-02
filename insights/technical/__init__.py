"""Technical Analysis tab: one share, every timeframe, from completed Dhan candles.

ta        indicators (EMA, SMA, RSI, MACD, Stochastic RSI, ADX/DI, ATR, Supertrend, OBV, VWAP)
smc       swings, HH/HL/LH/LL, BOS/CHoCH, liquidity, order/breaker/mitigation blocks, fair value gaps, premium/discount
volume    relative volume, volume profile, VPA, VSA, delivery, footprint evidence
diverge   RSI, MACD, OBV and volume-price divergences
phase     Wyckoff-style market phase
plan      zones, breakout checks, trade plans and the final decision
data      fetching and building the timeframes
report    the whole analysis put together
study     the back-test of the swing and positional plans
"""
