# -*- coding: utf-8 -*-
"""Exact shared feature extraction for ThinkerNet (think-f16-v1).

Every constant, regex/substring cue, hash function, and normalization matches
ios/EchoCore/Sources/EchoCore/ThinkerNet.swift 1-for-1 for bit-accurate parity.
"""
import re
import numpy as np

STRAT_LABELS = [
    "calc_compare",
    "compare_choice",
    "deep_why",
    "define_concept",
    "direct_fact",
    "fact_check",
    "how_to",
    "list_enum",
    "multi_hop",
    "recent_news",
]

EVID_LABELS = [
    "direct_answer",
    "noise_fluff",
    "off_topic",
    "supporting",
]

STANCE_LABELS = [
    "agree",
    "complement",
    "conflict",
]

STOP_CHARS = set("的了是在有和與跟嗎呢吧啊喔哦耶啦嗎？?！!。，,、；;：:「」『』（）()《》〈〉\"' \t\n\r～~·・-—_")

UNITS = ("公尺", "公里", "公分", "公斤", "公克", "公噸", "萬", "億", "%", "％", "度", "元", "歲", "倍", "小時", "分鐘", "光年", "平方", "伏特", "毫升", "公升")
CAUSAL_CUES = ("因為", "由於", "原因", "導致", "造成", "因此", "所以", "機制", "散射", "反射", "來自", "是由", "引起", "使得", "原理", "透過", "促使", "加速", "作用")
DEFINE_CUES = ("是指", "指的是", "是一種", "是一個", "是一門", "又稱", "簡稱", "定義", "稱為", "意思是", "是用來", "屬於", "代表", "現象")
ACTION_CUES = ("首先", "步驟", "建議", "可以", "避免", "先將", "接著", "方法", "注意", "先用", "嘗試", "定期", "記得", "應該", "不要", "搭配", "輕拍", "輕燙")
PROMO_CUES = (
    "點此", "點擊", "訂閱", "按讚", "留言", "分享", "延伸閱讀", "本文將", "本文帶你",
    "整理了", "懶人包", "限時優惠", "立即購買", "免責聲明", "版權所有", "小編",
    "看更多", "加入會員", "歡迎追蹤", "好文推薦", "廣告", "業配", "贊助商", "本篇與", "折扣碼", "團購",
    "今天就來聊聊", "今天來聊聊", "意想不到", "必備的功課", "被燒到了", "感謝版主",
    "寫得好詳細", "看完這篇", "卡一個", "路過推", "大家都不陌生",
    "接下來我們", "踏上這趟", "說不完的", "越來越受重視", "百看不厭", "大開眼界",
    "心曠神怡", "提心吊膽", "眾說紛紜", "趕快看下去",
)
NEG_VERDICT_CUES = (
    "不會", "不是", "沒有證據", "闢謠", "是謠言", "屬謠言", "屬於謠言", "純屬謠言", "誇大謠言",
    "並非", "無關", "無效", "毫無療效", "無毒", "安全", "其實不", "並不會", "沒有科學根據",
    "假消息", "誤解", "不會致癌", "不會中毒", "沒這回事", "不推薦", "不建議", "不要放",
    "不舒服", "並不能", "沒有幫助", "反而刺激", "不適合", "不壞", "較低", "更省電", "耗電量更低",
)
POS_VERDICT_CUES = (
    "會導致", "確實會", "有害", "致癌", "有毒", "危險", "容易造成", "真的會", "證實會",
    "會引起", "確實有", "會增加風險", "的確會", "會傷害", "會影響", "確實有效", "有效",
    "推薦", "值得", "舒適", "保鮮", "明顯改善", "有幫助", "確實可以", "較容易",
)
Q_FACTCHECK_CUES = ("真的", "會不會", "是不是", "有沒有", "能不能", "可以嗎", "嗎", "謠言", "假的")
Q_START_FLUFF = ("你知道", "究竟", "到底", "你是否", "想知道", "大家知道", "其實")
CAVEAT_CUES = ("但若", "不過若", "若是", "如果", "除非", "例外", "心血管", "孕婦", "慢性病", "特殊族群", "平時", "清洗時", "另一方面", "除此之外", "切記")
ANAPHORA_CUES = ("這座", "這條", "這艘", "這顆", "這項", "這個", "這類", "這股", "這時期", "這三", "這四", "兩款", "兩者", "該", "此", "它")
SIDE_TIP_CUES = ("平時", "平常", "日常", "選購時", "清洗時", "料理時", "保存時", "開蓋", "有助於", "除此之外", "順帶一提", "多年來")
SOLVE_HOW_CUES = ("即可", "就能", "可將", "淡化", "剝落", "清除")

Q_WHEN_CUES = ("哪一年", "哪年", "什麼時候", "何時", "幾月幾號")
Q_NUM_CUES = ("多高", "多長", "多大", "多重", "多深", "多快", "多少", "幾首", "幾個", "幾歲", "幾次", "幾層", "佔比")
Q_DEF_CUES = ("什麼是", "是什麼", "意思", "定義", "代表什麼", "指什麼")
Q_WHY_CUES = ("為什麼", "為甚麼", "為何", "為啥", "原因", "原理")
Q_HOW_CUES = ("怎麼", "如何", "怎樣")
Q_LIST_CUES = ("有哪些", "哪幾", "哪三", "哪四", "哪五", "哪七", "是誰")

Q_GENERIC_WORDS = (
    "請問一下", "請問", "為什麼", "為甚麼", "為何", "為啥", "怎麼樣", "怎麼辦", "怎麼", "如何",
    "什麼時候", "什麼是", "什麼", "是不是", "會不會", "有沒有", "能不能", "可不可以", "可以嗎",
    "真的嗎", "真的", "假的", "哪一個", "哪一種", "哪一座", "哪一位", "哪一年", "哪裡", "哪邊",
    "哪副", "哪些", "哪個", "幾月幾號", "多少", "多高", "多長", "多大", "多久", "幾首", "幾個",
    "幾年", "幾次", "幾歲", "比較", "推薦", "舒服", "划算", "好用", "原理", "原因", "意思",
    "概念", "到底", "究竟", "大概", "大約", "其實", "通常", "一般", "目前", "最新", "最近",
    "最大", "最高", "最長", "最早", "海拔", "發射", "去掉", "恢復", "處理", "解決", "差別",
    "差異", "優缺點", "優點", "缺點",
)

CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
CN_NUM_UNITS = ("公里", "公尺", "公分", "公斤", "公噸", "公升", "成", "首", "倍", "小時", "分鐘", "歲", "度", "萬", "億")


def fnv1a(s: str) -> int:
    h = 0x811C9DC5
    for b in s.encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h


def strat_features(q: str, B: int = 8192, max_n: int = 3):
    t = q.strip().lower()
    for ch in "？?！!。，,、～~ ":
        t = t.replace(ch, "")
    s = "^" + t + "$"
    out = set()
    for n in range(1, max_n + 1):
        if len(s) >= n:
            for i in range(len(s) - n + 1):
                out.add(fnv1a(s[i:i + n]) % B)
    return sorted(out)


def sub_chars(s: str):
    return [c for c in s.lower() if c not in STOP_CHARS]


def bigrams(chars):
    return {chars[i] + chars[i + 1] for i in range(len(chars) - 1)} if len(chars) >= 2 else set()


def _apply_unit_scale(v: float, tail: str) -> float:
    t = tail.lower()
    if t.startswith("億"):
        v *= 1e8
        t = t[1:]
    elif t.startswith("萬"):
        v *= 1e4
        t = t[1:]
    if t.startswith("公里") or t.startswith("km"):
        v *= 1000.0
    elif t.startswith("公分") or t.startswith("cm"):
        v *= 0.01
    elif t.startswith("公斤") or t.startswith("kg"):
        v *= 1000.0
    elif t.startswith("公噸"):
        v *= 1e6
    elif t.startswith("公升"):
        v *= 1000.0
    elif t.startswith("成"):
        v *= 10.0
    return v


def _parse_cn_int(token: str):
    """Parse simple Chinese integer like 九, 兩, 八十, 三百五十, 兩千."""
    if not token:
        return None
    total = 0
    cur = 0
    for ch in token:
        if ch in CN_DIGITS:
            cur = CN_DIGITS[ch]
        elif ch == "十":
            total += (cur if cur > 0 else 1) * 10
            cur = 0
        elif ch == "百":
            total += (cur if cur > 0 else 1) * 100
            cur = 0
        elif ch == "千":
            total += (cur if cur > 0 else 1) * 1000
            cur = 0
        else:
            return None
    val = total + cur
    return float(val) if val > 0 else None


_NUM_RE = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
_CN_NUM_RE = re.compile(r"[一二兩三四五六七八九十百千]+[餘多]?(?:公里|公尺|公分|公斤|公噸|公升|成|首|倍|小時|分鐘|歲|度|萬|億)")
_CAL_YEAR_RE = re.compile(r"(?:1[0-9]{3}|20[0-9]{2})年")


def extract_years(s: str):
    """Extract 4-digit calendar years followed by '年' (1000年..2099年)."""
    return [int(m.group(0)[:4]) for m in _CAL_YEAR_RE.finditer(s)]


def extract_numbers(s: str):
    """Extract unit-normalized physical/quantity numbers (excluding calendar 'XXXX年')."""
    vals = []
    for m in _NUM_RE.finditer(s):
        raw = m.group(0).replace(",", "")
        try:
            v = float(raw)
        except ValueError:
            continue
        tail = s[m.end():m.end() + 4]
        if 1000.0 <= v <= 2099.0 and tail.startswith("年"):
            continue
        vals.append(_apply_unit_scale(v, tail))

    for m in _CN_NUM_RE.finditer(s):
        seg = m.group(0)
        idx = 0
        while idx < len(seg) and seg[idx] in "一二兩三四五六七八九十百千":
            idx += 1
        num_part = seg[:idx]
        unit_part = seg[idx:]
        if unit_part.startswith("餘") or unit_part.startswith("多"):
            unit_part = unit_part[1:]
        v = _parse_cn_int(num_part)
        if v is not None:
            vals.append(_apply_unit_scale(v, unit_part))
    return vals


def unit_norm(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return (v / np.maximum(n, np.float32(1e-6))).astype(np.float32)


def extract_subject_chars(q: str):
    t = q.lower()
    for w in Q_GENERIC_WORDS:
        t = t.replace(w, "")
    sc = sub_chars(t)
    return sc if len(sc) >= 2 else sub_chars(q)


def evidence_lex_features(q: str, s: str, cos_sim: float) -> np.ndarray:
    """24 exact cross-features for (question Q, candidate sentence S)."""
    qc = sub_chars(q)
    sc = sub_chars(s)
    qset = set(qc)
    sset = set(sc)
    qbg = bigrams(qc)
    sbg = bigrams(sc)

    q_subj = extract_subject_chars(q)
    q_subj_set = set(q_subj)
    q_subj_bg = bigrams(q_subj)

    q_char_cov = len(qset & sset) / max(len(qset), 1)
    q_bg_cov = len(qbg & sbg) / max(len(qbg), 1)
    subj_char_cov = len(q_subj_set & sset) / max(len(q_subj_set), 1)
    subj_bg_cov = len(q_subj_bg & sbg) / max(len(q_subj_bg), 1)
    s_novelty = len(sset - qset) / max(len(sset), 1)
    len_s = min(len(s), 120) / 120.0

    q_nums = extract_numbers(q)
    s_nums = extract_numbers(s)
    has_digit_new = 1.0 if any(
        not any(abs(v - qv) / max(abs(v), abs(qv), 1e-6) <= 0.01 for qv in q_nums)
        for v in s_nums
    ) else 0.0
    has_year = 1.0 if (re.search(r"(?:1[0-9]{3}|20[0-3][0-9])", s) or "世紀" in s or "朝代" in s or "年代" in s) else 0.0
    has_unit = 1.0 if any(u in s for u in UNITS) else 0.0
    has_causal = 1.0 if any(c in s for c in CAUSAL_CUES) else 0.0
    has_define = 1.0 if any(c in s for c in DEFINE_CUES) else 0.0
    has_action = 1.0 if any(c in s for c in ACTION_CUES) else 0.0
    has_list_sep = min(s.count("、") + s.count("，"), 8) / 8.0

    st = s.strip()
    is_q = 1.0 if (st.endswith("？") or st.endswith("?") or st.endswith("嗎") or any(st.startswith(p) for p in Q_START_FLUFF)) else 0.0
    has_promo = 1.0 if any(c in s and c not in q for c in PROMO_CUES) else 0.0
    has_verdict = 1.0 if (any(c in s for c in NEG_VERDICT_CUES) or any(c in s for c in POS_VERDICT_CUES)) else 0.0
    q_fc = 1.0 if any(c in q for c in Q_FACTCHECK_CUES) else 0.0

    if len(q_subj) >= 2:
        lead_match = 1.0 if (q_subj[0] + q_subj[1]) in sbg else 0.0
    elif len(q_subj) == 1:
        lead_match = 1.0 if q_subj[0] in sset else 0.0
    else:
        lead_match = 0.0

    has_anaphora = 1.0 if any(c in s for c in ANAPHORA_CUES) else 0.0
    has_side_tip = 1.0 if any(c in s for c in SIDE_TIP_CUES) else 0.0
    solve_how = 1.0 if any(c in s for c in SOLVE_HOW_CUES) else 0.0

    q_when = any(c in q for c in Q_WHEN_CUES)
    q_num = any(c in q for c in Q_NUM_CUES)
    q_def = any(c in q for c in Q_DEF_CUES)
    q_why = any(c in q for c in Q_WHY_CUES)
    q_how = any(c in q for c in Q_HOW_CUES) and not ("怎麼選" in q or "怎麼挑" in q)
    q_list = any(c in q for c in Q_LIST_CUES)

    matched = (
        (q_when and has_year > 0.5)
        or (q_num and has_digit_new > 0.5)
        or (q_def and has_define > 0.5)
        or (q_why and has_causal > 0.5)
        or (q_how and (has_action > 0.5 or solve_how > 0.5))
        or (q_fc > 0.5 and has_verdict > 0.5)
        or (q_list and has_list_sep >= 0.25)
    )
    q_type_match = 1.0 if matched else 0.0
    typed_q = q_when or q_num or q_def or q_why or q_how or (q_fc > 0.5)
    q_type_mismatch = 1.0 if (typed_q and not matched) else 0.0

    return np.array([
        cos_sim, q_char_cov, q_bg_cov, s_novelty,
        len_s, has_digit_new, has_year, has_unit,
        has_causal, has_define, has_action, has_list_sep,
        is_q, has_promo, has_verdict, q_fc,
        subj_char_cov, subj_bg_cov, lead_match, has_anaphora,
        has_side_tip, q_type_match, q_type_mismatch, solve_how,
    ], dtype=np.float32)


def stance_pair_features(q: str, s1: str, s2: str, cos_12: float, cos_q1: float, cos_q2: float) -> np.ndarray:
    """16 exact order-invariant cross-source features for (Q, S1, S2)."""
    qc = sub_chars(q)
    c1 = sub_chars(s1)
    c2 = sub_chars(s2)
    qset, set1, set2 = set(qc), set(c1), set(c2)
    bg1, bg2 = bigrams(c1), bigrams(c2)

    char_jacc = len(set1 & set2) / max(len(set1 | set2), 1)
    bg_jacc = len(bg1 & bg2) / max(len(bg1 | bg2), 1)

    q_nums = extract_numbers(q)
    n1 = [v for v in extract_numbers(s1) if not any(abs(v - qv) / max(abs(v), abs(qv), 1e-6) <= 0.01 for qv in q_nums)]
    n2 = [v for v in extract_numbers(s2) if not any(abs(v - qv) / max(abs(v), abs(qv), 1e-6) <= 0.01 for qv in q_nums)]
    both_num = 1.0 if (n1 and n2) else 0.0
    num_match = 0.0
    num_conflict = 0.0
    if n1 and n2:
        matched = False
        for a in n1:
            for b in n2:
                denom = max(abs(a), abs(b), 1e-6)
                if abs(a - b) / denom <= 0.06:
                    matched = True
                    break
            if matched:
                break
        if matched:
            num_match = 1.0
        else:
            num_conflict = 1.0

    qy = set(extract_years(q))
    y1 = set(extract_years(s1)) - qy
    y2 = set(extract_years(s2)) - qy
    span1 = ("至" in s1 or "年間" in s1)
    span2 = ("至" in s2 or "年間" in s2)
    year_match = 1.0 if (y1 and y2 and len(y1 & y2) > 0) else 0.0
    year_conflict = 1.0 if (y1 and y2 and len(y1 & y2) == 0 and not span1 and not span2) else 0.0

    neg1 = any(c in s1 for c in NEG_VERDICT_CUES)
    neg2 = any(c in s2 for c in NEG_VERDICT_CUES)
    pos1 = any(c in s1 for c in POS_VERDICT_CUES) and not neg1
    pos2 = any(c in s2 for c in POS_VERDICT_CUES) and not neg2

    pol_opp = 1.0 if ((neg1 and pos2) or (neg2 and pos1)) else 0.0
    pol_both_neg = 1.0 if (neg1 and neg2) else 0.0
    pol_both_pos = 1.0 if (pos1 and pos2) else 0.0
    len_ratio = min(len(s1), len(s2)) / max(len(s1), len(s2), 1)

    cav1 = any(c in s1 for c in CAVEAT_CUES)
    cav2 = any(c in s2 for c in CAVEAT_CUES)
    asym_caveat = 1.0 if (cav1 != cav2) else 0.0

    q_only1 = (qset & set1) - set2
    q_only2 = (qset & set2) - set1
    disjoint_q_cov = min(len(q_only1), len(q_only2)) / max(len(qset), 1)

    return np.array([
        cos_12, 0.5 * (cos_q1 + cos_q2), abs(cos_q1 - cos_q2),
        char_jacc, bg_jacc, both_num,
        num_match, num_conflict, pol_opp,
        pol_both_neg, pol_both_pos, len_ratio,
        asym_caveat, disjoint_q_cov, year_match, year_conflict,
    ], dtype=np.float32)
