# -*- coding: utf-8 -*-
"""Train NineSun's neural emotion/subtext model (affect-f16-v1):
Dual-branch LayerNorm (reader.bin 512-dim meaning + 1-3 char n-grams) + Modality Dropout
+ Semantic Gaussian Noise + SiLU Residual MLP + 5-Teacher Ensemble Distillation + SWA.
"""
import os, sys, json, time, argparse
import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "ai/meaning"))
import train_v2 as tv2


def load_tsv(path):
    ys, qs = [], []
    for line in open(path, encoding="utf-8"):
        if not line.strip():
            continue
        lab, q = line.rstrip("\n").split("\t", 1)
        ys.append(lab)
        qs.append(q)
    return ys, qs


def eval_affect(lg, y_true, labels, th=0.80, tag=""):
    info_id = labels.index("info")
    mx = lg.max(1, keepdims=True)
    p = np.exp(lg - mx)
    p /= p.sum(1, keepdims=True)
    pred = lg.argmax(1)
    top_p = p[np.arange(len(y_true)), pred]
    # Apply fallback threshold: if pred != info and top_p < th, falls back to info
    eff = np.where((pred != info_id) & (top_p < th), info_id, pred)

    emo_mask = y_true != info_id
    info_mask = y_true == info_id
    raw_acc = float((pred == y_true).mean())
    emo_top1 = float((pred[emo_mask] == y_true[emo_mask]).mean())
    emo_eff = float((eff[emo_mask] == y_true[emo_mask]).mean())
    info_spec = float((eff[info_mask] == info_id).mean())
    info_fp = int((eff[info_mask] != info_id).sum())
    emo_wrong_emo = int(((eff[emo_mask] != info_id) & (eff[emo_mask] != y_true[emo_mask])).sum())
    score = 100 * emo_eff + 40 * raw_acc - 6.0 * info_fp - 1.5 * emo_wrong_emo
    if tag:
        print(f"  [{tag:14s}] raw_acc={100*raw_acc:.1f}% emo_top1={100*emo_top1:.1f}% | th={th:.2f}: emo_ok={int((eff[emo_mask]==y_true[emo_mask]).sum())}/{int(emo_mask.sum())} ({100*emo_eff:.1f}%) wrong_emo={emo_wrong_emo} info_spec={100*info_spec:.1f}% (fp={info_fp}/{int(info_mask.sum())}) | sc={score:.1f}", flush=True)
    return score, raw_acc, emo_top1, emo_eff, info_spec, info_fp


def train_one(X_m, X_f, X_y, D_m, D_f, D_y, labels, H=128, B=8192, max_n=3,
              epochs=14, seed=1, lr=2.5e-3, elr=4e-3, fdrop=0.20, mdrop_e=0.25,
              mdrop_m=0.08, hdrop=0.15, ls=0.03, m_noise=0.03,
              teacher_prob=None, kd_alpha=0.0, kd_temp=1.5):
    rng = np.random.default_rng(seed)
    K = len(labels)
    model = tv2.ModelV2(K, H=H, B=B, ENC=512, seed=seed)
    N = len(X_y)
    w = np.ones(N, np.float32)
    info_id = labels.index("info")
    w[X_y == info_id] = 0.85

    t_idx = np.broadcast_to(np.arange(K, dtype=np.int32)[None, :], (256, K)) if teacher_prob is not None else None
    best = (-1e9, None, "")
    swa_sum = None
    swa_n = 0

    for ep in range(epochs):
        scale = 0.12 + 0.88 * 0.5 * (1.0 + np.cos(np.pi * ep / max(epochs - 1, 1)))
        if ep == 0:
            scale *= 0.6
        order = rng.permutation(N)
        loss_sum = 0.0
        nb = 0
        for s in range(0, N, 256):
            idx = order[s:s + 256]
            bm = X_m[idx]
            if m_noise > 0:
                bm = bm + rng.standard_normal(bm.shape).astype(np.float32) * np.float32(m_noise)
            ti = np.broadcast_to(np.arange(K, dtype=np.int32)[None, :], (len(idx), K)) if teacher_prob is not None else None
            tp = teacher_prob[idx] if teacher_prob is not None else None
            loss = model.step(
                bm, [X_f[i] for i in idx], X_y[idx], w[idx], rng,
                lr=lr * scale, elr=elr * scale, wd=2e-4, wd_e=2e-4,
                fdrop=fdrop, mdrop_e=mdrop_e, mdrop_m=mdrop_m, hdrop=hdrop, ls=ls,
                teach_idx=ti, teach_prob=tp, kd_alpha=kd_alpha, kd_temp=kd_temp
            )
            loss_sum += loss
            nb += 1

        if ep >= epochs - 5:
            if swa_sum is None:
                swa_sum = {k: getattr(model, k).copy() for k in tv2.ModelV2.DENSE_KEYS + ["E"]}
            else:
                for k in swa_sum:
                    swa_sum[k] += getattr(model, k)
            swa_n += 1

        if ep >= 4 or ep == epochs - 1:
            lg = model.forward_eval(D_m, D_f)
            sc, *_ = eval_affect(lg, D_y, labels, th=0.80, tag=f"s{seed}_e{ep+1}")
            if sc > best[0]:
                best = (sc, {k: getattr(model, k).copy() for k in tv2.ModelV2.DENSE_KEYS + ["E"]}, f"e{ep+1}")

    # Evaluate SWA
    if swa_sum is not None and swa_n >= 2:
        swa_w = {k: v / np.float32(swa_n) for k, v in swa_sum.items()}
        for k, v in swa_w.items():
            setattr(model, k, v.copy())
        lg = model.forward_eval(D_m, D_f)
        sc, *_ = eval_affect(lg, D_y, labels, th=0.80, tag=f"s{seed}_SWA")
        if sc > best[0]:
            best = (sc, swa_w, "SWA")

    for k, v in best[1].items():
        setattr(model, k, v.copy())
    return model, best[0], best[2]


def export_affect(model, labels, outdir, max_n=3, affect_min=0.80, temp=1.0):
    os.makedirs(outdir, exist_ok=True)
    P = model.P.astype(np.float32) / np.float32(temp)
    c = model.c.astype(np.float32) / np.float32(temp)
    order = ["Wm", "bm", "gm", "lbm", "E", "be", "ge", "lbe", "W2", "b2", "gh", "lbh"]
    parts = [getattr(model, k).astype(np.float32).ravel() for k in order] + [P.ravel(), c.ravel()]
    blob = np.concatenate(parts).astype("<f2")
    blob.tofile(os.path.join(outdir, "affect.bin"))
    meta = {
        "format": "affect-f16-v1",
        "labels": labels,
        "buckets": int(model.B),
        "hidden": int(model.H),
        "enc": int(model.ENC),
        "max_n": int(max_n),
        "affect_min": float(affect_min),
    }
    json.dump(meta, open(os.path.join(outdir, "affect.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print(f"Exported affect-f16-v1 to {outdir}: {blob.size} params ({blob.nbytes/1e6:.2f} MB), {len(labels)} labels, H={model.H}, B={model.B}, max_n={max_n}, min={affect_min}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/ns_work/r32/affect")
    ap.add_argument("--out", default="/tmp/ns_work/r32/affect/model")
    ap.add_argument("--export", default="")
    args = ap.parse_args()

    t0 = time.time()
    tr_y_s, tr_qs = load_tsv(f"{args.data}/train.tsv")
    dv_y_s, dv_qs = load_tsv(f"{args.data}/dev.tsv")
    tr_M = np.load(f"{args.data}/train_enc.npy").astype(np.float32)
    dv_M = np.load(f"{args.data}/dev_enc.npy").astype(np.float32)

    labels = sorted(set(tr_y_s))
    li = {l: i for i, l in enumerate(labels)}
    tr_y = np.array([li[l] for l in tr_y_s], dtype=np.int32)
    dv_y = np.array([li[l] for l in dv_y_s], dtype=np.int32)

    # Train 5 diverse teachers!
    teacher_cfgs = [
        dict(H=128, B=8192,  max_n=3, seed=11, mdrop_e=0.25, mdrop_m=0.08, fdrop=0.20, m_noise=0.03),
        dict(H=128, B=12288, max_n=3, seed=22, mdrop_e=0.35, mdrop_m=0.05, fdrop=0.25, m_noise=0.04),
        dict(H=160, B=8192,  max_n=4, seed=33, mdrop_e=0.28, mdrop_m=0.08, fdrop=0.22, m_noise=0.03),
        dict(H=128, B=8192,  max_n=4, seed=44, mdrop_e=0.32, mdrop_m=0.05, fdrop=0.22, m_noise=0.04),
        dict(H=160, B=12288, max_n=3, seed=55, mdrop_e=0.22, mdrop_m=0.10, fdrop=0.18, m_noise=0.02),
    ]
    print(f"Loaded Affect train={len(tr_qs)}, dev={len(dv_qs)}, K={len(labels)} in {time.time()-t0:.1f}s", flush=True)

    feat_cache = {}
    def get_feats(qs, B, max_n):
        key = (B, max_n, len(qs), qs[0])
        if key not in feat_cache:
            feat_cache[key] = [tv2.features(q, B=B, max_n=max_n) for q in qs]
        return feat_cache[key]

    dev_lg_sum = np.zeros((len(dv_qs), len(labels)), np.float32)
    tr_lg_sum = np.zeros((len(tr_qs), len(labels)), np.float32)

    for i, cfg in enumerate(teacher_cfgs):
        print(f"\n--- Teacher {i+1}/5: {cfg} ---", flush=True)
        tr_F = get_feats(tr_qs, cfg["B"], cfg["max_n"])
        dv_F = get_feats(dv_qs, cfg["B"], cfg["max_n"])
        m, sc, tag = train_one(tr_M, tr_F, tr_y, dv_M, dv_F, dv_y, labels, epochs=14, **cfg)
        dev_lg_sum += m.forward_eval(dv_M, dv_F)
        for s in range(0, len(tr_qs), 2048):
            tr_lg_sum[s:s+2048] += m.forward_eval(tr_M[s:s+2048], tr_F[s:s+2048])

    ens_dev_lg = dev_lg_sum / np.float32(len(teacher_cfgs))
    print("\n=== 5-Teacher Ensemble on DEV ===", flush=True)
    for th in [0.75, 0.80, 0.85]:
        eval_affect(ens_dev_lg, dv_y, labels, th=th, tag=f"ENS5_th{th:.2f}")

    # Soft targets at T=1.5
    T_d = np.float32(1.5)
    t_lg = (tr_lg_sum / np.float32(len(teacher_cfgs))) / T_d
    t_lg -= t_lg.max(1, keepdims=True)
    t_prob = np.exp(t_lg); t_prob /= t_prob.sum(1, keepdims=True)

    # Distill into compact student (H=128, B=8192, max_n=3, ~2.29 MB f16!) across 2 seeds
    best_stu = (-1e9, None, None)
    tr_F_s = get_feats(tr_qs, 8192, 3)
    dv_F_s = get_feats(dv_qs, 8192, 3)
    for sd, mde in [(101, 0.28), (202, 0.34)]:
        print(f"\n--- Distilled Student seed={sd} (H=128, B=8192, n=3) ---", flush=True)
        stu, sc, tag = train_one(
            tr_M, tr_F_s, tr_y, dv_M, dv_F_s, dv_y, labels,
            H=128, B=8192, max_n=3, epochs=16, seed=sd,
            mdrop_e=mde, mdrop_m=0.06, fdrop=0.22, m_noise=0.03, ls=0.02,
            teacher_prob=t_prob, kd_alpha=0.60, kd_temp=1.5
        )
        # Simulate f16 roundtrip for threshold selection
        for k in tv2.ModelV2.DENSE_KEYS + ["E"]:
            setattr(stu, k, getattr(stu, k).astype(np.float16).astype(np.float32))
        lg = stu.forward_eval(dv_M, dv_F_s)
        for th in [0.65, 0.70, 0.75, 0.80, 0.85]:
            s_th, _, _, _, _, fp = eval_affect(lg, dv_y, labels, th=th, tag=f"STU{sd}_th{th:.2f}")
            if fp <= 1 and s_th > best_stu[0]:
                best_stu = (s_th, stu, th)

    _, win_stu, win_th = best_stu
    print(f"\n=== WINNING STUDENT: th={win_th:.2f}, score={best_stu[0]:.1f} ===", flush=True)
    export_affect(win_stu, labels, args.out, max_n=3, affect_min=win_th, temp=1.0)
    if args.export:
        export_affect(win_stu, labels, args.export, max_n=3, affect_min=win_th, temp=1.0)
    print(f"Total time: {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
