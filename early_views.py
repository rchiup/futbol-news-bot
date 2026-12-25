"""Estimate 24h Instagram views only after observing the first checkpoint."""
from datetime import datetime, timedelta
from math import log1p,expm1
from statistics import mean


def fit(rows):
    x=mean(r[1] for r in rows)
    y=mean(r[2] for r in rows)
    slope=sum((a-x)*(b-y) for _,a,b,_ in rows)/(1+sum((a-x)**2 for _,a,_,_ in rows))
    return y-slope*x,slope


def evaluate(data, now):
    rows=[]
    pending=[]
    for key,v in data.get("media",{}).items():
        cps=v.get("checkpoints",{})
        first=cps.get("1h",{})
        final=cps.get("24h",{})
        if first.get("views") is None or not 1<=first.get("age_h",0)<3:
            continue
        at=datetime.fromisoformat(first["at"])
        x=log1p(first["views"])
        if not final and timedelta()<=now-at<timedelta(hours=21):
            pending.append((key,x))
        if final.get("views") is not None and 24<=final.get("age_h",0)<=30 and final["views"]>=first["views"]:
            rows.append((at,x,log1p(final["views"]),datetime.fromisoformat(final["at"])))
    rows.sort()
    report=dict(n=len(rows),active=False,folds=[])
    if len(rows)<100:
        return report
    for part in (6,8):
        test=rows[len(rows)*part//10:len(rows)*(part+2)//10]
        train=[r for r in rows if r[3]<test[0][0]]
        if len(train)<40:
            return report
        a,b=fit(train)
        avg=mean(r[2] for r in train)
        report["folds"].append(dict(n=len(test),baseline=mean((y-avg)**2 for _,x,y,_ in test),
            early=mean((y-x)**2 for _,x,y,_ in test),error=mean((y-a-b*x)**2 for _,x,y,_ in test)))
    if all(f["error"]<.95*min(f["baseline"],f["early"]) for f in report["folds"]):
        a,b=fit(rows)
        report.update(active=True,forecast_24h={key:round(expm1(max(x,a+b*x)),1) for key,x in pending})
    return report
