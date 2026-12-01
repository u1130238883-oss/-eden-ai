# -*- coding: utf-8 -*-
"""訓練 NineSun 自己的「理解問題」模型（純 NumPy，從零開始，不用別人的權重）。

模型：一句話切成 1～3 個字的片段（「有什麼」「什麼故」「故事」…），每個片段用 FNV-1a 雜湊到 2^15 個格子，
加總後經過一層隱藏層（64 個神經元、ReLU）→ 每個題型一個分數 → softmax。
它從資料裡自己學到哪些片段代表哪一種問法；沒看過的說法，只要片段相近就能類推。
Swift 端（EchoCore/Intent.swift）用一模一樣的雜湊和數學推理。

另外接上 NineSun 自己的閱讀模型（reader.bin，預先讀過大量中文）讀出來的「意思」（ai/intent/encode.py，512 維）：
片段告訴它字長什麼樣子，意思告訴它這些字在說什麼——沒看過的說法（「怎麼一回事」）也能靠意思類推到「是什麼」。

用法：python3 ai/intent/train.py train.tsv holdout.tsv 輸出資料夾 [train_enc.npy holdout_enc.npy]
"""
import json
import os
import struct
import sys

import numpy as np

BUCKETS = 1 << 15
HIDDEN = 64
NGRAM = (1, 2, 3)


def fnv1a(s):
    h = 0x811C9DC5
    for b in s.encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def normalize(q):
    q = q.strip().lower()
    for ch in "？?！!。，,、～~ ":
        q = q.replace(ch, "")
    return q


def features(q):
    """句子 → 雜湊後的格子（重複的算一次）。前後加上邊界記號，讓模型知道「開頭」「結尾」（「什麼是X」和「X是什麼」）"""
    t = "^" + normalize(q) + "$"
    out = set()
    for n in NGRAM:
        for i in range(len(t) - n + 1):
            out.add(fnv1a(t[i:i + n]) % BUCKETS)
    return sorted(out)


def load(path):
    xs, ys = [], []
    with open(path, encoding="utf-8") as f:
        for line in f:
            lab, q = line.rstrip("\n").split("\t", 1)
            xs.append(features(q))
            ys.append(lab)
    return xs, ys


def forward(E, W1, b1, W2, b2, batch, enc=None):
    # 每句：所有格子的向量平均（＋閱讀模型讀出來的意思，已經標準化）
    D = E.shape[1]
    h0 = np.zeros((len(batch), W1.shape[0]), dtype=np.float32)
    for i, f in enumerate(batch):
        h0[i, :D] = E[f].mean(axis=0)
    if enc is not None:
        h0[:, D:] = enc
    z1 = h0 @ W1 + b1
    a1 = np.maximum(z1, 0)
    logits = a1 @ W2 + b2
    return h0, z1, a1, logits


def main():
    tr, ho, out = sys.argv[1], sys.argv[2], sys.argv[3]
    xs, ys = load(tr)
    hx, hy = load(ho)
    enc_tr = enc_ho = None
    mu = sd = None
    if len(sys.argv) > 5:
        enc_tr, enc_ho = np.load(sys.argv[4]), np.load(sys.argv[5])
        mu, sd = enc_tr.mean(0), enc_tr.std(0) + 1e-4
        enc_tr, enc_ho = ((enc_tr - mu) / sd).astype(np.float32), ((enc_ho - mu) / sd).astype(np.float32)
    ENC = 0 if enc_tr is None else enc_tr.shape[1]
    labels = sorted(set(ys))
    li = {l: i for i, l in enumerate(labels)}
    y = np.array([li[l] for l in ys])
    hyi = np.array([li[l] for l in hy])
    rng = np.random.default_rng(int(os.environ.get("INTENT_SEED", "0")))
    D = int(os.environ.get("INTENT_D", "48"))
    hid = int(os.environ.get("INTENT_H", "128"))
    epochs = int(os.environ.get("INTENT_EPOCHS", "14"))
    ls = float(os.environ.get("INTENT_LS", "0.02"))
    fdrop = float(os.environ.get("INTENT_FDROP", "0.15"))
    E = (rng.standard_normal((BUCKETS, D)) * 0.08).astype(np.float32)
    W1 = (rng.standard_normal((D + ENC, hid)) * np.sqrt(2 / (D + ENC))).astype(np.float32)
    b1 = np.zeros(hid, dtype=np.float32)
    W2 = (rng.standard_normal((hid, len(labels))) * np.sqrt(1 / hid)).astype(np.float32)
    b2 = np.zeros(len(labels), dtype=np.float32)
    params = [E, W1, b1, W2, b2]
    m = [np.zeros_like(p) for p in params]
    v = [np.zeros_like(p) for p in params]
    e_step = np.zeros(BUCKETS, dtype=np.int32)
    base_lr, B, step = float(os.environ.get("INTENT_LR", "2.5e-3")), 128, 0
    # 沒看過的說法分兩半：一半拿來挑最好的那一輪（dev），另一半才是真正的考試（test），挑的過程不會讓分數灌水
    half = len(hx) // 2
    dev = (hx[:half], hyi[:half], None if enc_ho is None else enc_ho[:half])
    test = (hx[half:], hyi[half:], None if enc_ho is None else enc_ho[half:])
    best = (-1.0, None, 0)
    DROP, WD = float(os.environ.get("INTENT_DROP", "0.30")), 2e-4

    def evaluate(X, Y, EN=None):
        correct = 0
        for s in range(0, len(X), 1024):
            _, _, _, lg = forward(E, W1, b1, W2, b2, X[s:s + 1024], None if EN is None else EN[s:s + 1024])
            correct += int((lg.argmax(1) == Y[s:s + 1024]).sum())
        return correct / len(X)

    L_cls = len(labels)
    for epoch in range(epochs):
        scale = 0.15 + 0.85 * 0.5 * (1.0 + np.cos(np.pi * epoch / max(epochs - 1, 1)))
        lr = base_lr * scale
        order = rng.permutation(len(xs))
        for s in range(0, len(order), B):
            idx = order[s:s + B]
            batch = [xs[i] for i in idx]
            if fdrop > 0:
                batch = [[x for x in f if rng.random() >= fdrop] or f[:1] for f in batch]
            h0, z1, a1, lg = forward(E, W1, b1, W2, b2, batch, None if enc_tr is None else enc_tr[idx])
            # dropout：每次隨機蓋掉一部分特徵，逼它不要只靠背某幾個細節
            keep = (rng.random(h0.shape) > DROP).astype(np.float32) / (1 - DROP)
            h0 = h0 * keep
            z1 = h0 @ W1 + b1
            a1 = np.maximum(z1, 0)
            lg = a1 @ W2 + b2
            p = np.exp(lg - lg.max(1, keepdims=True))
            p /= p.sum(1, keepdims=True)
            if ls > 0:
                g = p - (ls / L_cls)
                g[np.arange(len(idx)), y[idx]] -= (1.0 - ls)
            else:
                g = p
                g[np.arange(len(idx)), y[idx]] -= 1
            g /= len(idx)
            gW2 = a1.T @ g
            gb2 = g.sum(0)
            ga1 = g @ W2.T
            gz1 = ga1 * (z1 > 0)
            gW1 = h0.T @ gz1
            gb1 = gz1.sum(0)
            gW1 += WD * W1
            gW2 += WD * W2
            gh0 = (gz1 @ W1[:D].T) * keep[:, :D]
            step += 1
            # Dense AdamW update for W1, b1, W2, b2
            bc1, bc2 = 1.0 - 0.9 ** step, 1.0 - 0.999 ** step
            for k, gg in [(1, gW1), (2, gb1), (3, gW2), (4, gb2)]:
                m[k] = 0.9 * m[k] + 0.1 * gg
                v[k] = 0.999 * v[k] + 0.001 * gg * gg
                params[k] -= lr * (m[k] / bc1) / (np.sqrt(v[k] / bc2) + 1e-8)
            # Sparse AdamW update for E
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
            v[0][uniq] = 0.999 * v[0][uniq] + 0.001 * g_u * g_u
            mh_e = m[0][uniq] / (1.0 - 0.9 ** st)[:, None]
            vh_e = v[0][uniq] / (1.0 - 0.999 ** st)[:, None]
            E[uniq] = E[uniq] * (1.0 - lr * 1e-4) - lr * mh_e / (np.sqrt(vh_e) + 1e-8)
        et = None if enc_tr is None else enc_tr[:20000]
        d_acc = evaluate(*dev)
        print(f"epoch {epoch + 1:2d}/{epochs} lr={lr:.4f}: 訓練 {evaluate(xs[:20000], y[:20000], et):.4f}  沒看過的說法（挑選用）{d_acc:.4f}", flush=True)
        if d_acc > best[0]:
            best = (d_acc, [p_.copy() for p_ in params], epoch + 1)
    # 用挑選組最好的那一輪；考試組的分數才是真正的成績
    for p_, b_ in zip(params, best[1]):
        p_[...] = b_
    print(f"用第 {best[2]} 輪。考試組（沒看過的說法）：{evaluate(*test):.4f}", flush=True)
    # 第三組：改進的過程完全沒用過的說法，最後的成績
    if len(sys.argv) > 7:
        x3, y3 = load(sys.argv[6])
        e3 = ((np.load(sys.argv[7]) - mu) / sd).astype(np.float32)
        print(f"第三組（全新的說法，最後的成績）：{evaluate(x3, np.array([li[l] for l in y3]), e3):.4f}", flush=True)

    # 錯在哪
    _, _, _, lg = forward(E, W1, b1, W2, b2, hx, enc_ho)
    pred = lg.argmax(1)
    wrong = {}
    with open(ho, encoding="utf-8") as f:
        qs = [l.rstrip("\n").split("\t", 1)[1] for l in f]
    for q, a, b in zip(qs, hyi, pred):
        if a != b:
            wrong.setdefault(f"{labels[a]}→{labels[b]}", []).append(q)
    for k, v_ in sorted(wrong.items(), key=lambda kv: -len(kv[1]))[:15]:
        print(f"  {k}: {len(v_)}  例：{v_[:3]}")

    # 匯出：intent.json（題型、設定）＋ intent.bin（float32：E、W1、b1、W2、b2 依序）
    meta = {"format": "intent-f32-v1", "labels": labels, "buckets": BUCKETS, "dim": D, "hidden": hid, "ngram": list(NGRAM), "enc": ENC}
    with open(f"{out}/intent.json", "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    with open(f"{out}/intent.bin", "wb") as f:
        for p_ in params:
            f.write(p_.astype("<f4").tobytes())
        if ENC:
            f.write(mu.astype("<f4").tobytes())
            f.write(sd.astype("<f4").tobytes())
    print("寫出", out, "大小", sum(p_.size for p_ in params) * 4 // 1024, "KB")


if __name__ == "__main__":
    main()
