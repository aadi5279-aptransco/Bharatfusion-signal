"""What could NIFTY and SENSEX do in the next session? The Premarket analysis tab (the user, 2 January 2027).

  world.py    daily history of the two indices, India VIX, Bank Nifty and the world markets (the public chart data the app already uses)
  model.py    the tested part: chance of an up day, expected range, chance that a level is touched; coefficients in model.json
  study.py    how it was tested, and the results
  levels.py   the ladder of levels a trader marks for tomorrow: pivots, CPR, earlier highs and lows, Fibonacci, averages, trendlines, zones, option walls
  report.py   every analysis of the app for one index, put together into a plan with scenarios
  desk.py     when it runs (from the close to 9:00 of the next session, at weekends and on holidays too), what it saves, and how its plans turned out
"""
