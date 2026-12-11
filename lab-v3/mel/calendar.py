from datetime import date,datetime,timedelta
import re
from .core import TPE

def calendar_row_is_closed(label,notes=(),row_date=None):
    text=str(label)+' '+(' '.join(map(str,notes)) if isinstance(notes,(list,tuple)) else str(notes))
    closed_pattern='市場無交易|僅辦理結算交割|不交易'
    if re.search(closed_pattern,str(label)):return True
    if re.search(closed_pattern,text):
        # A last-trading-day note may describe the FOLLOWING settlement-only
        # dates (2023-01-17). Only apply a dated note to its referenced row.
        if row_date and ('開始交易' in str(label) or '最後交易' in str(label)):
            target=date.fromisoformat(row_date)
            clauses=[s for s in re.split('[。；\\n]',text) if re.search(closed_pattern,s)]
            for clause in clauses:
                refs={(int(m),int(d)) for m,d in re.findall(r'(\d{1,2})月(\d{1,2})日',clause)}
                if not refs or (target.month,target.day) in refs:return True
        else:return True
    return '開始交易' not in str(label) and '最後交易' not in str(label)

class Calendar:
    def __init__(self,records):
        self.holidays=set();self.years=set();self.revisions=[]
        for rec in records:
            data=rec['data']
            if str(data.get('stat','')).lower()!='ok' or not data.get('data'):continue
            self.years.add(rec['year']);self.revisions.append(rec.get('_id'))
            for row in data['data']:
                if calendar_row_is_closed(row[1],row[2:],row[0]):self.holidays.add(row[0])
    def is_open(self,d):
        d=date.fromisoformat(str(d))
        if d.year not in self.years:raise ValueError(f'official calendar missing: {d.year}')
        return d.weekday()<5 and d.isoformat() not in self.holidays
    def advance(self,d,n):
        d=date.fromisoformat(str(d));step=1 if n>=0 else -1;left=abs(n)
        while left:
            d+=timedelta(days=step)
            if self.is_open(d):left-=1
        return d.isoformat()
    def expected_close_date(self,at):
        if at.tzinfo is None:raise ValueError('timezone required')
        at=at.astimezone(TPE)
        d=at.date()
        if not self.is_open(d) or at.hour<16:return self.advance(d,-1)
        return d.isoformat()
    def expiry(self,code):
        m=re.fullmatch(r'(\d{4})(\d{2})(?:([WF])(\d))?',code)
        if not m:raise ValueError('unsupported contract code')
        y,mo=int(m[1]),int(m[2]);wd=4 if m[3]=='F' else 2;n=int(m[4]) if m[4] else 3
        d=date(y,mo,1);d+=timedelta(days=(wd-d.weekday())%7+7*(n-1))
        if d.month!=mo:raise ValueError('invalid expiry ordinal')
        # Official rule: business-day postponement. Actual listing, not this rule, activates contracts.
        while not self.is_open(d):d+=timedelta(days=1)
        return d.isoformat()

def night_trade_date(timestamp,calendar):
    dt=datetime.fromisoformat(timestamp)
    if dt.tzinfo is None:raise ValueError('timezone required')
    dt=dt.astimezone(TPE)
    if dt.hour>=15:
        if not calendar.is_open(dt.date()):raise ValueError('night session start is a closed date')
        return calendar.advance(dt.date(),1)
    if dt.hour<5:
        previous=dt.date()-timedelta(days=1)
        if not calendar.is_open(previous):raise ValueError('night session start is a closed date')
        return calendar.advance(previous,1)
    raise ValueError('not a night-session timestamp')
