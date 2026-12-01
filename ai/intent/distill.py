# -*- coding: utf-8 -*-
"""Multi-teacher ensemble distillation + SWA for NineSun Intent (intent-f32-v1).

Supports per-model checkpointed execution (--only T1|T2|T3|blend|S1|S2) so each
model finishes in ~5-6 minutes with zero timeout risk. Strictly selects on hold_dev
(first half of holdout.tsv) and verifies on hold_test (second half); never touches hold2.
"""
import argparse
import json
import os
import sys
import time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from train import BUCKETS, NGRAM, load, forward


def train_one(xs, y, enc_tr, dev, test, num_cls, *,
              D=48, hid=128, epochs=14, seed=1, base_lr=3.2e-3,
              drop=0.30, fdrop=0.15, ls=0.02, m_noise=0.02, wd=2e-4,
              swa_last=4, kd_probs=None, kd_alpha=0.60, kd_temp=1.5, tag="m", ckpt_path=None):
    rng = np.random.default_rng(seed)
    ENC = enc_tr.shape[1]
    E = (rng.standard_normal((BUCKETS, D)) * 0.08).astype(np.float32)
    W1 = (rng.standard_normal((D + ENC, hid)) * np.sqrt(2.0 / (D + ENC))).astype(np.float32)
    b1 = np.zeros(hid, dtype=np.float32)
    W2 = (rng.standard_normal((hid, num_cls)) * np.sqrt(1.0 / hid)).astype(np.float32)
    b2 = np.zeros(num_cls, dtype=np.float32)
    params = [E, W1, b1, W2, b2]
    m = [np.zeros_like(p) for p in params]
    v = [np.zeros_like(p) for p in params]
    e_step = np.zeros(BUCKETS, dtype=np.int32)
    B, step = 256, 0
    best = (-1.0, None, "none")
    swa_sum = None
    swa_n = 0
    invT = np.float32(1.0 / kd_temp)
    kd_scale = np.float32(kd_alpha * kd_temp)
    ce_scale = np.float32(1.0 - kd_alpha) if kd_probs is not None else np.float32(1.0)

    def eval_acc(P, X, Y, EN):
        correct = 0
        for s in range(0, len(X), 1024):
            _, _, _, lg = forward(P[0], P[1], P[2], P[3], P[4], X[s:s + 1024], EN[s:s + 1024])
            correct += int((lg.argmax(1) == Y[s:s + 1024]).sum())
        return correct / len(X)

    t0 = time.time()
    for epoch in range(epochs):
        scale = 0.10 + 0.90 * 0.5 * (1.0 + np.cos(np.pi * epoch / max(epochs - 1, 1)))
        lr = base_lr * scale
        order = rng.permutation(len(xs))
        for s in range(0, len(order), B):
            idx = order[s:s + B]
            batch = [xs[i] for i in idx]
            if fdrop > 0:
                batch = [[x for x in f if rng.random() >= fdrop] or f[:1] for f in batch]
            en = enc_tr[idx]
            if m_noise > 0:
                en = en + rng.standard_normal(en.shape).astype(np.float32) * np.float32(m_noise)
            h0 = np.zeros((len(batch), D + ENC), dtype=np.float32)
            for i, f in enumerate(batch):
                h0[i, :D] = E[f].mean(axis=0)
            h0[:, D:] = en
            keep = (rng.random(h0.shape) > drop).astype(np.float32) / np.float32(1.0 - drop)
            h0 = h0 * keep
            z1 = h0 @ W1 + b1
            a1 = np.maximum(z1, 0)
            lg = a1 @ W2 + b2
            p = np.exp(lg - lg.max(1, keepdims=True))
            p /= p.sum(1, keepdims=True)
            if ls > 0:
                g_ce = p - (ls / num_cls)
                g_ce[np.arange(len(idx)), y[idx]] -= (1.0 - ls)
            else:
                g_ce = p.copy()
                g_ce[np.arange(len(idx)), y[idx]] -= 1.0
            if kd_probs is not None:
                lgt = lg * invT
                pt = np.exp(lgt - lgt.max(1, keepdims=True))
                pt /= pt.sum(1, keepdims=True)
                g_kd = pt - kd_probs[idx]
                g = (ce_scale * g_ce + kd_scale * g_kd) / len(idx)
            else:
                g = g_ce / len(idx)
            gW2 = a1.T @ g
            gb2 = g.sum(0)
            ga1 = g @ W2.T
            gz1 = ga1 * (z1 > 0)
            gW1 = h0.T @ gz1
            gb1 = gz1.sum(0)
            gW1 += wd * W1
            gW2 += wd * W2
            gh0 = (gz1 @ W1[:D].T) * keep[:, :D]
            step += 1
            bc1, bc2 = 1.0 - 0.9 ** step, 1.0 - 0.999 ** step
            for k, gg in [(1, gW1), (2, gb1), (3, gW2), (4, gb2)]:
                m[k] = 0.9 * m[k] + 0.1 * gg
                v[k] = np.maximum(0.999 * v[k] + 0.001 * gg * gg, np.float32(1e-18))
                params[k] -= lr * (m[k] / bc1) / (np.sqrt(v[k] / bc2) + 1e-8)
            flat_idx = []
            flat_val = []
            for i, f in enumerate(batch):
                g_row = gh0[i] / len(f)
                flat_idx.extend(f)
                flat_val.append(np.broadcast_to(g_row, (len(f), D)))
            all_i = np.array(flat_idx, dtype=np.int32)
            all_g = np.concatenate(flat_val, axis=0)
            uniq, inv = np.unique(all_i, return_inverse=True)
            g_u = np.zeros((len(uniq), D), dtype=np.float32)
            np.add.at(g_u, inv, all_g)
            e_step[uniq] += 1
            st = e_step[uniq]
            m[0][uniq] = 0.9 * m[0][uniq] + 0.1 * g_u
            v[0][uniq] = np.maximum(0.999 * v[0][uniq] + 0.001 * g_u * g_u, np.float32(1e-18))
            mh_e = m[0][uniq] / (1.0 - 0.9 ** st)[:, None]
            vh_e = v[0][uniq] / (1.0 - 0.999 ** st)[:, None]
            E[uniq] = E[uniq] * (1.0 - lr * 1e-4) - lr * mh_e / (np.sqrt(vh_e) + 1e-8)

        d_acc = eval_acc(params, *dev)
        if swa_last > 0 and epoch >= epochs - swa_last:
            if swa_sum is None:
                swa_sum = [p_.copy() for p_ in params]
            else:
                for i in range(len(params)):
                    swa_sum[i] += params[i]
            swa_n += 1
        if d_acc > best[0]:
            best = (d_acc, [p_.copy() for p_ in params], f"e{epoch+1}")
            if ckpt_path:
                save_ckpt(ckpt_path, best[1], best[0], 0.0)
        if (epoch + 1) >= 5 or epoch == epochs - 1:
            print(f"  [{tag}] ep {epoch+1:2d}/{epochs} lr={lr:.4f} dev={d_acc:.4f} ({time.time()-t0:.0f}s)", flush=True)

    if swa_n >= 2:
        swa_p = [s / np.float32(swa_n) for s in swa_sum]
        swa_acc = eval_acc(swa_p, *dev)
        print(f"  [{tag}] SWA_{swa_n} dev={swa_acc:.4f}", flush=True)
        if swa_acc >= best[0]:
            best = (swa_acc, swa_p, f"SWA_{swa_n}")

    test_acc = eval_acc(best[1], *test)
    print(f"==> [{tag}] BEST={best[2]} dev={best[0]:.4f} test={test_acc:.4f} ({time.time()-t0:.1f}s)", flush=True)
    return best[1], best[0], test_acc


def get_logits(params, X, EN, bs=2048):
    out = np.empty((len(X), params[4].shape[0]), dtype=np.float32)
    for s in range(0, len(X), bs):
        e = min(s + bs, len(X))
        _, _, _, out[s:e] = forward(params[0], params[1], params[2], params[3], params[4], X[s:e], EN[s:e])
    return out


def save_ckpt(path, params, dev_acc, test_acc):
    np.savez(path, E=params[0], W1=params[1], b1=params[2], W2=params[3], b2=params[4],
             dev_acc=np.float32(dev_acc), test_acc=np.float32(test_acc))


def load_ckpt(path):
    d = np.load(path)
    return [d["E"], d["W1"], d["b1"], d["W2"], d["b2"]], float(d["dev_acc"]), float(d["test_acc"])


def export_intent(params, mu, sd, labels, outdir):
    os.makedirs(outdir, exist_ok=True)
    D = params[0].shape[1]
    hid = params[1].shape[1]
    ENC = mu.shape[0]
    meta = {"format": "intent-f32-v1", "labels": labels, "buckets": BUCKETS, "dim": int(D), "hidden": int(hid), "ngram": list(NGRAM), "enc": int(ENC)}
    with open(f"{outdir}/intent.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    with open(f"{outdir}/intent.bin", "wb") as f:
        for p_ in params:
            f.write(p_.astype("<f4").tobytes())
        f.write(mu.astype("<f4").tobytes())
        f.write(sd.astype("<f4").tobytes())
    print(f"Exported intent-f32-v1 to {outdir}: {sum(p_.size for p_ in params)*4//1024} KB (D={D}, H={hid})")


CFGS = {
    "T1": dict(tag="T1_d48h128", D=48, hid=128, epochs=14, seed=11, drop=0.28, fdrop=0.14, m_noise=0.02, ls=0.02),
    "T2": dict(tag="T2_d48h192", D=48, hid=192, epochs=14, seed=22, drop=0.32, fdrop=0.16, m_noise=0.03, ls=0.02),
    "T3": dict(tag="T3_d64h160", D=64, hid=160, epochs=14, seed=33, drop=0.30, fdrop=0.15, m_noise=0.02, ls=0.02),
    "S1": dict(tag="S1_a55_d48h128", D=48, hid=128, epochs=15, seed=101, drop=0.24, fdrop=0.14, m_noise=0.015, ls=0.015, kd_alpha=0.55),
    "S2": dict(tag="S2_a60_d64h160", D=64, hid=160, epochs=15, seed=202, drop=0.26, fdrop=0.14, m_noise=0.015, ls=0.015, kd_alpha=0.60),
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--train", required=True)
    ap.add_argument("--hold", required=True)
    ap.add_argument("--train-enc", required=True)
    ap.add_argument("--hold-enc", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--kd-temp", type=float, default=1.5)
    ap.add_argument("--only", choices=["T1", "T2", "T3", "blend", "S1", "S2", "export"], required=True)
    ap.add_argument("--export-dir", default="")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    t0 = time.time()
    xs, ys = load(args.train)
    hx, hy = load(args.hold)
    raw_tr = np.load(args.train_enc)
    raw_ho = np.load(args.hold_enc)
    mu, sd = raw_tr.mean(0), raw_tr.std(0) + 1e-4
    enc_tr = ((raw_tr - mu) / sd).astype(np.float32)
    enc_ho = ((raw_ho - mu) / sd).astype(np.float32)

    labels = sorted(set(ys))
    li = {l: i for i, l in enumerate(labels)}
    y = np.array([li[l] for l in ys])
    hyi = np.array([li[l] for l in hy])
    half = len(hx) // 2
    dev = (hx[:half], hyi[:half], enc_ho[:half])
    test = (hx[half:], hyi[half:], enc_ho[half:])
    print(f"Loaded train={len(xs)}, hold_dev={half}, hold_test={len(hx)-half}, K={len(labels)} in {time.time()-t0:.1f}s", flush=True)

    kd_path = os.path.join(args.out, "kd_probs.npy")
    if args.only in ("T1", "T2", "T3"):
        cfg = CFGS[args.only]
        p_, da, ta = train_one(xs, y, enc_tr, dev, test, len(labels), **cfg)
        save_ckpt(os.path.join(args.out, f"{args.only}.npz"), p_, da, ta)
    elif args.only == "blend":
        teachers = []
        lg_dev_sum = lg_test_sum = None
        for k in ("T1", "T2", "T3"):
            p_, da, ta = load_ckpt(os.path.join(args.out, f"{k}.npz"))
            print(f"  Loaded {k}: dev={da:.4f} test={ta:.4f}")
            teachers.append(p_)
            ld = get_logits(p_, dev[0], dev[2])
            lt = get_logits(p_, test[0], test[2])
            lg_dev_sum = ld if lg_dev_sum is None else lg_dev_sum + ld
            lg_test_sum = lt if lg_test_sum is None else lg_test_sum + lt
        print(f"=== 3-Teacher Ensemble: hold_dev={(lg_dev_sum.argmax(1)==dev[1]).mean():.4f} hold_test={(lg_test_sum.argmax(1)==test[1]).mean():.4f} ===", flush=True)
        lg_tr = None
        for p_ in teachers:
            lg = get_logits(p_, xs, enc_tr)
            lg_tr = lg if lg_tr is None else lg_tr + lg
        lg_tr = (lg_tr / np.float32(len(teachers))) / np.float32(args.kd_temp)
        lg_tr -= lg_tr.max(1, keepdims=True)
        kd_probs = np.exp(lg_tr)
        kd_probs /= kd_probs.sum(1, keepdims=True)
        np.save(kd_path, kd_probs.astype(np.float32))
        print(f"Saved {kd_path} in {time.time()-t0:.1f}s", flush=True)
    elif args.only in ("S1", "S2"):
        kd_probs = np.load(kd_path)
        cfg = CFGS[args.only]
        p_, da, ta = train_one(xs, y, enc_tr, dev, test, len(labels),
                               kd_probs=kd_probs, kd_temp=args.kd_temp, **cfg)
        save_ckpt(os.path.join(args.out, f"{args.only}.npz"), p_, da, ta)
    elif args.only == "export":
        cands = []
        for k in ("T1", "T3", "S1", "S2"):
            fp = os.path.join(args.out, f"{k}.npz")
            if os.path.exists(fp):
                p_, da, ta = load_ckpt(fp)
                print(f"  Candidate {k} (D={p_[0].shape[1]}, H={p_[1].shape[1]}): dev={da:.4f} test={ta:.4f}")
                cands.append((da, ta, k, p_))
        cands.sort(key=lambda x: x[0], reverse=True)
        da, ta, k, p_ = cands[0]
        print(f"=== WINNER: {k} dev={da:.4f} test={ta:.4f} ===")
        export_intent(p_, mu, sd, labels, args.export_dir or args.out)


if __name__ == "__main__":
    main()
