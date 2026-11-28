import warnings; warnings.filterwarnings("ignore")
import gc, numpy as np
from sklearn.metrics import roc_auc_score
import ml_nextday_limitup as M

print("当前 FEATS (%d):" % len(M.FEATS), M.FEATS)
df = M.build_dataset()
print("面板: %d 行, 正样本 %.2f%%" % (len(df), df["label"].mean() * 100))
folds = M.walk_forward_train(df)
print("folds:", len(folds))
aucs = []
for te, m, spw in folds:
    proba = m.predict_proba(te[M.FEATS].values)[:, 1]
    aucs.append(roc_auc_score(te["label"].values, proba))
    del te, proba, m; gc.collect()
aucs = np.array(aucs)
print("=== 接回后验证（净新增 ret_10d/ret_1d/amount_chg10）===")
print("per-fold AUC 均值 = %.4f (std %.4f, n=%d)" % (aucs.mean(), aucs.std(), len(aucs)))
print("对照基线: base12 per-fold=0.7484 | cand18 per-fold=0.7584")
print("结论: 接回后 per-fold AUC %.4f -> %s base12" %
      (aucs.mean(), "高于" if aucs.mean() > 0.7484 else "未高于"))
