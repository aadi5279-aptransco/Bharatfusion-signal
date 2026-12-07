"""Rupee ticks and board lots from the Dhan detailed master."""
from math import isfinite
import pandas as pd


def tick_rupees(paise):
    try:
        n=float(paise)/100
        return n if isfinite(n) and n>0 else None
    except (TypeError,ValueError):
        return None


def contract_terms(master,item,sid,expiry,strike,side):
    columns={'SECURITY_ID','SM_EXPIRY_DATE','UNDERLYING_SECURITY_ID','EXCH_ID','INSTRUMENT','OPTION_TYPE','STRIKE_PRICE','LOT_SIZE','TICK_SIZE'}
    if master is None or not columns<=set(master):return {}
    exchange='BSE' if item.get('segment')=='BSE_EQ' or item.get('symbol','').upper()=='SENSEX' else 'NSE'
    rows=master[(master['EXCH_ID']==exchange)&(master['INSTRUMENT']==('OPTIDX' if item.get('kind')=='index' else 'OPTSTK'))&
                (master['SECURITY_ID'].astype(str).str.removesuffix('.0')==str(sid))]
    if len(rows)!=1:return {}
    r=rows.iloc[0]
    try:
        lot=float(r.LOT_SIZE)
        if (str(r.UNDERLYING_SECURITY_ID).removesuffix('.0')!=str(item['id']) or
            str(pd.Timestamp(r.SM_EXPIRY_DATE).date())!=str(expiry) or r.OPTION_TYPE!=side or
            float(r.STRIKE_PRICE)!=float(strike) or not isfinite(lot) or lot<1 or not lot.is_integer()):
            return {}
        return {'lot_size':int(lot),'tick_size':tick_rupees(r.TICK_SIZE)}
    except (TypeError,ValueError):
        return {}
