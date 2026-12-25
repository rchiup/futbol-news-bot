"""Offline trainer. CatBoost is needed only on the training machine."""
import json
import math
import itertools
from statistics import mean
from datetime import datetime,timedelta
import social_learning as sl

FIELDS=("topic","section","opening")


def vector(row):
    return [row[k] for k in FIELDS]


def fit(rows):
    from catboost import CatBoostRegressor
    xs=[vector(r) for r in rows]
    ys=[math.log1p(r["views"]) for r in rows]
    model=CatBoostRegressor(iterations=80,depth=4,l2_leaf_reg=10,learning_rate=.06,
            random_seed=42,verbose=False,allow_writing_files=False,thread_count=2,
            cat_features=[0,1,2],one_hot_max_size=12,loss_function="RMSE")
    model.fit(xs,ys)
    return model


def benchmark(rows,platform):
    rows=sorted(rows,key=lambda r:r["at"])
    result=dict(n=len(rows),active=False)
    if len(rows)<100 or sum(r["views"]>0 for r in rows)<25:
        return result
    evaluations=[]
    for part in (6,8):
        test=rows[len(rows)*part//10:len(rows)*(part+2)//10]
        cutoff=datetime.fromisoformat(test[0]["at"])-timedelta(hours=30)
        train=[r for r in rows if datetime.fromisoformat(r["at"])<cutoff]
        if len(train)<40 or len(set(r["views"] for r in train))<2 or len(set(tuple(vector(r)) for r in train))<2:
            return result
        base=mean(math.log1p(r["views"]) for r in train)
        intercept,weights=sl.ridge_fit([(sl.terms(r),math.log1p(r["views"])) for r in train])
        cat=fit(train).predict([vector(r) for r in test])
        actual=[math.log1p(r["views"]) for r in test]
        def mse(values):
            return mean((float(y)-pred)**2 for y,pred in zip(values,actual))
        evaluations.append(dict(train=len(train),test=len(test),mean=mse([base]*len(test)),
                ridge=mse([intercept+sum(weights.get(k,0) for k in sl.terms(r)) for r in test]),
                cat=mse(cat)))
    result["folds"]=evaluations
    if all(f["cat"] < .95*min(f["mean"],f["ridge"]) for f in evaluations):
        grid=list(itertools.product([*sl.TOPICS,"otros"],[*sl.SECTIONS,"Actualidad"],["pregunta","cifra","declarativo"]))
        model=fit(rows)
        base=mean(math.log1p(r["views"]) for r in rows)
        result.update(active=True, effects={"|".join(k):round(float(v)-base,5)
                       for k,v in zip(grid,model.predict([list(g) for g in grid]))})
    return result


if __name__=="__main__":
    import sys
    data=json.load(open(sys.argv[1]))
    result={p:benchmark(data.get(p,[]),p) for p in sl.NETWORKS}
    json.dump(result,sys.stdout,indent=1)
