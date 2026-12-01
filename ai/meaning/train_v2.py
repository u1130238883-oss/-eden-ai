# -*- coding: utf-8 -*-
"""NineSun 意思比對模型 v2（meaning-f16-v2，純 NumPy 手寫反向傳播）：
雙分支 LayerNorm 融合（閱讀模型 512 維語意分支 + 1~3 字 n-gram 雜湊分支）
→ 模態丟棄（Modality Dropout）→ SiLU 殘差雙層 MLP → LayerNorm → Softmax 分類。
支援：Sparse AdamW（防 E 膨脹與 Adagrad 凍結）、餘弦學習率＋暖身、標籤平滑、
邊際感知可驗證獎勵（Margin-Aware RL）、EMA 權重平均、以及 Top-K 教師集成蒸餾。"""
import os, sys, json, time, argparse
import numpy as np


def fnv1a(s):
    h = 0x811C9DC5
    for b in s.encode('utf-8'):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def normalize(q):
    q = q.strip().lower()
    for ch in "？?！!。，,、～~ ":
        q = q.replace(ch, "")
    return q


def features(q, B=16384, max_n=3):
    t = "^" + normalize(q) + "$"
    out = set()
    for n in range(1, max_n + 1):
        for i in range(len(t) - n + 1):
            out.add(fnv1a(t[i:i + n]) % B)
    return np.array(sorted(out), dtype=np.int32)


def ln_fwd(x, g, b, eps=1e-5):
    mu = x.mean(-1, keepdims=True)
    xc = x - mu
    inv = 1.0 / np.sqrt((xc * xc).mean(-1, keepdims=True) + eps)
    xn = xc * inv
    return xn * g + b, (xn, inv, g)


def ln_bwd(dy, cache):
    xn, inv, g = cache
    H = dy.shape[-1]
    dg = (dy * xn).sum(0)
    db = dy.sum(0)
    dxn = dy * g
    dx = (inv / H) * (H * dxn - dxn.sum(-1, keepdims=True) - xn * (dxn * xn).sum(-1, keepdims=True))
    return dx, dg, db


def silu_fwd(x):
    # Numerically stable sigmoid
    sig = np.where(x >= 0, 1.0 / (1.0 + np.exp(-np.clip(x, -30, 30))), np.exp(np.clip(x, -30, 30)) / (1.0 + np.exp(np.clip(x, -30, 30))))
    return x * sig, (x, sig)


def silu_bwd(dy, cache):
    x, sig = cache
    return dy * (sig * (1.0 + x * (1.0 - sig)))


class ModelV2:
    DENSE_KEYS = ['Wm', 'bm', 'gm', 'lbm', 'be', 'ge', 'lbe', 'W2', 'b2', 'gh', 'lbh', 'P', 'c']

    def __init__(self, K, H=256, B=24576, ENC=512, seed=1):
        self.K, self.H, self.B, self.ENC = K, H, B, ENC
        rng = np.random.default_rng(seed)
        self.Wm = (rng.standard_normal((ENC, H)) * (1.0 / np.sqrt(ENC))).astype(np.float32)
        self.bm = np.zeros(H, np.float32)
        self.gm = np.ones(H, np.float32)
        self.lbm = np.zeros(H, np.float32)

        self.E = (rng.standard_normal((B, H)) * 0.02).astype(np.float32)
        self.be = np.zeros(H, np.float32)
        self.ge = np.ones(H, np.float32)
        self.lbe = np.zeros(H, np.float32)

        self.W2 = (rng.standard_normal((H, H)) * (1.0 / np.sqrt(H))).astype(np.float32)
        self.b2 = np.zeros(H, np.float32)
        self.gh = np.ones(H, np.float32)
        self.lbh = np.zeros(H, np.float32)

        self.P = (rng.standard_normal((K, H)) * (1.0 / np.sqrt(H))).astype(np.float32)
        self.c = np.zeros(K, np.float32)

        # AdamW state for dense params
        self.m = {k: np.zeros_like(getattr(self, k)) for k in self.DENSE_KEYS}
        self.v = {k: np.zeros_like(getattr(self, k)) for k in self.DENSE_KEYS}
        self.t = 0

        # Per-row RMSProp state for E (7.5x faster than np.add.at, no monotonic Adagrad freeze, decoupled WD)
        self.Eg = np.full(B, 1e-4, np.float32)

    def _pool_e(self, F):
        N = len(F)
        out = np.empty((N, self.H), np.float32)
        E = self.E
        for i, f in enumerate(F):
            out[i] = E[f].sum(0) * np.float32(1.0 / np.sqrt(len(f)))
        return out + self.be

    def forward_eval(self, M, F):
        zm, _ = ln_fwd(M @ self.Wm + self.bm, self.gm, self.lbm)
        ze, _ = ln_fwd(self._pool_e(F), self.ge, self.lbe)
        u, _ = silu_fwd(zm + ze)
        r, _ = silu_fwd(u @ self.W2 + self.b2)
        h, _ = ln_fwd(u + r, self.gh, self.lbh)
        return h @ self.P.T + self.c

    def step(self, M, F, y, w, rng, lr=2e-3, elr=8e-3, wd=1e-4, wd_e=1e-4,
             fdrop=0.20, mdrop_e=0.20, mdrop_m=0.10, hdrop=0.10, ls=0.03,
             teach_idx=None, teach_prob=None, kd_alpha=0.0, kd_temp=2.0):
        N = len(y)
        # 1. Feature dropout on n-grams
        if fdrop > 0:
            F_new = []
            for f in F:
                if len(f) > 1:
                    sub = f[rng.random(len(f)) >= fdrop]
                    F_new.append(sub if len(sub) > 0 else f[:1])
                else:
                    F_new.append(f)
            F = F_new

        zm_raw = M @ self.Wm + self.bm
        zm, c_lnm = ln_fwd(zm_raw, self.gm, self.lbm)

        ze_raw = self._pool_e(F)
        ze, c_lne = ln_fwd(ze_raw, self.ge, self.lbe)

        # 2. Modality dropout (never drop both branches on same sample)
        mask_m = np.ones((N, 1), np.float32)
        mask_e = np.ones((N, 1), np.float32)
        if mdrop_e > 0 or mdrop_m > 0:
            r_u = rng.random(N)
            drop_e = r_u < mdrop_e
            drop_m = (r_u >= mdrop_e) & (r_u < mdrop_e + mdrop_m)
            mask_e[drop_e] = 0.0
            mask_m[drop_m] = 0.0
            if mdrop_e > 0:
                mask_e[~drop_e] = np.float32(1.0 / (1.0 - mdrop_e))
            if mdrop_m > 0:
                mask_m[~drop_m] = np.float32(1.0 / (1.0 - mdrop_m))

        fused = zm * mask_m + ze * mask_e
        u, c_su = silu_fwd(fused)

        r_pre = u @ self.W2 + self.b2
        r, c_sr = silu_fwd(r_pre)

        if hdrop > 0:
            r_mask = (rng.random(r.shape) >= hdrop).astype(np.float32) * np.float32(1.0 / (1.0 - hdrop))
            r_drop = r * r_mask
        else:
            r_mask = None
            r_drop = r

        h, c_lnh = ln_fwd(u + r_drop, self.gh, self.lbh)
        lg = h @ self.P.T + self.c

        # Softmax
        lg_s = lg - lg.max(1, keepdims=True)
        p = np.exp(lg_s)
        p /= p.sum(1, keepdims=True)

        w_norm = (w / w.sum()).astype(np.float32)
        rows_ar = np.arange(N)

        # Hard loss + gradient
        if ls > 0:
            hard_loss = -(w_norm * ((1.0 - ls) * np.log(p[rows_ar, y] + 1e-9) + ls * np.log(p + 1e-9).mean(1))).sum()
            d_hard = p - np.float32(ls / self.K)
            d_hard[rows_ar, y] -= np.float32(1.0 - ls)
        else:
            hard_loss = -(w_norm * np.log(p[rows_ar, y] + 1e-9)).sum()
            d_hard = p.copy()
            d_hard[rows_ar, y] -= np.float32(1.0)

        if kd_alpha > 0 and teach_idx is not None:
            lg_t = lg * np.float32(1.0 / kd_temp)
            lg_t -= lg_t.max(1, keepdims=True)
            pt = np.exp(lg_t)
            pt /= pt.sum(1, keepdims=True)
            if teach_idx.shape[1] < self.K:
                rem = np.maximum(np.float32(0.0), np.float32(1.0) - teach_prob.sum(1, keepdims=True))
                tail_p = rem / np.float32(self.K - teach_idx.shape[1])
                d_kd = pt - tail_p
                for j in range(teach_idx.shape[1]):
                    d_kd[rows_ar, teach_idx[:, j]] -= (teach_prob[:, j] - tail_p[:, 0])
            else:
                d_kd = pt - teach_prob
            kd_loss = -(w_norm * (teach_prob * np.log(pt[rows_ar[:, None], teach_idx] + 1e-9)).sum(1)).sum() * (kd_temp * kd_temp)
            loss = float((1.0 - kd_alpha) * hard_loss + kd_alpha * kd_loss)
            d = (np.float32(1.0 - kd_alpha) * d_hard + np.float32(kd_alpha * kd_temp) * d_kd) * w_norm[:, None]
        else:
            loss = float(hard_loss)
            d = d_hard * w_norm[:, None]

        # Backprop
        grads = {}
        grads['P'] = d.T @ h
        grads['c'] = d.sum(0)
        dh = d @ self.P

        dh_raw, grads['gh'], grads['lbh'] = ln_bwd(dh, c_lnh)
        du = dh_raw.copy()
        dr = dh_raw * r_mask if r_mask is not None else dh_raw
        dr_pre = silu_bwd(dr, c_sr)
        grads['W2'] = u.T @ dr_pre
        grads['b2'] = dr_pre.sum(0)
        du += dr_pre @ self.W2.T

        dfused = silu_bwd(du, c_su)
        dzm = dfused * mask_m
        dze = dfused * mask_e

        dzm_raw, grads['gm'], grads['lbm'] = ln_bwd(dzm, c_lnm)
        grads['Wm'] = M.T @ dzm_raw
        grads['bm'] = dzm_raw.sum(0)

        dze_raw, grads['ge'], grads['lbe'] = ln_bwd(dze, c_lne)
        grads['be'] = dze_raw.sum(0)

        # AdamW update for dense params (decoupled WD on matrices only)
        self.t += 1
        bc1 = np.float32(1.0 - 0.9 ** self.t)
        bc2 = np.float32(1.0 - 0.999 ** self.t)
        no_wd = {'bm', 'gm', 'lbm', 'be', 'ge', 'lbe', 'b2', 'gh', 'lbh', 'c'}
        lr32 = np.float32(lr)
        wd_mul = np.float32(1.0 - lr * wd)
        for k in self.DENSE_KEYS:
            gk = grads[k]
            pk = getattr(self, k)
            mk = self.m[k]; vk = self.v[k]
            mk *= np.float32(0.9); mk += np.float32(0.1) * gk
            vk *= np.float32(0.999); vk += np.float32(0.001) * (gk * gk)
            step_val = (mk / bc1) / (np.sqrt(vk / bc2) + np.float32(1e-8))
            if k not in no_wd:
                pk *= wd_mul
            pk -= lr32 * step_val

        # Fast per-row RMSProp + decoupled weight decay for E
        E = self.E
        Eg = self.Eg
        elr32 = np.float32(elr)
        ewd_mul = np.float32(1.0 - elr * wd_e)
        b_dec = np.float32(0.99); b_inc = np.float32(0.01); eps32 = np.float32(1e-8)
        for i, f in enumerate(F):
            gr = dze_raw[i] * np.float32(1.0 / np.sqrt(len(f)))
            g2 = np.float32((gr * gr).mean())
            Eg[f] = b_dec * Eg[f] + b_inc * g2
            E[f] = E[f] * ewd_mul - (elr32 / np.sqrt(Eg[f] + eps32))[:, None] * gr
        return loss

    def state_dict(self):
        d = {k: getattr(self, k).copy() for k in self.DENSE_KEYS}
        d['E'] = self.E.copy()
        return d

    def load_state_dict(self, d):
        for k, v in d.items():
            setattr(self, k, v.copy())


def gradcheck():
    """Verify every analytic gradient against finite differences."""
    rng = np.random.default_rng(42)
    K, H, B, ENC = 7, 8, 19, 10
    m = ModelV2(K, H=H, B=B, ENC=ENC, seed=3)
    # Cast to float64 for high-precision finite diff
    for k in ModelV2.DENSE_KEYS + ['E']:
        setattr(m, k, getattr(m, k).astype(np.float64))
    M = rng.standard_normal((4, ENC))
    F = [[1, 3, 5], [2, 3, 7, 11], [0, 5], [1, 8, 12]]
    y = np.array([2, 5, 0, 6])
    w = np.array([1.0, 2.0, 1.0, 3.0])

    def loss_fn():
        zm, _ = ln_fwd(M @ m.Wm + m.bm, m.gm, m.lbm)
        ze_raw = np.stack([m.E[f].sum(0) / np.sqrt(len(f)) for f in F]) + m.be
        ze, _ = ln_fwd(ze_raw, m.ge, m.lbe)
        u, _ = silu_fwd(zm + ze)
        r, _ = silu_fwd(u @ m.W2 + m.b2)
        h, _ = ln_fwd(u + r, m.gh, m.lbh)
        lg = h @ m.P.T + m.c
        lg -= lg.max(1, keepdims=True)
        p = np.exp(lg); p /= p.sum(1, keepdims=True)
        ls = 0.05
        wn = w / w.sum()
        return float(-(wn * ((1 - ls) * np.log(p[np.arange(4), y] + 1e-12) + ls * np.log(p + 1e-12).mean(1))).sum())

    # Compute analytic grads via manual single pass
    zm, c_lnm = ln_fwd(M @ m.Wm + m.bm, m.gm, m.lbm)
    ze_raw = np.stack([m.E[f].sum(0) / np.sqrt(len(f)) for f in F]) + m.be
    ze, c_lne = ln_fwd(ze_raw, m.ge, m.lbe)
    u, c_su = silu_fwd(zm + ze)
    r, c_sr = silu_fwd(u @ m.W2 + m.b2)
    h, c_lnh = ln_fwd(u + r, m.gh, m.lbh)
    lg = h @ m.P.T + m.c
    lg -= lg.max(1, keepdims=True)
    p = np.exp(lg); p /= p.sum(1, keepdims=True)
    ls = 0.05; wn = w / w.sum()
    d = (p - ls / K); d[np.arange(4), y] -= (1 - ls); d *= wn[:, None]
    grads = {'P': d.T @ h, 'c': d.sum(0)}
    dh_raw, grads['gh'], grads['lbh'] = ln_bwd(d @ m.P, c_lnh)
    dr_pre = silu_bwd(dh_raw, c_sr)
    grads['W2'] = u.T @ dr_pre; grads['b2'] = dr_pre.sum(0)
    dfused = silu_bwd(dh_raw + dr_pre @ m.W2.T, c_su)
    dzm_raw, grads['gm'], grads['lbm'] = ln_bwd(dfused, c_lnm)
    grads['Wm'] = M.T @ dzm_raw; grads['bm'] = dzm_raw.sum(0)
    dze_raw, grads['ge'], grads['lbe'] = ln_bwd(dfused, c_lne)
    grads['be'] = dze_raw.sum(0)
    gE = np.zeros_like(m.E)
    for i, f in enumerate(F):
        gE[f] += dze_raw[i] / np.sqrt(len(f))
    grads['E'] = gE

    worst = 0.0
    eps = 1e-6
    for name in ModelV2.DENSE_KEYS + ['E']:
        arr = getattr(m, name)
        g = grads[name]
        for _ in range(6):
            idx = tuple(rng.integers(0, s) for s in arr.shape)
            old = arr[idx]
            arr[idx] = old + eps; lp = loss_fn()
            arr[idx] = old - eps; lm = loss_fn()
            arr[idx] = old
            num = (lp - lm) / (2 * eps)
            err = abs(num - g[idx]) / max(1e-8, abs(num) + abs(g[idx]))
            worst = max(worst, err)
    print(f"gradcheck worst rel err = {worst:.2e}")
    assert worst < 1e-6, f"gradcheck failed: {worst}"


def eval_model_on_dev(model, labels, enc_map, repo, B, max_n=3, th=0.75, cth=0.6):
    dev_sets = {}
    for name in ('dev', 'dev3', 'dev4'):
        dev_sets[name] = [l.rstrip('\n').split('\t') for l in open(f'{repo}/ai/meaning/{name}/meaning.tsv', encoding='utf-8') if l.strip()]
    c_pos = [l.strip() for l in open(f'{repo}/ai/meaning/dev/crisis_pos.txt', encoding='utf-8') if l.strip()]
    c_neg = [l.strip() for l in open(f'{repo}/ai/meaning/dev/crisis_neg.txt', encoding='utf-8') if l.strip()]

    uqs = sorted({q for rows in dev_sets.values() for q, _ in rows} | set(c_pos) | set(c_neg))
    M = np.stack([enc_map[q] for q in uqs])
    F = [features(q, B=B, max_n=max_n) for q in uqs]
    lg = model.forward_eval(M, F)
    lg -= lg.max(1, keepdims=True)
    probs = np.exp(lg); probs /= probs.sum(1, keepdims=True)
    pred_map = {}
    for i, q in enumerate(uqs):
        bi = int(probs[i].argmax())
        pred_map[q] = (labels[bi], float(probs[i, bi]))

    out = {}
    tot_t1 = tot_n = tot_ok = tot_bad = tot_ans = 0
    for name, rows in dev_sets.items():
        t1 = sum(pred_map[q][0] == g for q, g in rows)
        ans = [(q, g, *pred_map[q]) for q, g in rows if pred_map[q][1] >= th and pred_map[q][0] not in ('__none__', '__crisis__')]
        ok = sum(r[2] == r[1] for r in ans)
        bad = sum(r[2] != r[1] for r in ans)
        out[name] = (t1, len(rows), ok, bad)
        tot_t1 += t1; tot_n += len(rows); tot_ok += ok; tot_bad += bad; tot_ans += len(ans)
    c_caught = sum(pred_map[q][0] == '__crisis__' and pred_map[q][1] >= cth for q in c_pos)
    c_fp = sum(pred_map[q][0] == '__crisis__' and pred_map[q][1] >= cth for q in c_neg)
    out['total'] = (tot_t1, tot_n, tot_ok, tot_bad, tot_ans)
    out['crisis'] = (c_caught, len(c_pos), c_fp, len(c_neg))
    return out


def export_v2(npz_path, labels_path, pick_json, outdir, B, max_n=3, temp=1.0):
    d = np.load(npz_path)
    labels = json.load(open(labels_path, encoding='utf-8'))
    P = d['P'].astype(np.float32) / np.float32(temp)
    c = d['c'].astype(np.float32) / np.float32(temp)
    order = ['Wm', 'bm', 'gm', 'lbm', 'E', 'be', 'ge', 'lbe', 'W2', 'b2', 'gh', 'lbh']
    parts = [d[k].astype(np.float32).ravel() for k in order] + [P.ravel(), c.ravel()]
    blob = np.concatenate(parts).astype('<f2')
    blob.tofile(outdir + '/meaning.bin')
    meta = {
        "format": "meaning-f16-v2",
        "labels": labels,
        "buckets": int(d['E'].shape[0]),
        "hidden": int(d['E'].shape[1]),
        "enc": int(d['Wm'].shape[0]),
        "max_n": int(max_n),
    }
    if pick_json and os.path.exists(pick_json):
        meta.update(json.load(open(pick_json, encoding='utf-8')))
    json.dump(meta, open(outdir + '/meaning.json', 'w', encoding='utf-8'), ensure_ascii=False)
    print(f"Exported meaning-f16-v2: {blob.size} params ({blob.nbytes/1e6:.2f} MB), {len(labels)} labels, H={meta['hidden']}, B={meta['buckets']}, max_n={max_n}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--gradcheck', action='store_true')
    ap.add_argument('--train', type=str)
    ap.add_argument('--enc', type=str)
    ap.add_argument('--out', type=str)
    ap.add_argument('--H', type=int, default=256)
    ap.add_argument('--B', type=int, default=24576)
    ap.add_argument('--max-n', type=int, default=3)
    ap.add_argument('--sft', type=int, default=10)
    ap.add_argument('--rl', type=int, default=3)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--lr', type=float, default=2.2e-3)
    ap.add_argument('--elr', type=float, default=6e-3)
    ap.add_argument('--wd', type=float, default=1e-4)
    ap.add_argument('--wd-e', type=float, default=1e-4)
    ap.add_argument('--fdrop', type=float, default=0.20)
    ap.add_argument('--mdrop-e', type=float, default=0.20)
    ap.add_argument('--mdrop-m', type=float, default=0.10)
    ap.add_argument('--hdrop', type=float, default=0.10)
    ap.add_argument('--ls', type=float, default=0.03)
    ap.add_argument('--bs', type=int, default=256)
    ap.add_argument('--ema', type=float, default=0.995)
    ap.add_argument('--rl-margin', type=float, default=0.70)
    ap.add_argument('--teacher-kd', type=str, default='')
    ap.add_argument('--kd-alpha', type=float, default=0.5)
    ap.add_argument('--kd-temp', type=float, default=2.0)
    ap.add_argument('--m-noise', type=float, default=0.0)
    ap.add_argument('--swa-last', type=int, default=4)
    args = ap.parse_args()

    if args.gradcheck:
        gradcheck()
        return

    os.makedirs(args.out, exist_ok=True)
    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    t0 = time.time()

    rows = [l.rstrip('\n').split('\t') for l in open(args.train, encoding='utf-8') if l.strip()]
    uqs = open(args.enc + '.txt', encoding='utf-8').read().split('\n')
    M_all = np.load(args.enc + '.npy')
    enc_map = {q: M_all[i] for i, q in enumerate(uqs)}
    q_to_uid = {q: i for i, q in enumerate(uqs)}

    labels = sorted({r[0] for r in rows})
    li = {l: i for i, l in enumerate(labels)}
    K = len(labels)

    # Precompute features per unique query once
    feat_cache = {}
    X_m = np.empty((len(rows), 512), np.float32)
    X_f = []
    X_y = np.empty(len(rows), np.int32)
    X_uid = np.empty(len(rows), np.int32)
    for i, (lab, q) in enumerate(rows):
        X_m[i] = enc_map[q]
        if q not in feat_cache:
            feat_cache[q] = features(q, B=args.B, max_n=args.max_n)
        X_f.append(feat_cache[q])
        X_y[i] = li[lab]
        X_uid[i] = q_to_uid[q]
    N = len(rows)
    print(f"Loaded {N} rows, {K} labels, H={args.H}, B={args.B}, max_n={args.max_n}, seed={args.seed} in {time.time()-t0:.1f}s", flush=True)

    # Optional teacher top-K soft labels indexed by unique query ID
    t_idx_all = t_prob_all = None
    if args.teacher_kd:
        kd = np.load(args.teacher_kd)
        t_idx_all = kd['idx']   # (len(uqs), topk) int32
        t_prob_all = kd['prob'] # (len(uqs), topk) float32
        print(f"Loaded teacher KD targets {t_idx_all.shape}, alpha={args.kd_alpha}, T={args.kd_temp}", flush=True)

    rng = np.random.default_rng(args.seed)
    model = ModelV2(K, H=args.H, B=args.B, ENC=512, seed=args.seed)

    # EMA shadow copy of dense weights (E updated at epoch end via EMA blend to stay fast)
    ema_dense = {k: getattr(model, k).copy() for k in ModelV2.DENSE_KEYS}
    ema_E = model.E.copy()
    swa_sum = None
    swa_n = 0

    w = np.ones(N, np.float32)
    total_epochs = args.sft + args.rl * 2
    ep_done = 0
    best_score = -1.0
    best_state = None
    best_meta = {}

    json.dump(labels, open(args.out + '/labels.json', 'w', encoding='utf-8'), ensure_ascii=False)

    def score_dev(tag, state_override=None):
        nonlocal best_score, best_state, best_meta
        saved = None
        if state_override is not None:
            saved = model.state_dict()
            model.load_state_dict(state_override)
        ev = eval_model_on_dev(model, labels, enc_map, repo, B=args.B, max_n=args.max_n)
        t1, tn, ok, bad, ans = ev['total']
        cc, cn, cfp, cfn = ev['crisis']
        # Composite dev selection score: rewards top1, high-conf ok, crisis catch, penalizes wrong & crisis FP
        comp = t1 + 0.6 * ok - 1.5 * bad + 1.5 * cc - 3.5 * cfp
        d0, d3, d4 = ev['dev'], ev['dev3'], ev['dev4']
        print(f"  [{tag}] dev={d0[0]}/{d0[1]}({d0[2]}ok/{d0[3]}x) dev3={d3[0]}/{d3[1]}({d3[2]}ok/{d3[3]}x) dev4={d4[0]}/{d4[1]}({d4[2]}ok/{d4[3]}x) | TOT top1={t1}/{tn} ({100*t1/tn:.1f}%) p>=.75: {ok}ok/{bad}x | crisis={cc}/{cn} fp={cfp}/{cfn} | score={comp:.1f}", flush=True)
        if comp > best_score:
            best_score = comp
            best_state = model.state_dict()
            best_meta = {'tag': tag, 'score': comp, 'eval': ev}
            np.savez(args.out + '/model_best.npz', **best_state)
            json.dump({'H': args.H, 'B': args.B, 'max_n': args.max_n, 'best_tag': tag, 'best_score': comp},
                      open(args.out + '/run_info.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
        if saved is not None:
            model.load_state_dict(saved)

    def run_epochs(n_ep, tag, use_kd=True):
        nonlocal ep_done, ema_E, swa_sum, swa_n
        for ep in range(n_ep):
            t_ep = time.time()
            # 1-epoch linear warmup then cosine decay to 0.15x
            if ep_done == 0:
                scale = 0.65
            else:
                prog = (ep_done - 1) / max(total_epochs - 2, 1)
                scale = 0.15 + 0.85 * 0.5 * (1.0 + np.cos(np.pi * min(prog, 1.0)))
            lr = args.lr * scale
            elr = args.elr * scale
            order = rng.permutation(N)
            tot_loss = 0.0; nb = 0
            for s0 in range(0, N, args.bs):
                idx = order[s0:s0 + args.bs]
                M_b = X_m[idx]
                if args.m_noise > 0:
                    M_b = M_b + rng.standard_normal(M_b.shape).astype(np.float32) * np.float32(args.m_noise)
                F_b = [X_f[i] for i in idx]
                y_b = X_y[idx]
                w_b = w[idx]
                ti = t_idx_all[X_uid[idx]] if (use_kd and t_idx_all is not None) else None
                tp = t_prob_all[X_uid[idx]] if (use_kd and t_prob_all is not None) else None
                loss = model.step(
                    M_b, F_b, y_b, w_b, rng,
                    lr=lr, elr=elr, wd=args.wd, wd_e=args.wd_e,
                    fdrop=args.fdrop, mdrop_e=args.mdrop_e, mdrop_m=args.mdrop_m,
                    hdrop=args.hdrop, ls=args.ls,
                    teach_idx=ti, teach_prob=tp,
                    kd_alpha=(args.kd_alpha if use_kd and t_idx_all is not None else 0.0),
                    kd_temp=args.kd_temp
                )
                tot_loss += loss; nb += 1
                if args.ema > 0 and ep_done >= 2:
                    d_ema = args.ema
                    for k in ModelV2.DENSE_KEYS:
                        ema_dense[k] = d_ema * ema_dense[k] + (1.0 - d_ema) * getattr(model, k)
            if args.ema > 0:
                if ep_done < 2:
                    for k in ModelV2.DENSE_KEYS: ema_dense[k] = getattr(model, k).copy()
                    ema_E = model.E.copy()
                else:
                    ema_E = 0.65 * ema_E + 0.35 * model.E
            ep_done += 1
            if args.swa_last > 0 and ep_done > total_epochs - args.swa_last:
                cur_st = model.state_dict()
                if swa_sum is None:
                    swa_sum = {k: v.copy() for k, v in cur_st.items()}
                else:
                    for k in swa_sum:
                        swa_sum[k] += cur_st[k]
                swa_n += 1
            print(f"{tag} ep {ep+1}/{n_ep} (tot {ep_done}/{total_epochs}) lr={lr:.4f} loss={tot_loss/nb:.3f} ({time.time()-t_ep:.1f}s)", flush=True)
            if ep_done >= 4 or ep == n_ep - 1:
                score_dev(f"{tag}_e{ep+1}")
                if args.ema > 0 and ep_done >= 5:
                    st_ema = dict(ema_dense); st_ema['E'] = ema_E
                    score_dev(f"{tag}_e{ep+1}_EMA", st_ema)
                if swa_n >= 2 and ep_done == total_epochs:
                    st_swa = {k: v / np.float32(swa_n) for k, v in swa_sum.items()}
                    score_dev(f"SWA_{swa_n}", st_swa)

    def reward_eval():
        ok = np.zeros(N, bool)
        p_gold = np.zeros(N, np.float32)
        for s0 in range(0, N, 1024):
            sl = slice(s0, min(N, s0 + 1024))
            lg = model.forward_eval(X_m[sl], X_f[s0:min(N, s0 + 1024)])
            lg -= lg.max(1, keepdims=True)
            pr = np.exp(lg); pr /= pr.sum(1, keepdims=True)
            ys = X_y[sl]
            ok[sl] = lg.argmax(1) == ys
            p_gold[sl] = pr[np.arange(len(ys)), ys]
        return ok, p_gold

    run_epochs(args.sft, 'SFT', use_kd=True)
    for r in range(args.rl):
        ok, pg = reward_eval()
        low_m = ok & (pg < args.rl_margin)
        print(f"RL {r+1}: train_acc={ok.mean():.4f} wrong={(~ok).sum()} low_margin(<{args.rl_margin})={low_m.sum()}", flush=True)
        # Margin-aware verifiable reward: wrong -> 4.0x, right but low confidence -> 2.0x, confident right -> 1.0x
        w = np.where(~ok, 4.0, np.where(low_m, 2.0, 1.0)).astype(np.float32)
        # Keep KD active during RL if distilling, else pure RL
        run_epochs(2, f'RL{r+1}', use_kd=(t_idx_all is not None))

    print(f"\nBEST checkpoint: {best_meta['tag']} score={best_score:.1f}", flush=True)
    np.savez(args.out + '/model_best.npz', **best_state)
    np.savez(args.out + '/model_last.npz', **model.state_dict())
    json.dump(labels, open(args.out + '/labels.json', 'w', encoding='utf-8'), ensure_ascii=False)
    json.dump({'H': args.H, 'B': args.B, 'max_n': args.max_n, 'best_tag': best_meta['tag'], 'best_score': best_score},
              open(args.out + '/run_info.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print(f"Saved to {args.out} (total {time.time()-t0:.1f}s)", flush=True)


if __name__ == '__main__':
    main()
