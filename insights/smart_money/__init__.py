"""Smart money engine: relative strength, trend stages, base patterns and institutional accumulation for every NSE share.

panel.py    daily candles of all shares as one table, kept current from the NSE bhavcopy (prices and delivery)
scans.py    the rules: RS rating, Weinstein stages, trend template, VCP, Darvas box, pocket pivot, 10 EMA box and more
model.py    the ranking model that combines them, trained only on the past
study.py    what each rule and the model did on past prices
engine.py   the separate background process that keeps all of it current without slowing the app
"""
