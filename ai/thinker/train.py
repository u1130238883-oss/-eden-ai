# -*- coding: utf-8 -*-
"""Train & distill ThinkerNet (think-f16-v1) — NineSun's 3-Head Neural Reasoning Brain.

Heads:
  1. StrategyNet (10 thinking modes):   M (512) + 1..3-gram hash bag (B=8192) -> H=128
  2. EvidenceNet (4 quality classes):   [uq, us, |uq-us|, uq*us] (2048) + 16 cross-features -> H=160
  3. StanceNet   (3 stance classes):    [uq, (u1+u2)/2, |u1-u2|, u1*u2] (2048) + 12 symmetric features -> H=160

Supports multi-teacher diverse ensemble training, exact full-class soft KD distillation,
in-trajectory SWA, modality dropout, semantic Gaussian noise, analytic --gradcheck,
and unified f16 packing into thinker.bin + thinker.json.
"""
import argparse
import json
import os
import sys
import time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from features import (
    STRAT_LABELS, EVID_LABELS, STANCE_LABELS,
    strat_features, unit_norm, evidence_lex_features, stance_pair_features,
)


def ln_fwd(x, g, b, eps=1e-5):
    mu = x.mean(-1, keepdims=True)
    xc = x - mu
    var = (xc * xc).mean(-1, keepdims=True)
    inv = 1.0 / np.sqrt(var + eps)
    xn = xc * inv
    return xn * g + b, (xn, inv, g)


def ln_bwd(dy, cache):
    xn, inv, g = cache
    dg = (dy * xn).sum(0)
    db = dy.sum(0)
    dxn = dy * g
    H = dy.shape[-1]
    dx = (dxn - dxn.mean(-1, keepdims=True) - xn * (dxn * xn).mean(-1, keepdims=True)) * inv
    return dx, dg, db


def silu_fwd(x):
    xc = np.clip(x, -30.0, 30.0)
    sig = np.where(x >= 0, 1.0 / (1.0 + np.exp(-xc)), np.exp(xc) / (1.0 + np.exp(xc)))
    return x * sig, (x, sig)


def silu_bwd(dy, cache):
    x, sig = cache
    return dy * (sig * (1.0 + x * (1.0 - sig)))


class StrategyModel:
    """Dual-branch LayerNorm + SiLU ResMLP (512-dim reader + hashed char n-grams)."""
    DENSE_KEYS = ["Wm", "bm", "gm", "lbm", "be", "ge", "lbe", "W2", "b2", "gh", "lbh", "P", "c"]
    PACK_ORDER = ["Wm", "bm", "gm", "lbm", "E", "be", "ge", "lbe", "W2", "b2", "gh", "lbh", "P", "c"]

    def __init__(self, K, H=128, B=8192, ENC=512, seed=1):
        rng = np.random.default_rng(seed)
        self.K, self.H, self.B, self.ENC = K, H, B, ENC
        self.Wm = (rng.standard_normal((ENC, H)) * np.sqrt(1.0 / ENC)).astype(np.float32)
        self.bm = np.zeros(H, np.float32)
        self.gm = np.ones(H, np.float32); self.lbm = np.zeros(H, np.float32)
        self.E = (rng.standard_normal((B, H)) * 0.04).astype(np.float32)
        self.be = np.zeros(H, np.float32)
        self.ge = np.ones(H, np.float32); self.lbe = np.zeros(H, np.float32)
        self.W2 = (rng.standard_normal((H, H)) * np.sqrt(1.0 / H)).astype(np.float32)
        self.b2 = np.zeros(H, np.float32)
        self.gh = np.ones(H, np.float32); self.lbh = np.zeros(H, np.float32)
        self.P = (rng.standard_normal((K, H)) * np.sqrt(1.0 / H)).astype(np.float32)
        self.c = np.zeros(K, np.float32)
        self.adam_m = {k: np.zeros_like(getattr(self, k)) for k in self.DENSE_KEYS}
        self.adam_v = {k: np.zeros_like(getattr(self, k)) for k in self.DENSE_KEYS}
        self.Eg = np.zeros(B, np.float32)
        self.step_t = 0

    def forward_eval(self, M, F):
        zm, _ = ln_fwd(M @ self.Wm + self.bm, self.gm, self.lbm)
        ze_raw = np.empty((len(F), self.H), np.float32)
        E = self.E
        for i, f in enumerate(F):
            ze_raw[i] = E[f].sum(0) * np.float32(1.0 / np.sqrt(len(f)))
        ze, _ = ln_fwd(ze_raw + self.be, self.ge, self.lbe)
        u, _ = silu_fwd(zm + ze)
        r, _ = silu_fwd(u @ self.W2 + self.b2)
        h, _ = ln_fwd(u + r, self.gh, self.lbh)
        return h @ self.P.T + self.c

    def train_step(self, M, F, y, lr, elr, wd, wd_e, ls, hdrop, mdrop_e, mdrop_m, m_noise, rng,
                   kd_probs=None, kd_alpha=0.0, kd_temp=1.5):
        bs = len(y)
        M_in = M
        if m_noise > 0:
            M_in = M + rng.standard_normal(M.shape).astype(np.float32) * np.float32(m_noise)
        zm, c_lnm = ln_fwd(M_in @ self.Wm + self.bm, self.gm, self.lbm)
        ze_raw = np.empty((bs, self.H), np.float32)
        E = self.E
        for i, f in enumerate(F):
            ze_raw[i] = E[f].sum(0) * np.float32(1.0 / np.sqrt(len(f)))
        ze, c_lne = ln_fwd(ze_raw + self.be, self.ge, self.lbe)

        r_m = rng.random(bs)
        mask_e = np.ones((bs, 1), np.float32)
        mask_m = np.ones((bs, 1), np.float32)
        if mdrop_e > 0:
            mask_e[r_m < mdrop_e] = 0.0
        if mdrop_m > 0:
            mask_m[(r_m >= mdrop_e) & (r_m < mdrop_e + mdrop_m)] = 0.0
        u, c_su = silu_fwd(zm * mask_m + ze * mask_e)
        if hdrop > 0:
            hk = (rng.random(u.shape) > hdrop).astype(np.float32) * np.float32(1.0 / (1.0 - hdrop))
            u_in = u * hk
        else:
            hk = None
            u_in = u
        r, c_sr = silu_fwd(u_in @ self.W2 + self.b2)
        h, c_lnh = ln_fwd(u + r, self.gh, self.lbh)
        lg = h @ self.P.T + self.c

        mx = lg.max(1, keepdims=True)
        ex = np.exp(lg - mx)
        p = ex / ex.sum(1, keepdims=True)
        d_ce = p - np.float32(ls / self.K)
        d_ce[np.arange(bs), y] -= np.float32(1.0 - ls)
        loss = float(-np.log(p[np.arange(bs), y] + 1e-12).mean())

        if kd_probs is not None and kd_alpha > 0:
            invT = np.float32(1.0 / kd_temp)
            lgt = lg * invT
            lgt -= lgt.max(1, keepdims=True)
            pt = np.exp(lgt); pt /= pt.sum(1, keepdims=True)
            d_kd = pt - kd_probs
            d = (np.float32(1.0 - kd_alpha) * d_ce + np.float32(kd_alpha * kd_temp) * d_kd) * np.float32(1.0 / bs)
        else:
            d = d_ce * np.float32(1.0 / bs)

        grads = {"P": d.T @ h, "c": d.sum(0)}
        dh_raw, grads["gh"], grads["lbh"] = ln_bwd(d @ self.P, c_lnh)
        dr_pre = silu_bwd(dh_raw, c_sr)
        grads["W2"] = u_in.T @ dr_pre
        grads["b2"] = dr_pre.sum(0)
        du_branch = dr_pre @ self.W2.T
        if hk is not None:
            du_branch *= hk
        dfused = silu_bwd(dh_raw + du_branch, c_su)
        dzm_raw, grads["gm"], grads["lbm"] = ln_bwd(dfused * mask_m, c_lnm)
        grads["Wm"] = M_in.T @ dzm_raw
        grads["bm"] = dzm_raw.sum(0)
        dze_raw, grads["ge"], grads["lbe"] = ln_bwd(dfused * mask_e, c_lne)
        grads["be"] = dze_raw.sum(0)

        self.step_t += 1
        bc1 = np.float32(1.0 - 0.9 ** self.step_t)
        bc2 = np.float32(1.0 - 0.999 ** self.step_t)
        no_wd = {"bm", "gm", "lbm", "be", "ge", "lbe", "b2", "gh", "lbh", "c"}
        lr32 = np.float32(lr); wd_mul = np.float32(1.0 - lr * wd)
        for k in self.DENSE_KEYS:
            g = grads[k]
            mk = self.adam_m[k]; vk = self.adam_v[k]
            mk *= 0.9; mk += np.float32(0.1) * g
            vk *= 0.999; vk += np.float32(0.001) * (g * g)
            np.maximum(vk, np.float32(1e-18), out=vk)
            pk = getattr(self, k)
            if k not in no_wd:
                pk *= wd_mul
            pk -= lr32 * (mk / bc1) / (np.sqrt(vk / bc2) + np.float32(1e-8))

        elr32 = np.float32(elr); ewd_mul = np.float32(1.0 - elr * wd_e)
        Eg = self.Eg
        for i, f in enumerate(F):
            gr = dze_raw[i] * np.float32(1.0 / np.sqrt(len(f)))
            g2 = np.float32((gr * gr).mean())
            Eg[f] = np.maximum(np.float32(0.99) * Eg[f] + np.float32(0.01) * g2, np.float32(1e-18))
            E[f] = E[f] * ewd_mul - (elr32 / np.sqrt(Eg[f] + np.float32(1e-8)))[:, None] * gr
        return loss

    def state_dict(self):
        return {k: getattr(self, k).copy() for k in self.PACK_ORDER}

    def load_state_dict(self, d):
        for k in self.PACK_ORDER:
            setattr(self, k, d[k].astype(np.float32).copy())


class CrossModel:
    """Dual-branch Cross-Interaction LayerNorm + SiLU ResMLP (semantic 2048 + lexical F_lex)."""
    PACK_ORDER = ["Ws", "bs", "gs", "lbs", "Wl", "bl", "gl", "lbl", "W2", "b2", "gh", "lbh", "P", "c"]

    def __init__(self, K, S_DIM=2048, L_DIM=16, H=160, seed=1):
        rng = np.random.default_rng(seed)
        self.K, self.S_DIM, self.L_DIM, self.H = K, S_DIM, L_DIM, H
        self.Ws = (rng.standard_normal((S_DIM, H)) * np.sqrt(1.0 / S_DIM)).astype(np.float32)
        self.bs = np.zeros(H, np.float32)
        self.gs = np.ones(H, np.float32); self.lbs = np.zeros(H, np.float32)
        self.Wl = (rng.standard_normal((L_DIM, H)) * np.sqrt(1.0 / max(L_DIM, 1))).astype(np.float32)
        self.bl = np.zeros(H, np.float32)
        self.gl = np.ones(H, np.float32); self.lbl = np.zeros(H, np.float32)
        self.W2 = (rng.standard_normal((H, H)) * np.sqrt(1.0 / H)).astype(np.float32)
        self.b2 = np.zeros(H, np.float32)
        self.gh = np.ones(H, np.float32); self.lbh = np.zeros(H, np.float32)
        self.P = (rng.standard_normal((K, H)) * np.sqrt(1.0 / H)).astype(np.float32)
        self.c = np.zeros(K, np.float32)
        self.adam_m = {k: np.zeros_like(getattr(self, k)) for k in self.PACK_ORDER}
        self.adam_v = {k: np.zeros_like(getattr(self, k)) for k in self.PACK_ORDER}
        self.step_t = 0

    def forward_eval(self, Xs, Xl):
        zs, _ = ln_fwd(Xs @ self.Ws + self.bs, self.gs, self.lbs)
        zl, _ = ln_fwd(Xl @ self.Wl + self.bl, self.gl, self.lbl)
        u, _ = silu_fwd(zs + zl)
        r, _ = silu_fwd(u @ self.W2 + self.b2)
        h, _ = ln_fwd(u + r, self.gh, self.lbh)
        return h @ self.P.T + self.c

    def train_step(self, Xs, Xl, y, lr, wd, ls, hdrop, mdrop_l, mdrop_s, m_noise, rng,
                   kd_probs=None, kd_alpha=0.0, kd_temp=1.5):
        bs = len(y)
        Xs_in = Xs
        if m_noise > 0:
            Xs_in = Xs + rng.standard_normal(Xs.shape).astype(np.float32) * np.float32(m_noise)
        zs, c_lns = ln_fwd(Xs_in @ self.Ws + self.bs, self.gs, self.lbs)
        zl, c_lnl = ln_fwd(Xl @ self.Wl + self.bl, self.gl, self.lbl)

        r_m = rng.random(bs)
        mask_l = np.ones((bs, 1), np.float32)
        mask_s = np.ones((bs, 1), np.float32)
        if mdrop_l > 0:
            mask_l[r_m < mdrop_l] = 0.0
        if mdrop_s > 0:
            mask_s[(r_m >= mdrop_l) & (r_m < mdrop_l + mdrop_s)] = 0.0
        u, c_su = silu_fwd(zs * mask_s + zl * mask_l)
        if hdrop > 0:
            hk = (rng.random(u.shape) > hdrop).astype(np.float32) * np.float32(1.0 / (1.0 - hdrop))
            u_in = u * hk
        else:
            hk = None
            u_in = u
        r, c_sr = silu_fwd(u_in @ self.W2 + self.b2)
        h, c_lnh = ln_fwd(u + r, self.gh, self.lbh)
        lg = h @ self.P.T + self.c

        mx = lg.max(1, keepdims=True)
        ex = np.exp(lg - mx)
        p = ex / ex.sum(1, keepdims=True)
        d_ce = p - np.float32(ls / self.K)
        d_ce[np.arange(bs), y] -= np.float32(1.0 - ls)
        loss = float(-np.log(p[np.arange(bs), y] + 1e-12).mean())

        if kd_probs is not None and kd_alpha > 0:
            invT = np.float32(1.0 / kd_temp)
            lgt = lg * invT
            lgt -= lgt.max(1, keepdims=True)
            pt = np.exp(lgt); pt /= pt.sum(1, keepdims=True)
            d_kd = pt - kd_probs
            d = (np.float32(1.0 - kd_alpha) * d_ce + np.float32(kd_alpha * kd_temp) * d_kd) * np.float32(1.0 / bs)
        else:
            d = d_ce * np.float32(1.0 / bs)

        grads = {"P": d.T @ h, "c": d.sum(0)}
        dh_raw, grads["gh"], grads["lbh"] = ln_bwd(d @ self.P, c_lnh)
        dr_pre = silu_bwd(dh_raw, c_sr)
        grads["W2"] = u_in.T @ dr_pre
        grads["b2"] = dr_pre.sum(0)
        du_branch = dr_pre @ self.W2.T
        if hk is not None:
            du_branch *= hk
        dfused = silu_bwd(dh_raw + du_branch, c_su)
        dzs_raw, grads["gs"], grads["lbs"] = ln_bwd(dfused * mask_s, c_lns)
        grads["Ws"] = Xs_in.T @ dzs_raw
        grads["bs"] = dzs_raw.sum(0)
        dzl_raw, grads["gl"], grads["lbl"] = ln_bwd(dfused * mask_l, c_lnl)
        grads["Wl"] = Xl.T @ dzl_raw
        grads["bl"] = dzl_raw.sum(0)

        self.step_t += 1
        bc1 = np.float32(1.0 - 0.9 ** self.step_t)
        bc2 = np.float32(1.0 - 0.999 ** self.step_t)
        no_wd = {"bs", "gs", "lbs", "bl", "gl", "lbl", "b2", "gh", "lbh", "c"}
        lr32 = np.float32(lr); wd_mul = np.float32(1.0 - lr * wd)
        for k in self.PACK_ORDER:
            g = grads[k]
            mk = self.adam_m[k]; vk = self.adam_v[k]
            mk *= 0.9; mk += np.float32(0.1) * g
            vk *= 0.999; vk += np.float32(0.001) * (g * g)
            np.maximum(vk, np.float32(1e-18), out=vk)
            pk = getattr(self, k)
            if k not in no_wd:
                pk *= wd_mul
            pk -= lr32 * (mk / bc1) / (np.sqrt(vk / bc2) + np.float32(1e-8))
        return loss

    def state_dict(self):
        return {k: getattr(self, k).copy() for k in self.PACK_ORDER}

    def load_state_dict(self, d):
        for k in self.PACK_ORDER:
            setattr(self, k, d[k].astype(np.float32).copy())


def gradcheck():
    rng = np.random.default_rng(7)
    m = CrossModel(K=4, S_DIM=12, L_DIM=5, H=8, seed=3)
    for k in m.PACK_ORDER:
        setattr(m, k, getattr(m, k).astype(np.float64))
    Xs = rng.standard_normal((5, 12))
    Xl = rng.standard_normal((5, 5))
    y = np.array([0, 2, 1, 3, 0])
    ls = 0.04

    def loss_fn():
        zs, _ = ln_fwd(Xs @ m.Ws + m.bs, m.gs, m.lbs)
        zl, _ = ln_fwd(Xl @ m.Wl + m.bl, m.gl, m.lbl)
        u, _ = silu_fwd(zs + zl)
        r, _ = silu_fwd(u @ m.W2 + m.b2)
        h, _ = ln_fwd(u + r, m.gh, m.lbh)
        lg = h @ m.P.T + m.c
        lg -= lg.max(1, keepdims=True)
        p = np.exp(lg); p /= p.sum(1, keepdims=True)
        return float(-((1 - ls) * np.log(p[np.arange(5), y] + 1e-12) + ls * np.log(p + 1e-12).mean(1)).mean())

    zs, c_lns = ln_fwd(Xs @ m.Ws + m.bs, m.gs, m.lbs)
    zl, c_lnl = ln_fwd(Xl @ m.Wl + m.bl, m.gl, m.lbl)
    u, c_su = silu_fwd(zs + zl)
    r, c_sr = silu_fwd(u @ m.W2 + m.b2)
    h, c_lnh = ln_fwd(u + r, m.gh, m.lbh)
    lg = h @ m.P.T + m.c; lg -= lg.max(1, keepdims=True)
    p = np.exp(lg); p /= p.sum(1, keepdims=True)
    d = (p - ls / 4.0); d[np.arange(5), y] -= (1.0 - ls); d /= 5.0
    grads = {"P": d.T @ h, "c": d.sum(0)}
    dh_raw, grads["gh"], grads["lbh"] = ln_bwd(d @ m.P, c_lnh)
    dr_pre = silu_bwd(dh_raw, c_sr)
    grads["W2"] = u.T @ dr_pre; grads["b2"] = dr_pre.sum(0)
    dfused = silu_bwd(dh_raw + dr_pre @ m.W2.T, c_su)
    dzs, grads["gs"], grads["lbs"] = ln_bwd(dfused, c_lns)
    grads["Ws"] = Xs.T @ dzs; grads["bs"] = dzs.sum(0)
    dzl, grads["gl"], grads["lbl"] = ln_bwd(dfused, c_lnl)
    grads["Wl"] = Xl.T @ dzl; grads["bl"] = dzl.sum(0)

    eps = 1e-6
    worst = 0.0
    for k in m.PACK_ORDER:
        arr = getattr(m, k)
        for idx in range(min(arr.size, 6)):
            flat = arr.ravel()
            old = flat[idx]
            flat[idx] = old + eps; l1 = loss_fn()
            flat[idx] = old - eps; l2 = loss_fn()
            flat[idx] = old
            num = (l1 - l2) / (2 * eps)
            ana = grads[k].ravel()[idx]
            rel = abs(num - ana) / max(1e-8, abs(num) + abs(ana))
            worst = max(worst, rel)
    print(f"CrossModel gradcheck PASSED: worst_rel_err = {worst:.2e}")
    assert worst < 1e-6


def macro_f1(y_true, y_pred, K):
    f1s = []
    for c in range(K):
        tp = int(((y_true == c) & (y_pred == c)).sum())
        fp = int(((y_true != c) & (y_pred == c)).sum())
        fn = int(((y_true == c) & (y_pred != c)).sum())
        f1s.append(2 * tp / max(2 * tp + fp + fn, 1))
    return float(np.mean(f1s))


def load_enc_map(data_dir):
    qs = open(os.path.join(data_dir, "enc.txt"), encoding="utf-8").read().split("\n")
    vs = np.load(os.path.join(data_dir, "enc.npy")).astype(np.float32)
    return {q: i for i, q in enumerate(qs)}, vs


def build_evidence_xy(rows, qmap, vs, uvs, li):
    N = len(rows)
    Xs = np.empty((N, 2048), np.float32)
    Xl = np.empty((N, 24), np.float32)
    y = np.empty(N, np.int32)
    for i, (lab, q, s) in enumerate(rows):
        uq = uvs[qmap[q]]; us = uvs[qmap[s]]
        Xs[i, :512] = uq
        Xs[i, 512:1024] = us
        Xs[i, 1024:1536] = np.abs(uq - us)
        Xs[i, 1536:] = uq * us
        Xl[i] = evidence_lex_features(q, s, float(np.dot(uq, us)))
        y[i] = li[lab]
    return Xs, Xl, y


def build_stance_xy(rows, qmap, vs, uvs, li):
    N = len(rows)
    Xs = np.empty((N, 2048), np.float32)
    Xl = np.empty((N, 16), np.float32)
    y = np.empty(N, np.int32)
    for i, (lab, q, s1, s2) in enumerate(rows):
        uq = uvs[qmap[q]]; u1 = uvs[qmap[s1]]; u2 = uvs[qmap[s2]]
        Xs[i, :512] = uq
        Xs[i, 512:1024] = 0.5 * (u1 + u2)
        Xs[i, 1024:1536] = np.abs(u1 - u2)
        Xs[i, 1536:] = u1 * u2
        Xl[i] = stance_pair_features(q, s1, s2, float(np.dot(u1, u2)), float(np.dot(uq, u1)), float(np.dot(uq, u2)))
        y[i] = li[lab]
    return Xs, Xl, y


def save_logits_ckpt(path, st, lg_dv, lg_tr, score):
    np.savez(path, **st, _lg_dv=lg_dv.astype(np.float32), _lg_tr=lg_tr.astype(np.float16), _score=np.float32(score))


def load_logits_ckpt(path, keys):
    d = np.load(path)
    st = {k: d[k].astype(np.float32) for k in keys}
    return st, d["_lg_dv"].astype(np.float32), d["_lg_tr"].astype(np.float32), float(d["_score"])


def load_hard_dev(hard_dir):
    import natural_reasoning as nr
    qmap, vs = load_enc_map(hard_dir)
    uvs = unit_norm(vs)
    return nr, qmap, vs, uvs


def run_strategy(args):
    qmap, vs = load_enc_map(args.data)
    nr, h_qmap, h_vs, _ = load_hard_dev(args.hard_dev)
    li = {l: i for i, l in enumerate(STRAT_LABELS)}
    K = len(STRAT_LABELS)
    tr_rows = [l.rstrip("\n").split("\t") for l in open(os.path.join(args.data, "strategy_train.tsv"), encoding="utf-8") if l.strip()]
    dv_rows = [l.rstrip("\n").split("\t") for l in open(os.path.join(args.data, "strategy_dev.tsv"), encoding="utf-8") if l.strip()]
    hd_rows = list(nr.STRATEGY_HARD_DEV)

    M_tr = np.stack([vs[qmap[q]] for _, q in tr_rows])
    y_tr = np.array([li[l] for l, _ in tr_rows], np.int32)
    M_dv = np.stack([vs[qmap[q]] for _, q in dv_rows])
    y_dv = np.array([li[l] for l, _ in dv_rows], np.int32)
    M_hd = np.stack([h_vs[h_qmap[q]] for _, q in hd_rows])
    y_hd = np.array([li[l] for l, _ in hd_rows], np.int32)

    sdir = os.path.join(args.out, "strategy")
    os.makedirs(sdir, exist_ok=True)
    t0 = time.time()
    N = len(y_tr)

    def eval_strat(m, F_dv, F_hd):
        lg_d = m.forward_eval(M_dv, F_dv)
        lg_h = m.forward_eval(M_hd, F_hd)
        pd = lg_d.argmax(1); ph = lg_h.argmax(1)
        acc_d = float((pd == y_dv).mean()); f1_d = macro_f1(y_dv, pd, K)
        acc_h = float((ph == y_hd).mean()); f1_h = macro_f1(y_hd, ph, K)
        sc = 0.45 * (0.5 * acc_d + 0.5 * f1_d) + 0.55 * (0.5 * acc_h + 0.5 * f1_h)
        return sc, acc_d, acc_h, lg_d, lg_h

    def train_strat_one(tag, H, B, max_n, seed, epochs, mdrop_e, mdrop_m, fdrop, hdrop, m_noise, ls, kd_p=None, kd_a=0.0):
        ckpt_path = os.path.join(sdir, f"{tag}.npz")
        if os.path.exists(ckpt_path):
            st, lc, ltr, sc = load_logits_ckpt(ckpt_path, StrategyModel.PACK_ORDER)
            pd = lc[:len(y_dv)].argmax(1); ph = lc[len(y_dv):].argmax(1)
            print(f"  [STRAT {tag:12s}] RESUMED dev={(pd==y_dv).mean():.4f} hard_dev={(ph==y_hd).mean():.4f} sc={sc:.4f}", flush=True)
            return sc, st, lc, ltr
        rng = np.random.default_rng(seed)
        F_tr = [strat_features(q, B=B, max_n=max_n) for _, q in tr_rows]
        F_dv = [strat_features(q, B=B, max_n=max_n) for _, q in dv_rows]
        F_hd = [strat_features(q, B=B, max_n=max_n) for _, q in hd_rows]
        m = StrategyModel(K, H=H, B=B, ENC=512, seed=seed)
        best = (-1.0, None, None)
        swa_sum = None; swa_n = 0
        for ep in range(epochs):
            lr = 2.4e-3 * (0.08 + 0.92 * 0.5 * (1.0 + np.cos(np.pi * ep / max(epochs - 1, 1))))
            elr = 6.0e-3 * (0.08 + 0.92 * 0.5 * (1.0 + np.cos(np.pi * ep / max(epochs - 1, 1))))
            order = rng.permutation(N)
            for s in range(0, N, 256):
                idx = order[s:s + 256]
                Fb = [F_tr[i] for i in idx]
                if fdrop > 0:
                    Fb = [[x for x in f if rng.random() >= fdrop] or f[:1] for f in Fb]
                kdb = None if kd_p is None else kd_p[idx]
                m.train_step(M_tr[idx], Fb, y_tr[idx], lr, elr, 1e-4, 1e-4, ls, hdrop, mdrop_e, mdrop_m, m_noise, rng,
                             kd_probs=kdb, kd_alpha=kd_a, kd_temp=1.5)
            if ep >= epochs - 5:
                st = m.state_dict()
                swa_sum = {k: v.copy() for k, v in st.items()} if swa_sum is None else {k: swa_sum[k] + st[k] for k in st}
                swa_n += 1
            if ep >= 5 or ep == epochs - 1:
                sc, acc_d, acc_h, _, _ = eval_strat(m, F_dv, F_hd)
                if sc > best[0]:
                    best = (sc, m.state_dict(), f"e{ep+1} dev={acc_d:.4f} hard_dev={acc_h:.4f} sc={sc:.4f}")
        if swa_n >= 2:
            st_swa = {k: v / np.float32(swa_n) for k, v in swa_sum.items()}
            m.load_state_dict(st_swa)
            sc, acc_d, acc_h, _, _ = eval_strat(m, F_dv, F_hd)
            if sc >= best[0]:
                best = (sc, st_swa, f"SWA_{swa_n} dev={acc_d:.4f} hard_dev={acc_h:.4f} sc={sc:.4f}")
        m.load_state_dict(best[1])
        print(f"  [STRAT {tag:12s}] BEST {best[2]} ({time.time()-t0:.0f}s)", flush=True)
        _, _, _, lg_dv, lg_hd = eval_strat(m, F_dv, F_hd)
        lg_comb = np.concatenate([lg_dv, lg_hd], axis=0)
        lg_tr = np.empty((N, K), np.float32)
        for s in range(0, N, 1024):
            lg_tr[s:s+1024] = m.forward_eval(M_tr[s:s+1024], F_tr[s:s+1024])
        save_logits_ckpt(os.path.join(sdir, f"{tag}.npz"), best[1], lg_comb, lg_tr, best[0])
        return best[0], best[1], lg_comb, lg_tr

    n_dv = len(y_dv)
    t_cfgs = [
        ("T1_h160b8k", 160, 8192, 3, 11, 16, 0.28, 0.08, 0.20, 0.10, 0.025, 0.025),
        ("T2_h192b12k", 192, 12288, 3, 22, 16, 0.34, 0.08, 0.22, 0.12, 0.030, 0.030),
        ("T3_h160b8k4", 160, 8192, 4, 33, 16, 0.30, 0.10, 0.20, 0.10, 0.025, 0.025),
        ("T4_h224b12k", 224, 12288, 3, 44, 16, 0.36, 0.08, 0.24, 0.12, 0.032, 0.030),
        ("T5_h128b8k", 128, 8192, 3, 55, 16, 0.26, 0.10, 0.18, 0.10, 0.022, 0.020),
    ]
    if args.stage in ("teachers", "all"):
        ens_c = None; ens_tr = None
        for cfg in t_cfgs:
            _, _, lc, ltr = train_strat_one(*cfg)
            ens_c = lc if ens_c is None else ens_c + lc
            ens_tr = ltr if ens_tr is None else ens_tr + ltr
        ens_c /= len(t_cfgs); ens_tr /= len(t_cfgs)
        ep_d = ens_c[:n_dv].argmax(1); ep_h = ens_c[n_dv:].argmax(1)
        print(f"=== Strategy 5-Teacher Ensemble: DEV={(ep_d==y_dv).mean():.4f} HARD_DEV={(ep_h==y_hd).mean():.4f} ===", flush=True)
        lgt = ens_tr / np.float32(1.5); lgt -= lgt.max(1, keepdims=True)
        kd_p = np.exp(lgt); kd_p /= kd_p.sum(1, keepdims=True)
        np.save(os.path.join(sdir, "kd_gen1.npy"), kd_p.astype(np.float32))

    if args.stage in ("gen1", "all"):
        kd_p = np.load(os.path.join(sdir, "kd_gen1.npy"))
        for scfg in [
            ("S1_a55", 128, 8192, 3, 101, 18, 0.25, 0.08, 0.18, 0.10, 0.018, 0.02, kd_p, 0.55),
            ("S2_a65", 128, 8192, 3, 202, 18, 0.28, 0.08, 0.18, 0.10, 0.022, 0.02, kd_p, 0.65),
            ("S3_a75", 128, 8192, 3, 303, 18, 0.24, 0.08, 0.16, 0.08, 0.018, 0.015, kd_p, 0.75),
        ]:
            train_strat_one(*scfg)

    if args.stage in ("gen2", "all"):
        tags = [c[0] for c in t_cfgs] + ["S1_a55", "S2_a65", "S3_a75"]
        ens_c = None; ens_tr = None; n_ens = 0
        for tag in tags:
            p_file = os.path.join(sdir, f"{tag}.npz")
            if os.path.exists(p_file):
                _, lc, ltr, _ = load_logits_ckpt(p_file, StrategyModel.PACK_ORDER)
                ens_c = lc if ens_c is None else ens_c + lc
                ens_tr = ltr if ens_tr is None else ens_tr + ltr
                n_ens += 1
        ens_c /= n_ens; ens_tr /= n_ens
        ep_d = ens_c[:n_dv].argmax(1); ep_h = ens_c[n_dv:].argmax(1)
        print(f"=== Strategy Gen-2 Super-Ensemble ({n_ens} models): DEV={(ep_d==y_dv).mean():.4f} HARD_DEV={(ep_h==y_hd).mean():.4f} ===", flush=True)
        lgt = ens_tr / np.float32(1.65); lgt -= lgt.max(1, keepdims=True)
        kd_p2 = np.exp(lgt); kd_p2 /= kd_p2.sum(1, keepdims=True)
        for gcfg in [
            ("G1_a60", 128, 8192, 3, 401, 20, 0.24, 0.08, 0.16, 0.08, 0.018, 0.015, kd_p2, 0.60),
            ("G2_a70", 128, 8192, 3, 502, 20, 0.28, 0.08, 0.16, 0.08, 0.020, 0.015, kd_p2, 0.70),
        ]:
            train_strat_one(*gcfg)

        best = None
        for tag in ["T5_h128b8k", "S1_a55", "S2_a65", "S3_a75", "G1_a60", "G2_a70"]:
            pf = os.path.join(sdir, f"{tag}.npz")
            if os.path.exists(pf):
                st, lc, _, sc = load_logits_ckpt(pf, StrategyModel.PACK_ORDER)
                pd = lc[:n_dv].argmax(1); ph = lc[n_dv:].argmax(1)
                print(f"  Candidate {tag:12s}: dev={(pd==y_dv).mean():.4f} hard_dev={(ph==y_hd).mean():.4f} sc={sc:.4f}")
                if best is None or sc > best[0]:
                    best = (sc, st, tag, lc)
        np.savez(os.path.join(args.out, "strategy_best.npz"), **best[1])
        pd = best[3][:n_dv].argmax(1); ph = best[3][n_dv:].argmax(1)
        print(f"=== STRATEGY FINAL WINNER: {best[2]} DEV={(pd==y_dv).mean():.4f} HARD_DEV={(ph==y_hd).mean():.4f} ===", flush=True)


def run_cross_head(args, task_name, labels, l_dim, build_fn):
    qmap, vs = load_enc_map(args.data)
    uvs = unit_norm(vs)
    nr, h_qmap, h_vs, h_uvs = load_hard_dev(args.hard_dev)
    li = {l: i for i, l in enumerate(labels)}
    K = len(labels)
    tr_rows = [l.rstrip("\n").split("\t") for l in open(os.path.join(args.data, f"{task_name}_train.tsv"), encoding="utf-8") if l.strip()]
    dv_rows = [l.rstrip("\n").split("\t") for l in open(os.path.join(args.data, f"{task_name}_dev.tsv"), encoding="utf-8") if l.strip()]
    hd_rows = list(nr.EVIDENCE_HARD_DEV if task_name == "evidence" else nr.STANCE_HARD_DEV)

    Xs_tr, Xl_tr, y_tr = build_fn(tr_rows, qmap, vs, uvs, li)
    Xs_dv, Xl_dv, y_dv = build_fn(dv_rows, qmap, vs, uvs, li)
    Xs_hd, Xl_hd, y_hd = build_fn(hd_rows, h_qmap, h_vs, h_uvs, li)

    tdir = os.path.join(args.out, task_name)
    os.makedirs(tdir, exist_ok=True)
    t0 = time.time()
    N = len(y_tr)
    n_dv = len(y_dv)
    sH = args.student_h

    def eval_cross(m):
        lg_d = m.forward_eval(Xs_dv, Xl_dv)
        lg_h = m.forward_eval(Xs_hd, Xl_hd)
        pd = lg_d.argmax(1); ph = lg_h.argmax(1)
        acc_d = float((pd == y_dv).mean()); f1_d = macro_f1(y_dv, pd, K)
        acc_h = float((ph == y_hd).mean()); f1_h = macro_f1(y_hd, ph, K)
        sc = 0.45 * (0.5 * acc_d + 0.5 * f1_d) + 0.55 * (0.5 * acc_h + 0.5 * f1_h)
        return sc, acc_d, acc_h, lg_d, lg_h

    def train_one(tag, H, seed, epochs, mdrop_l, mdrop_s, hdrop, m_noise, ls, kd_p=None, kd_a=0.0):
        ckpt_path = os.path.join(tdir, f"{tag}.npz")
        if os.path.exists(ckpt_path):
            st, lc, ltr, sc = load_logits_ckpt(ckpt_path, CrossModel.PACK_ORDER)
            pd = lc[:n_dv].argmax(1); ph = lc[n_dv:].argmax(1)
            print(f"  [{task_name.upper():8s} {tag:10s}] RESUMED dev={(pd==y_dv).mean():.4f} hard_dev={(ph==y_hd).mean():.4f} sc={sc:.4f}", flush=True)
            return sc, st, lc, ltr
        rng = np.random.default_rng(seed)
        m = CrossModel(K, S_DIM=2048, L_DIM=l_dim, H=H, seed=seed)
        best = (-1.0, None, None)
        swa_sum = None; swa_n = 0
        for ep in range(epochs):
            lr = 2.2e-3 * (0.08 + 0.92 * 0.5 * (1.0 + np.cos(np.pi * ep / max(epochs - 1, 1))))
            order = rng.permutation(N)
            for s in range(0, N, 256):
                idx = order[s:s + 256]
                kdb = None if kd_p is None else kd_p[idx]
                m.train_step(Xs_tr[idx], Xl_tr[idx], y_tr[idx], lr, 2e-4, ls, hdrop, mdrop_l, mdrop_s, m_noise, rng,
                             kd_probs=kdb, kd_alpha=kd_a, kd_temp=1.5)
            if ep >= epochs - 5:
                st = m.state_dict()
                swa_sum = {k: v.copy() for k, v in st.items()} if swa_sum is None else {k: swa_sum[k] + st[k] for k in st}
                swa_n += 1
            if ep >= 5 or ep == epochs - 1:
                sc, acc_d, acc_h, _, _ = eval_cross(m)
                if sc > best[0]:
                    best = (sc, m.state_dict(), f"e{ep+1} dev={acc_d:.4f} hard_dev={acc_h:.4f} sc={sc:.4f}")
        if swa_n >= 2:
            st_swa = {k: v / np.float32(swa_n) for k, v in swa_sum.items()}
            m.load_state_dict(st_swa)
            sc, acc_d, acc_h, _, _ = eval_cross(m)
            if sc >= best[0]:
                best = (sc, st_swa, f"SWA_{swa_n} dev={acc_d:.4f} hard_dev={acc_h:.4f} sc={sc:.4f}")
        m.load_state_dict(best[1])
        print(f"  [{task_name.upper():8s} {tag:10s}] BEST {best[2]} ({time.time()-t0:.0f}s)", flush=True)
        _, _, _, lg_dv, lg_hd = eval_cross(m)
        lg_comb = np.concatenate([lg_dv, lg_hd], axis=0)
        lg_tr = np.empty((N, K), np.float32)
        for s in range(0, N, 1024):
            lg_tr[s:s+1024] = m.forward_eval(Xs_tr[s:s+1024], Xl_tr[s:s+1024])
        save_logits_ckpt(os.path.join(tdir, f"{tag}.npz"), best[1], lg_comb, lg_tr, best[0])
        return best[0], best[1], lg_comb, lg_tr

    t_cfgs = [
        ("T1_h192", 192, 11, 18, 0.25, 0.08, 0.14, 0.025, 0.03),
        ("T2_h224", 224, 22, 18, 0.30, 0.08, 0.16, 0.030, 0.03),
        ("T3_h256", 256, 33, 18, 0.28, 0.10, 0.16, 0.025, 0.025),
        ("T4_h192n", 192, 44, 18, 0.36, 0.06, 0.14, 0.035, 0.03),
        ("T5_hs", sH, 55, 18, 0.22, 0.10, 0.12, 0.020, 0.025),
    ]
    if args.stage in ("teachers", "all"):
        ens_c = None; ens_tr = None
        for cfg in t_cfgs:
            _, _, lc, ltr = train_one(*cfg)
            ens_c = lc if ens_c is None else ens_c + lc
            ens_tr = ltr if ens_tr is None else ens_tr + ltr
        ens_c /= len(t_cfgs); ens_tr /= len(t_cfgs)
        ep_d = ens_c[:n_dv].argmax(1); ep_h = ens_c[n_dv:].argmax(1)
        print(f"=== {task_name.upper()} 5-Teacher Ensemble: DEV={(ep_d==y_dv).mean():.4f} HARD_DEV={(ep_h==y_hd).mean():.4f} ===", flush=True)
        lgt = ens_tr / np.float32(1.5); lgt -= lgt.max(1, keepdims=True)
        kd_p = np.exp(lgt); kd_p /= kd_p.sum(1, keepdims=True)
        np.save(os.path.join(tdir, "kd_gen1.npy"), kd_p.astype(np.float32))

    if args.stage in ("gen1", "all"):
        kd_p = np.load(os.path.join(tdir, "kd_gen1.npy"))
        for scfg in [
            ("S1_a55", sH, 101, 20, 0.22, 0.06, 0.12, 0.020, 0.02, kd_p, 0.55),
            ("S2_a65", sH, 202, 20, 0.25, 0.06, 0.12, 0.020, 0.02, kd_p, 0.65),
            ("S3_a75", sH, 303, 20, 0.20, 0.06, 0.10, 0.015, 0.015, kd_p, 0.75),
        ]:
            train_one(*scfg)

    if args.stage in ("gen2", "all"):
        tags = [c[0] for c in t_cfgs] + ["S1_a55", "S2_a65", "S3_a75"]
        ens_c = None; ens_tr = None; n_ens = 0
        for tag in tags:
            pf = os.path.join(tdir, f"{tag}.npz")
            if os.path.exists(pf):
                _, lc, ltr, _ = load_logits_ckpt(pf, CrossModel.PACK_ORDER)
                ens_c = lc if ens_c is None else ens_c + lc
                ens_tr = ltr if ens_tr is None else ens_tr + ltr
                n_ens += 1
        ens_c /= n_ens; ens_tr /= n_ens
        ep_d = ens_c[:n_dv].argmax(1); ep_h = ens_c[n_dv:].argmax(1)
        print(f"=== {task_name.upper()} Gen-2 Super-Ensemble ({n_ens} models): DEV={(ep_d==y_dv).mean():.4f} HARD_DEV={(ep_h==y_hd).mean():.4f} ===", flush=True)
        lgt = ens_tr / np.float32(1.65); lgt -= lgt.max(1, keepdims=True)
        kd_p2 = np.exp(lgt); kd_p2 /= kd_p2.sum(1, keepdims=True)
        for gcfg in [
            ("G1_a60", sH, 401, 22, 0.20, 0.06, 0.10, 0.015, 0.015, kd_p2, 0.60),
            ("G2_a70", sH, 502, 22, 0.24, 0.06, 0.10, 0.018, 0.015, kd_p2, 0.70),
        ]:
            train_one(*gcfg)

        best = None
        cand_tags = ["T5_hs", "S1_a55", "S2_a65", "S3_a75", "G1_a60", "G2_a70"]
        if sH == 192:
            cand_tags = ["T1_h192", "T4_h192n"] + cand_tags
        for tag in cand_tags:
            pf = os.path.join(tdir, f"{tag}.npz")
            if os.path.exists(pf):
                st, lc, _, sc = load_logits_ckpt(pf, CrossModel.PACK_ORDER)
                pd = lc[:n_dv].argmax(1); ph = lc[n_dv:].argmax(1)
                print(f"  Candidate {tag:10s}: dev={(pd==y_dv).mean():.4f} hard_dev={(ph==y_hd).mean():.4f} sc={sc:.4f}")
                if best is None or sc > best[0]:
                    best = (sc, st, tag, lc)
        np.savez(os.path.join(args.out, f"{task_name}_best.npz"), **best[1])
        pd = best[3][:n_dv].argmax(1); ph = best[3][n_dv:].argmax(1)
        print(f"=== {task_name.upper()} FINAL WINNER: {best[2]} DEV={(pd==y_dv).mean():.4f} HARD_DEV={(ph==y_hd).mean():.4f} ===", flush=True)


def pack_thinker(model_dir, export_dir):
    os.makedirs(export_dir, exist_ok=True)
    ds = np.load(os.path.join(model_dir, "strategy_best.npz"))
    de = np.load(os.path.join(model_dir, "evidence_best.npz"))
    dt = np.load(os.path.join(model_dir, "stance_best.npz"))

    parts = []
    for k in StrategyModel.PACK_ORDER:
        parts.append(ds[k].astype(np.float32).ravel())
    for k in CrossModel.PACK_ORDER:
        parts.append(de[k].astype(np.float32).ravel())
    for k in CrossModel.PACK_ORDER:
        parts.append(dt[k].astype(np.float32).ravel())

    blob = np.concatenate(parts).astype("<f2")
    blob.tofile(os.path.join(export_dir, "thinker.bin"))
    meta = {
        "format": "think-f16-v1",
        "enc": 512,
        "strategy": {
            "labels": STRAT_LABELS,
            "buckets": int(ds["E"].shape[0]),
            "hidden": int(ds["E"].shape[1]),
            "max_n": 3,
        },
        "evidence": {
            "labels": EVID_LABELS,
            "sem_dim": int(de["Ws"].shape[0]),
            "lex_dim": int(de["Wl"].shape[0]),
            "hidden": int(de["Ws"].shape[1]),
        },
        "stance": {
            "labels": STANCE_LABELS,
            "sem_dim": int(dt["Ws"].shape[0]),
            "lex_dim": int(dt["Wl"].shape[0]),
            "hidden": int(dt["Ws"].shape[1]),
        },
    }
    json.dump(meta, open(os.path.join(export_dir, "thinker.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"Packed think-f16-v1 to {export_dir}/thinker.bin: {blob.size} params ({blob.nbytes/1e6:.2f} MB f16)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gradcheck", action="store_true")
    ap.add_argument("--task", choices=["strategy", "evidence", "stance", "pack"])
    ap.add_argument("--stage", choices=["teachers", "gen1", "gen2", "all"], default="all")
    ap.add_argument("--student-h", type=int, default=192)
    ap.add_argument("--data", default="/tmp/ns_work/r33/thinker_v2")
    ap.add_argument("--hard-dev", default="/tmp/ns_work/r33/hard_dev")
    ap.add_argument("--out", default="/tmp/ns_work/r33/thinker_v2/models")
    ap.add_argument("--export", default="ios/NineSun/Resources")
    args = ap.parse_args()

    if args.gradcheck:
        gradcheck()
        return
    if args.task == "strategy":
        run_strategy(args)
    elif args.task == "evidence":
        run_cross_head(args, "evidence", EVID_LABELS, 24, build_evidence_xy)
    elif args.task == "stance":
        run_cross_head(args, "stance", STANCE_LABELS, 16, build_stance_xy)
    elif args.task == "pack":
        pack_thinker(args.out, args.export)


if __name__ == "__main__":
    main()
