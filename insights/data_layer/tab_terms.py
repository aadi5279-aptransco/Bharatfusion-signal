"""Rupee ticks and board lots from the Dhan detailed master."""
from math import isfinite
import pandas as pd


def tick_rupees(paise):
    try:
        n=float(paise)/100
        return n if isfinite(n) and n>0 else None
    except (TypeError,ValueError):
        return None


# Dhan's contract file gives indices another number than its price feed does, so index options are matched by name.
INDEX_NAMES={'13':'NIFTY','25':'BANKNIFTY','51':'SENSEX','27':'FINNIFTY','442':'MIDCPNIFTY'}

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
        name=INDEX_NAMES.get(str(item['id'])) if item.get('kind')=='index' else None
        same=str(r.UNDERLYING_SECURITY_ID).removesuffix('.0')==str(item['id']) or (name is not None and str(r.get('UNDERLYING_SYMBOL','')).upper()==name)
        if (not same or
            str(pd.Timestamp(r.SM_EXPIRY_DATE).date())!=str(expiry) or r.OPTION_TYPE!=side or
            float(r.STRIKE_PRICE)!=float(strike) or not isfinite(lot) or lot<1 or not lot.is_integer()):
            return {}
        return {'lot_size':int(lot),'tick_size':tick_rupees(r.TICK_SIZE)}
    except (TypeError,ValueError):
        return {}

def next_stock_future(master,underlying,front,now):
    """Require the actual first and second distinct, unexpired Dhan stock futures expiries."""
    cols={'EXCH_ID','INSTRUMENT','UNDERLYING_SECURITY_ID','SECURITY_ID','SM_EXPIRY_DATE'}
    if master is None or not cols<=set(master) or underlying.get('segment')!='NSE_EQ':return None
    rows=master.loc[(master.EXCH_ID=='NSE')&(master.INSTRUMENT=='FUTSTK')&
                    (master.UNDERLYING_SECURITY_ID.astype(str).str.removesuffix('.0')==str(underlying['id']))].copy()
    rows['expiry']=pd.to_datetime(rows.SM_EXPIRY_DATE,errors='coerce').dt.date
    rows=rows[rows.expiry.notna() & (rows.expiry>=now.date())].sort_values('expiry')
    dates=list(rows.expiry.drop_duplicates())
    if len(dates)<2:return None
    current,following=(rows[rows.expiry==d] for d in dates[:2])
    if len(current)!=1 or len(following)!=1 or str(current.iloc[0].SECURITY_ID).removesuffix('.0')!=str(front.get('id')):
        return None
    row=following.iloc[0]
    return dict(id=str(row.SECURITY_ID).removesuffix('.0'),segment='NSE_FNO',instrument='FUTSTK',kind='future',
                symbol=str(row.get('SYMBOL_NAME',row.SECURITY_ID)),expiry=row.expiry.isoformat())
