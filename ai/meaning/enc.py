import os, sys, time, numpy as np
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RES = REPO + '/ios/NineSun/Resources'
sys.path.insert(0, REPO + '/ai/intent')
from encode import Encoder


def encode_batched(enc, qs, bs=128):
    """Exact length-grouped batched encoding (max_abs_diff < 2e-6 vs single encode)."""
    C, H, L = enc.cfg['n_embd'], enc.cfg['n_head'], enc.cfg['n_layer']
    D = C // H
    scale = np.float32(1.0 / np.sqrt(D))
    t = enc.t
    groups = {}
    for idx, q in enumerate(qs):
        chars = enc.norm(q)[: enc.q_max]
        ids = [enc.cls] + [enc.stoi.get(c, enc.unk) for c in chars] + [enc.sep]
        groups.setdefault(len(ids), []).append((idx, ids))
    out = np.empty((len(qs), C * 2), dtype=np.float32)
    wte, wpe, wse0, wme0 = t['wte'], t['wpe'], t['wse'][0], t['wme'][0]
    done = 0
    t0 = time.time()
    for T in sorted(groups):
        items = groups[T]
        pos_bias = wpe[:T] + wse0 + wme0
        for s0 in range(0, len(items), bs):
            chunk = items[s0:s0 + bs]
            idxs = [c[0] for c in chunk]
            ids_arr = np.array([c[1] for c in chunk], dtype=np.int32)
            N = len(chunk)
            x = wte[ids_arr] + pos_bias
            for l in range(L):
                p = f'h{l}.'
                mu = x.mean(-1, keepdims=True)
                h = (x - mu) / np.sqrt(((x - mu) ** 2).mean(-1, keepdims=True) + np.float32(1e-5)) * t[p + 'ln1_g'] + t[p + 'ln1_b']
                qkv = (h @ t[p + 'w_qkv'] + t[p + 'b_qkv']).reshape(N, T, 3, H, D)
                q_ = qkv[:, :, 0].transpose(0, 2, 1, 3)
                k_ = qkv[:, :, 1].transpose(0, 2, 1, 3)
                v_ = qkv[:, :, 2].transpose(0, 2, 1, 3)
                a = np.matmul(q_ * scale, k_.swapaxes(-1, -2))
                a = np.exp(a - a.max(-1, keepdims=True))
                a /= a.sum(-1, keepdims=True)
                y = np.matmul(a, v_).transpose(0, 2, 1, 3).reshape(N, T, C)
                x = x + y @ t[p + 'w_o'] + t[p + 'b_o']
                mu2 = x.mean(-1, keepdims=True)
                h2 = (x - mu2) / np.sqrt(((x - mu2) ** 2).mean(-1, keepdims=True) + np.float32(1e-5)) * t[p + 'ln2_g'] + t[p + 'ln2_b']
                f = np.maximum(h2 @ t[p + 'w_fc'] + t[p + 'b_fc'], np.float32(0.0))
                x = x + f @ t[p + 'w_proj'] + t[p + 'b_proj']
            muf = x.mean(-1, keepdims=True)
            xf = (x - muf) / np.sqrt(((x - muf) ** 2).mean(-1, keepdims=True) + np.float32(1e-5)) * t['lnf_g'] + t['lnf_b']
            body = xf[:, 1:-1, :].mean(1) if T > 2 else xf[:, 0, :]
            out[idxs] = np.concatenate([xf[:, 0, :], body], axis=-1)
            done += N
            if done % 10000 < bs or done == len(qs):
                dt = time.time() - t0
                print(f'  encoded {done}/{len(qs)} ({done/max(dt,1e-3):.1f} q/s)', flush=True)
    return out


if __name__ == '__main__':
    inp, out = sys.argv[1], sys.argv[2]
    qs = sorted({l.rstrip('\n').split('\t')[-1] for l in open(inp, encoding='utf-8') if l.strip()})
    E = Encoder(RES + '/reader.json', RES + '/reader.bin')
    vs = encode_batched(E, qs)
    np.save(out + '.npy', vs)
    open(out + '.txt', 'w', encoding='utf-8').write('\n'.join(qs))
    print(len(qs), 'encoded')
