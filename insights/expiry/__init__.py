"""Expiry intelligence: option-chain positioning, futures OI, SMC price action, a big-move radar, trap detection and
evidence-scored CE/PE setups for index, stock and MCX Crude Oil options. Read-only market data; no order is ever placed.

Modules
  greeks    Black's formula greeks on the forward (gamma, vega, theta) when the chain carries none
  chain     per-strike table, CE/PE positioning, walls, PCR, max pain, expected move, theoretical gamma, unusual activity
  futures   futures price and OI build-up (the primary long/short classification)
  price     multi-timeframe trend, indicators, SMC structure, liquidity, sweeps, FVG and order-block states
  diverge   the price/volume/OI divergence table
  radar     the big-move radar and trap detection
  setup     the 100-point score, the CE/PE/NO TRADE decision, ATM selection and premium levels
  store     timestamped chain snapshots, the ATM IV history, issued signals and alert states
  engine    fetching, caching, the background schedules and the dashboard summary
  study     the back-test on Dhan's expired-option candles
"""
