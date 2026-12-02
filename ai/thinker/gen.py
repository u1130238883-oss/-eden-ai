# -*- coding: utf-8 -*-
"""Generate 3 topic-disjoint reasoning datasets for ThinkerNet (think-f16-v1):
  1. StrategyNet (10 thinking modes)
  2. EvidenceNet (4 webpage sentence quality classes: direct_answer, supporting, noise_fluff, off_topic)
  3. StanceNet   (3 cross-source comparison classes: agree, complement, conflict)

CRITICAL HYGIENE:
  Every KB entry and open-world entity/topic is deterministically partitioned into
  STRICTLY DISJOINT entity pools (TRAIN 76% / DEV 12% / HELDOUT 12%).
  Neither DEV nor HELDOUT shares ANY entity or normalized query with TRAIN.
"""
import argparse
import glob
import hashlib
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
DATA = os.path.join(REPO, "ai/commonsense/data")


def split_bucket(key: str) -> str:
    """Deterministic entity split: 76% train, 12% dev, 12% heldout."""
    h = int(hashlib.md5(key.strip().lower().encode("utf-8")).hexdigest()[:8], 16) % 100
    if h < 76:
        return "train"
    if h < 88:
        return "dev"
    return "heldout"


def load_kb():
    """Parse structured entries from ai/commonsense/data/*.txt."""
    entries = []
    for path in sorted(glob.glob(os.path.join(DATA, "*.txt"))):
        bn = os.path.basename(path)
        if bn in ("talk.txt", "countries.txt", "superlatives.txt", "views.txt"):
            continue
        cur = None
        for raw in open(path, encoding="utf-8"):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("@"):
                if cur and cur["fields"]:
                    entries.append(cur)
                parts = line[1:].split("|")
                name = parts[0].strip()
                aliases = [a.strip() for a in (parts[1].split(",") if len(parts) > 1 else []) if a.strip()]
                kind = parts[2].strip() if len(parts) > 2 else ""
                cur = {"name": name, "aliases": aliases, "kind": kind, "file": bn, "fields": [], "split": split_bucket(name)}
            elif cur and "=" in line:
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if len(v) >= 8:
                    cur["fields"].append((k, v))
        if cur and cur["fields"]:
            entries.append(cur)
    return entries


# Rich open-world entities (STRICTLY split by split_bucket so DEV/HELDOUT are 100% unseen!)
OPEN_ENTITIES = {
    "tech": [
        "iPhone 16", "iPhone 17", "Samsung S25", "Pixel 10", "MacBook Air M4", "iPad Pro",
        "RTX 5090", "Switch 2", "PS5 Pro", "Steam Deck", "AirPods Pro 3", "Apple Watch Ultra",
        "固態電池", "量子運算", "核融合發電", "低軌衛星", "星鏈網路", "6G通訊", "腦機介面",
        "人形機器人", "自動駕駛Level 4", "氫燃料電池", "鈣鈦礦太陽能", "矽光子晶片", "3奈米製程",
        "Claude", "GPT-5", "Gemini", "DeepSeek", "Llama 4", "CUDA", "RISC-V", "WebAssembly",
        "Kubernetes", "Docker", "Rust語言", "TypeScript", "OLED螢幕", "Mini LED", "eSIM", "Wi-Fi 7",
    ],
    "places": [
        "東京", "大阪", "京都", "沖繩", "北海道", "福岡", "首爾", "釜山", "濟州島", "曼谷",
        "清邁", "新加坡", "吉隆坡", "峇里島", "胡志明市", "巴黎", "倫敦", "羅馬", "威尼斯", "米蘭",
        "巴塞隆納", "瑞士", "冰島", "挪威", "芬蘭", "紐約", "舊金山", "洛杉磯", "溫哥華", "雪梨",
        "墨爾本", "奧克蘭", "杜拜", "伊斯坦堡", "開羅", "布拉格", "維也納", "阿姆斯特丹", "慕尼黑", "柏林",
    ],
    "finance": [
        "0050", "0056", "00878", "00919", "006208", "VOO", "QQQ", "VT", "台積電股票", "輝達股票",
        "美債ETF", "高股息ETF", "市值型ETF", "黃金存摺", "比特幣", "以太幣", "日圓匯率", "美元定存",
        "定期定額", "房貸寬限期", "新青安房貸", "儲蓄險", "醫療實支實付", "失能險", "勞退自提", "綜合所得稅",
    ],
    "orgs_people": [
        "台積電", "輝達", "蘋果公司", "微軟", "Google", "特斯拉", "SpaceX", "OpenAI", "任天堂", "Sony",
        "豐田汽車", "三星電子", "亞馬遜", "Netflix", "星巴克", "UNIQLO", "IKEA", "Costco", "迪士尼", "皮克斯",
        "吉卜力工作室", "漫威影業", "哈利波特", "進擊的巨人", "海賊王", "鬼滅之刃", "咒術迴戰", "名偵探柯南",
        "灌籃高手", "七龍珠", "三體", "百年孤寂", "紅樓夢", "西遊記", "哈姆雷特", "魔戒", "沙丘", "星際效應",
    ],
    "myths_health": [
        ("微波爐加熱食物", "致癌"), ("吃隔夜菜", "亞硝酸鹽中毒"), ("喝咖啡", "骨質疏鬆"),
        ("空腹喝牛奶", "傷胃"), ("晚上吃水果", "變胖"), ("吃太鹹", "高血壓"),
        ("天天吃雞蛋", "膽固醇過高"), ("喝冰水", "傷子宮"), ("拔白頭髮", "越長越多"),
        ("吃胡蘿蔔", "改善近視"), ("打完疫苗", "不能洗澡"), ("感冒流汗", "比較快好"),
        ("關燈滑手機", "黃斑部病變"), ("手指折出聲音", "關節炎"), ("味精吃太多", "脫髮頭痛"),
        ("喝蜂蜜水", "解酒"), ("吃生大蒜", "殺死新冠病毒"), ("手機放床頭", "電磁波致癌"),
        ("燙傷塗牙膏", "幫助癒合"), ("魚刺卡喉嚨吞飯", "把刺帶下去"), ("流鼻血頭往後仰", "止血"),
        ("睡前喝紅酒", "幫助深層睡眠"), ("運動流越多汗", "燃脂越多"), ("不吃早餐", "得膽結石"),
        ("喝檸檬水", "改變酸性體質"), ("吃膠原蛋白粉", "直接補進皮膚"), ("久坐翹腳", "骨盆歪斜"),
        ("喝無糖氣泡水", "腐蝕牙齒"), ("吃香蕉配牛奶", "食物中毒"), ("吃柿子配螃蟹", "中毒"),
        ("長期戴藍光眼鏡", "預防近視加深"), ("發燒捂棉被逼汗", "快速退燒"), ("空腹吃益生菌", "被胃酸殺光"),
        ("喝豆漿", "引發乳癌"), ("吃代糖", "跟真糖一樣升血糖"), ("每天喝八杯水", "適合每個人"),
        ("吹冷氣睡覺", "面癱"), ("吃醬油", "讓傷口變黑留疤"), ("喝茶", "影響鐵質吸收"),
        ("吃褪黑激素", "產生藥物依賴"), ("使用鋁鍋煮菜", "導致阿茲海默症"), ("冷凍肉反覆解凍", "滋生細菌"),
    ],
    "measures": [
        ("玉山", "富士山", "高", "海拔", 3952, 3776, "公尺"),
        ("台北101", "東京晴空塔", "高", "高度", 508, 634, "公尺"),
        ("哈里發塔", "上海中心大廈", "高", "高度", 828, 632, "公尺"),
        ("聖母峰", "喬戈里峰", "高", "海拔", 8848, 8611, "公尺"),
        ("亞馬遜河", "長江", "長", "長度", 6400, 6300, "公里"),
        ("尼羅河", "密西西比河", "長", "長度", 6650, 6275, "公里"),
        ("台灣", "日本", "大", "面積", 36197, 377975, "平方公里"),
        ("台灣", "南韓", "大", "面積", 36197, 100210, "平方公里"),
        ("東京", "台北", "多", "人口", 1400, 250, "萬人"),
        ("印度", "美國", "多", "人口", 14.3, 3.35, "億人"),
        ("太平洋", "大西洋", "大", "面積", 16525, 10646, "萬平方公里"),
        ("馬里亞納海溝", "聖母峰", "深", "深度", 10984, 8848, "公尺"),
        ("高鐵", "自強號", "快", "時速", 300, 130, "公里"),
        ("獵豹", "博爾特", "快", "時速", 110, 44.7, "公里"),
        ("藍鯨", "非洲象", "重", "體重", 150, 6, "公噸"),
        ("木星", "地球", "大", "直徑", 139820, 12742, "公里"),
        ("太陽", "地球", "大", "直徑", 1392700, 12742, "公里"),
        ("月球", "火星", "遠", "距離", 38.4, 22500, "萬公里"),
        ("雪山", "玉山", "高", "海拔", 3886, 3952, "公尺"),
        ("吉力馬札羅山", "阿爾卑斯山白朗峰", "高", "海拔", 5895, 4808, "公尺"),
        ("新加坡", "香港", "大", "面積", 734, 1114, "平方公里"),
        ("加拿大", "澳洲", "大", "面積", 998, 769, "萬平方公里"),
        ("黃金", "銀", "重", "密度", 19.3, 10.5, "克"),
        ("音速", "光速", "快", "速度", 343, 300000000, "公尺/秒"),
        ("波音747", "空中巴士A380", "大", "載客量", 416, 555, "人"),
        ("冰島", "瑞士", "大", "面積", 103000, 41285, "平方公里"),
        ("貝加爾湖", "日月潭", "深", "深度", 1642, 27, "公尺"),
        ("大安森林公園", "紐約中央公園", "大", "面積", 26, 341, "公頃"),
    ],
    "multihop_bridges": [
        ("台積電", "創辦人", "張忠謀", "出生在哪裡", "浙江寧波", "幾歲", "93歲"),
        ("輝達", "執行長", "黃仁勳", "出生在哪裡", "台灣台南", "畢業於哪間大學", "奧勒岡州立大學與史丹佛大學"),
        ("蘋果公司", "共同創辦人", "賈伯斯", "哪一年過世", "2011年", "創辦過哪間動畫公司", "皮克斯動畫"),
        ("特斯拉", "執行長", "馬斯克", "出生在哪個國家", "南非", "還創辦了哪間太空公司", "SpaceX"),
        ("微軟", "創辦人", "比爾蓋茲", "就讀過哪間大學", "哈佛大學", "哪一年出生", "1955年"),
        ("OpenAI", "執行長", "Sam Altman", "出生在哪個州", "伊利諾州", "以前當過哪個加速器總裁", "Y Combinator"),
        ("進擊的巨人", "作者", "諫山創", "是日本哪裡人", "大分縣", "哪一年出生", "1986年"),
        ("哈利波特", "作者", "J.K.羅琳", "是哪國人", "英國", "還寫過什麼書", "偶發空缺與神探史崔克系列"),
        ("海賊王", "作者", "尾田榮一郎", "出身日本哪個縣", "熊本縣", "哪一年開始連載", "1997年"),
        ("鬼滅之刃", "作者", "吾峠呼世晴", "出身日本哪裡", "福岡縣", "哪一年完結", "2020年"),
        ("神隱少女", "導演", "宮崎駿", "還執導過哪些動畫", "龍貓、霍爾的移動城堡、蒼鷺與少年", "哪一年出生", "1941年"),
        ("你的名字", "導演", "新海誠", "出身日本哪個縣", "長野縣", "後來還拍了哪部電影", "天氣之子與鈴芽之旅"),
        ("星際效應", "導演", "諾蘭", "是哪國人", "英國與美國雙重國籍", "靠哪部片拿奧斯卡最佳導演", "奧本海默"),
        ("寄生上流", "導演", "奉俊昊", "還拍過哪些知名電影", "殺人回憶、駭人怪物、雪國列車", "是韓國哪裡人", "大邱"),
        ("相對論", "提出者", "愛因斯坦", "出生在哪個國家", "德國", "哪一年拿到諾貝爾獎", "1921年"),
        ("萬有引力定律", "發現者", "牛頓", "畢業於哪間大學", "劍橋大學", "哪一年出生", "1643年"),
        ("物種起源", "作者", "達爾文", "是哪國生物學家", "英國", "搭哪艘船環球考察", "小獵犬號"),
        ("交流電系統", "主要發明人", "尼古拉特斯拉", "出生在哪裡", "克羅埃西亞斯米良", "哪一年逝世", "1943年"),
        ("蒙娜麗莎", "畫家", "達文西", "是哪個時期的藝術家", "義大利文藝復興時期", "還有哪些名作", "最後的晚餐、維特魯威人"),
        ("星夜", "畫家", "梵谷", "是哪國人", "荷蘭", "活到幾歲", "37歲"),
        ("第九號交響曲", "作曲家", "貝多芬", "出生在哪個城市", "德國波昂", "幾歲開始聽力受損", "約28歲"),
        ("紅樓夢", "作者", "曹雪芹", "是哪個朝代的人", "清朝", "大概活在幾世紀", "18世紀"),
        ("法國", "首都", "巴黎", "人口大約多少", "市區約210萬人，都會區約1100萬人", "著名地標是什麼", "艾菲爾鐵塔與羅浮宮"),
        ("日本", "最高峰", "富士山", "海拔有多高", "3,776公尺", "位於哪兩個縣交界", "靜岡縣與山梨縣"),
        ("台灣", "最高峰", "玉山", "海拔幾公尺", "3,952公尺", "屬於哪個國家公園", "玉山國家公園"),
        ("澳洲", "首都", "坎培拉", "人口有多少", "約46萬人", "位在哪個區域", "澳洲首都領地"),
        ("瑞士", "首都", "伯恩", "主要講什麼語言", "德語", "舊城區被列為什麼", "世界文化遺產"),
        ("土耳其", "首都", "安卡拉", "人口大約多少", "約580萬人", "在哪一個半島上", "安納托利亞半島"),
        ("巴西", "首都", "巴西利亞", "哪一年啟用", "1960年", "設計建築師是誰", "奧斯卡尼邁耶"),
        ("加拿大", "首都", "渥太華", "位在哪個省", "安大略省", "官方語言是什麼", "英語與法語"),
        ("任天堂", "馬力歐之父", "宮本茂", "出身日本哪個縣", "京都府", "還創造了哪個知名系列", "薩爾達傳說與皮克敏"),
        ("亞馬遜", "創辦人", "貝佐斯", "畢業於哪間大學", "普林斯頓大學", "創辦了哪間火箭公司", "藍色起源"),
        ("三體", "作者", "劉慈欣", "拿過什麼國際科幻獎", "雨果獎", "出身中國哪裡", "山西陽泉"),
        ("百年孤寂", "作者", "馬奎斯", "是哪國作家", "哥倫比亞", "哪一年獲得諾貝爾文學獎", "1982年"),
    ],
}

# Filler prefixes & suffixes for realistic conversational variety
PRE = ["", "", "", "請問", "想問一下", "幫我查一下", "好奇問一下", "可以幫我分析", "你知道", "我想搞清楚", "幫我比對一下"]
SUF = ["", "", "", "？", "呢", "嗎", "啊", "好嗎", "可以嗎"]


def gen_strategy(kb_entries, rng):
    """Dataset 1: 10 thinking modes, strictly entity-disjoint across train/dev/heldout."""
    buckets = {"train": {m: [] for m in range(10)}, "dev": {m: [] for m in range(10)}, "heldout": {m: [] for m in range(10)}}
    MODES = [
        "calc_compare", "compare_choice", "deep_why", "define_concept", "direct_fact",
        "fact_check", "how_to", "list_enum", "multi_hop", "recent_news",
    ]
    mi = {m: i for i, m in enumerate(MODES)}

    def add(sp, mode, q):
        buckets[sp][mi[mode]].append((mode, q))

    # 1) calc_compare (measures + KB numeric pairs)
    for a, b, adj, attr, va, vb, unit in OPEN_ENTITIES["measures"]:
        sp = split_bucket(a)
        for q in [
            f"{a}比{b}{adj}多少", f"{a}跟{b}哪個比較{adj}", f"{a}和{b}哪一個更{adj}",
            f"{a}的{attr}是{b}的幾倍", f"{a}和{b}的{attr}差了多少",
            f"{a}比{b}{adj}幾倍", f"比較{a}與{b}的{attr}相差多少",
            f"{a}和{b}誰的{attr}比較大", f"{a}比{b}多出多少{unit}",
            f"算一下{a}和{b}的{attr}差值",
        ]:
            add(sp, "calc_compare", q)

    # Extra synthetic quantitative pairs from places/tech (strictly within same split!)
    for cat, attrs in [("places", [("人口", "多"), ("面積", "大"), ("機票價格", "貴"), ("飛行時間", "長")]),
                       ("tech", [("價格", "貴"), ("續航力", "長"), ("重量", "重"), ("效能分數", "高")]),
                       ("finance", [("殖利率", "高"), ("管理費", "貴"), ("近五年報酬率", "高"), ("規模", "大")])]:
        by_sp = {"train": [], "dev": [], "heldout": []}
        for x in OPEN_ENTITIES[cat]:
            by_sp[split_bucket(x)].append(x)
        for sp, lst in by_sp.items():
            for i in range(len(lst)):
                for j in range(i + 1, min(i + 4, len(lst))):
                    a, b = lst[i], lst[j]
                    attr, adj = rng.choice(attrs)
                    add(sp, "calc_compare", f"{a}和{b}的{attr}差多少")
                    add(sp, "calc_compare", f"{a}比{b}的{attr}{adj}幾倍")
                    add(sp, "calc_compare", f"{a}跟{b}哪個{attr}比較{adj}")

    # 2) compare_choice (qualitative A vs B)
    for cat, aspects in [
        ("tech", ["值得買", "好用", "推薦", "適合上班族", "拍照比較強", "CP值高", "有什麼差別", "優缺點差在哪", "怎麼選"]),
        ("places", ["好玩", "適合自由行", "適合帶長輩", "適合冬天去", "消費比較便宜", "差別在哪裡", "推薦去哪一個", "怎麼挑"]),
        ("finance", ["比較適合長期存股", "風險比較低", "值得投資", "差在哪裡", "優缺點比較", "新手該怎麼選", "報酬跟風險哪個好"]),
        ("orgs_people", ["比較好看", "風格差在哪", "比較推薦先看哪部", "各有什麼特色", "優缺點比較"]),
    ]:
        by_sp = {"train": [], "dev": [], "heldout": []}
        for x in OPEN_ENTITIES[cat]:
            by_sp[split_bucket(x)].append(x)
        for sp, lst in by_sp.items():
            for i in range(len(lst)):
                for j in range(i + 1, min(i + 6, len(lst))):
                    a, b = lst[i], lst[j]
                    for asp in rng.sample(aspects, min(4, len(aspects))):
                        if asp in ("有什麼差別", "優缺點差在哪", "差別在哪裡", "差在哪裡", "優缺點比較", "風格差在哪", "各有什麼特色"):
                            add(sp, "compare_choice", f"{a}和{b}{asp}")
                            add(sp, "compare_choice", f"{a}跟{b}比起來{asp}")
                        elif asp in ("怎麼選", "怎麼挑", "新手該怎麼選"):
                            add(sp, "compare_choice", f"{a}還是{b}{asp}")
                            add(sp, "compare_choice", f"{a}跟{b}之間要{asp}")
                        else:
                            add(sp, "compare_choice", f"{a}和{b}哪個比較{asp}")
                            add(sp, "compare_choice", f"{a}跟{b}哪一個更{asp}")

    # 3) multi_hop (2-step bridge chains)
    for root, rel, bridge, h2a, _, h2b, _ in OPEN_ENTITIES["multihop_bridges"]:
        sp = split_bucket(root)
        for q in [
            f"{root}的{rel}{h2a}", f"{root}{rel}{h2a}", f"{root}的{rel}{h2b}",
            f"請問{root}的{rel}是誰、他{h2a}", f"先查{root}的{rel}再告訴我他{h2b}",
            f"誰是{root}的{rel}？他{h2a}", f"{root}那位{rel}{h2b}",
        ]:
            add(sp, "multi_hop", q)

    # Extra multi-hop templates over orgs_people & places
    for x in OPEN_ENTITIES["orgs_people"]:
        sp = split_bucket(x)
        for q in [
            f"{x}的創辦人是哪裡出生的", f"{x}的作者還寫過什麼作品", f"{x}的導演是哪一國人",
            f"{x}現任執行長畢業於哪間大學", f"{x}總部所在城市的人口有多少",
            f"{x}的創辦人今年幾歲了", f"{x}原作者出身哪個城市",
        ]:
            add(sp, "multi_hop", q)
    for x in OPEN_ENTITIES["places"]:
        sp = split_bucket(x)
        for q in [
            f"{x}所在國家的現任領導人是誰", f"{x}最有名地標的建築師是哪國人",
            f"{x}當地主要語言的發源地在哪", f"{x}所屬國家的最高峰有多高",
        ]:
            add(sp, "multi_hop", q)

    # 4) fact_check (myths / scientific verification / yes-no truth claims)
    for subj, claim in OPEN_ENTITIES["myths_health"]:
        sp = split_bucket(subj)
        for q in [
            f"{subj}真的會{claim}嗎", f"{subj}會不會{claim}", f"聽說{subj}會{claim}是真的嗎",
            f"網路上說{subj}會{claim}是謠言還是真的", f"幫我查證{subj}是不是真的會{claim}",
            f"{subj}到底會不會{claim}？有沒有科學根據", f"專家說{subj}不會{claim}是真的嗎",
            f"{subj}真的有可能導致{claim}嗎",
        ]:
            add(sp, "fact_check", q)
    # Also from KB entries
    for e in kb_entries:
        sp = e["split"]
        n = e["name"]
        if any(k.startswith("因:") or k == "提醒" for k, _ in e["fields"]):
            add(sp, "fact_check", f"{n}是真的嗎？有沒有科學依據")
            add(sp, "fact_check", f"關於{n}網路上的說法是真的還是謠言")

    # 5) recent_news (latest / current / 2025-2026 / price / weather / policy)
    for cat in ("tech", "finance", "orgs_people", "places"):
        for x in OPEN_ENTITIES[cat]:
            sp = split_bucket(x)
            for q in [
                f"{x}最新消息是什麼", f"2026年{x}最新發展狀況", f"最近{x}發生了什麼新聞",
                f"目前{x}最新價格或行情是多少", f"現在{x}最新的政策或規定有改嗎",
                f"{x}今年有推出什麼新動態嗎", f"幫我查一下近期{x}的即時新聞",
            ]:
                add(sp, "recent_news", q)

    # 6) direct_fact, define_concept, deep_why, how_to, list_enum from KB + open entities
    for e in kb_entries:
        sp = e["split"]
        n = e["name"]
        fkeys = [k for k, _ in e["fields"]]
        if e["file"] == "howto.txt" or any(k in ("步驟", "做法", "方法") for k in fkeys):
            for q in [f"{n}怎麼辦", f"{n}要怎麼處理", f"遇到{n}該怎麼做才好", f"教我{n}的具體步驟", f"解決{n}最有效的方法是什麼"]:
                add(sp, "how_to", q)
        if e["file"] == "lists.txt" or any(k == "項目" for k in fkeys):
            for q in [f"{n}有哪些", f"列出所有{n}", f"{n}包含哪幾個項目", f"{n}分別是哪些", f"整理一下{n}的名單"]:
                add(sp, "list_enum", q)
        if any(k.startswith("因:") for k in fkeys):
            for k, _ in e["fields"]:
                if k.startswith("因:"):
                    sub = k[2:].split("/")[0].strip()
                    add(sp, "deep_why", f"為什麼{n}會{sub}")
                    add(sp, "deep_why", f"{n}{sub}的背後原因是什麼")
            add(sp, "deep_why", f"為什麼會發生{n}")
            add(sp, "deep_why", f"{n}產生的科學原理是什麼")
        if any(k == "簡介" for k in fkeys):
            add(sp, "define_concept", f"{n}是什麼")
            add(sp, "define_concept", f"什麼是{n}？簡單解釋一下")
            add(sp, "define_concept", f"{n}是什麼意思跟概念")
            add(sp, "define_concept", f"幫我科普一下{n}的原理和定義")
        if e["file"] in ("people.txt", "who.txt", "works.txt") or any(k in ("大小", "作者", "地點", "年份", "時間", "人物") for k in fkeys):
            add(sp, "direct_fact", f"{n}是誰發明的")
            add(sp, "direct_fact", f"{n}是在哪一年發生的")
            add(sp, "direct_fact", f"{n}位於哪個國家或城市")
            add(sp, "direct_fact", f"{n}的高度或面積是多少")

    # Open-world enrichment for define/why/how/list/fact
    for x in OPEN_ENTITIES["tech"]:
        sp = split_bucket(x)
        add(sp, "define_concept", f"{x}是什麼技術？原理是什麼")
        add(sp, "deep_why", f"為什麼現在大家都在討論{x}")
        add(sp, "how_to", f"新手要怎麼開始使用或入門{x}")
        add(sp, "list_enum", f"{x}有哪些主要功能或特色")
        add(sp, "direct_fact", f"{x}是哪一年發表的？誰開發的")
    for x in OPEN_ENTITIES["places"]:
        sp = split_bucket(x)
        add(sp, "list_enum", f"{x}有哪些必去景點跟必吃美食")
        add(sp, "how_to", f"去{x}自由行交通跟行程怎麼安排")
        add(sp, "direct_fact", f"{x}現在跟台灣時差幾小時？面積多大")
        add(sp, "deep_why", f"為什麼{x}這麼受觀光客歡迎")
    for x in OPEN_ENTITIES["finance"]:
        sp = split_bucket(x)
        add(sp, "define_concept", f"{x}是什麼？運作機制怎麼算")
        add(sp, "how_to", f"新手要怎麼買{x}？步驟有哪些")
        add(sp, "list_enum", f"{x}有哪些主要成分股或優缺點")
        add(sp, "deep_why", f"為什麼最近{x}波動這麼大")
        add(sp, "direct_fact", f"{x}的保管費跟配息月份是幾月")

    # Balance splits
    out = {}
    targets = {"train": 2800, "dev": 60, "heldout": 60}
    for sp, tgt in targets.items():
        rows = []
        for m_idx, mode in enumerate(MODES):
            pool = list(dict.fromkeys(q for _, q in buckets[sp][m_idx]))
            rng.shuffle(pool)
            if sp == "train":
                # Augment with natural conversational wrappers for train
                aug = list(pool)
                while len(aug) < tgt:
                    base = rng.choice(pool)
                    q = rng.choice(PRE) + base + rng.choice(SUF)
                    aug.append(q)
                chosen = aug[:tgt]
            else:
                # Dev & heldout: strictly unique clean queries (at most mild prefix if pool < tgt)
                chosen = pool[:tgt]
                k = 0
                while len(chosen) < tgt and pool:
                    q = PRE[3 + (k % (len(PRE) - 3))] + pool[k % len(pool)]
                    if q not in chosen:
                        chosen.append(q)
                    k += 1
            for q in chosen:
                rows.append((mode, q))
        rng.shuffle(rows)
        out[sp] = rows
    return out


NOISE_TEMPLATES = [
    "這篇文章將為你完整整理關於{e}的五大必看重點，千萬別錯過！",
    "點擊這裡訂閱電子報並加入會員，立即獲得{e}最新懶人包與限時折扣碼。",
    "你知道{e}背後其實藏著什麼不為人知的秘密嗎？快跟著小編一起看下去！",
    "感謝版主這麼用心分享關於{e}的資訊，寫得太棒了受益良多，已按讚收藏！",
    "延伸閱讀：2026年最夯的{e}推薦排行榜，點我看更多相關好文！",
    "免責聲明：本站所載關於{e}之內容僅供參考，版權所有翻印必究。",
    "大家對{e}有什麼看法呢？歡迎在下方留言區跟我們分享你的心得喔！",
    "本文帶你一次搞懂{e}的所有細節，建議先按讚分享再慢慢閱讀。",
    "【廣告贊助】限時團購開跑！買{e}相關周邊輸入折扣碼現折三百元，立即購買。",
    "到底{e}值不值得花時間了解？以下小編為大家整理了網友熱議的看法。",
    "想看更多{e}的深度分析嗎？歡迎追蹤我們的粉專與IG不要錯過最新貼文。",
    "關於{e}大家是不是常常搞不清楚呢？這篇懶人包幫你通通整理好了。",
    # Subtle non-keyword generic web filler (zero ad words, zero factual information!)
    "說到{e}，相信台灣人一定都不陌生，今天我們就來好好聊聊這個熱門話題。",
    "其實{e}跟我們每個人的日常生活都息息相關，非常值得花點時間認識一番。",
    "近年來越來越多民眾開始關注{e}，相關討論度在各大論壇也持續攀升。",
    "提到{e}每個人心裡想的都不太一樣，這也是為什麼這個主題總是引起熱烈討論。",
    "很多人平常都會遇到跟{e}有關的疑問，接下來我們會從不同面向切入探討。",
    "在現代社會中，了解{e}已經變成一門相當重要的課題，大家不可不重視。",
    "這陣子身邊不少朋友都在聊{e}，讓人忍不住也想深入了解背後的來龍去脈。",
    "不管是新手還是老手，只要一聊起{e}總有說不完的心得與經驗談。",
]

WEB_PREFIXES = [
    "", "", "", "根據維基百科記載，", "研究指出，", "專家說明，", "官方資料顯示，",
    "一般來說，", "從科學角度來看，", "臨床醫師表示，", "統計顯示，", "百科資料指出，",
]


def gen_evidence(kb_entries, rng):
    """Dataset 2: (label, Q, S) across 4 classes: direct_answer, supporting, noise_fluff, off_topic."""
    by_sp = {"train": [], "dev": [], "heldout": []}
    for e in kb_entries:
        by_sp[e["split"]].append(e)

    out = {}
    targets = {"train": 9000, "dev": 200, "heldout": 200}  # per class!
    for sp, tgt in targets.items():
        ents = by_sp[sp]
        by_file = {}
        for e in ents:
            by_file.setdefault(e["file"], []).append(e)

        cls_rows = {"direct_answer": [], "supporting": [], "noise_fluff": [], "off_topic": []}

        # 1) KB-derived realistic (Q, S) pairs
        for e in ents:
            n = e["name"]
            fmap = {}
            for k, v in e["fields"]:
                fmap.setdefault(k, []).append(v)

            # Collect direct Q->S and supporting S
            all_vals = [(k, v) for k, v in e["fields"]]
            pairs_for_e = []
            for k, v in e["fields"]:
                if k == "簡介":
                    pairs_for_e.append((f"{n}是什麼？", v, k))
                    pairs_for_e.append((f"請問什麼是{n}", v, k))
                elif k.startswith("因:"):
                    sub = k[2:].split("/")[0].strip()
                    pairs_for_e.append((f"為什麼{n}會{sub}？", v, k))
                    pairs_for_e.append((f"{n}{sub}的原因是什麼", v, k))
                elif k in ("步驟", "做法", "方法"):
                    pairs_for_e.append((f"{n}怎麼做？", v, k))
                    pairs_for_e.append((f"{n}要怎麼處理", v, k))
                elif k == "項目":
                    pairs_for_e.append((f"{n}有哪些？", v, k))
                elif k in ("大小", "高度", "面積", "數量", "壽命", "速度"):
                    pairs_for_e.append((f"{n}的{k}是多少？", v, k))
                elif k in ("作者", "人物", "發現者"):
                    pairs_for_e.append((f"{n}的{k}是誰？", v, k))
                elif k == "故事":
                    pairs_for_e.append((f"{n}在講什麼故事？", v, k))
                elif k == "提醒":
                    pairs_for_e.append((f"{n}要注意什麼？", v, k))

            for q, ans_v, ans_k in pairs_for_e:
                pref = rng.choice(WEB_PREFIXES)
                s_dir = pref + (ans_v if n in ans_v or rng.random() < 0.45 else f"{n}方面，{ans_v}")
                cls_rows["direct_answer"].append((q, s_dir))

                # Supporting: different field of the SAME entity (relevant background, NOT direct answer!)
                others = [(k2, v2) for k2, v2 in all_vals if k2 != ans_k and v2 != ans_v]
                if others:
                    _, v_sup = rng.choice(others)
                    s_sup = rng.choice(WEB_PREFIXES) + (v_sup if n in v_sup or rng.random() < 0.5 else f"關於{n}，{v_sup}")
                    cls_rows["supporting"].append((q, s_sup))

                # Noise/fluff: mentions SAME entity name n, but is SEO/ad/meta/question!
                s_noise = rng.choice(NOISE_TEMPLATES).format(e=n)
                cls_rows["noise_fluff"].append((q, s_noise))

                # Off-topic: hard sibling entity from SAME file/domain (or random other entity in same split)
                sibs = [o for o in by_file.get(e["file"], ents) if o["name"] != n]
                other_e = rng.choice(sibs if sibs and rng.random() < 0.7 else ents)
                if other_e["name"] != n:
                    _, v_off = rng.choice(other_e["fields"])
                    s_off = f"{other_e['name']}：{v_off}" if other_e["name"] not in v_off else v_off
                    cls_rows["off_topic"].append((q, s_off))

        # 2) Open-world Fact-Check & Measure & Multi-Hop evidence pairs (strictly in same split!)
        for subj, claim in OPEN_ENTITIES["myths_health"]:
            if split_bucket(subj) != sp:
                continue
            q1 = f"{subj}真的會{claim}嗎？"
            q2 = f"聽說{subj}會{claim}是真的嗎"
            cls_rows["direct_answer"].append((q1, f"事實查核與醫學研究均指出，正常情況下{subj}並不會導致{claim}，網傳說法屬於誤解。"))
            cls_rows["direct_answer"].append((q2, f"專家闢謠表示，目前沒有科學證據顯示{subj}會直接引起{claim}，民眾不必過度恐慌。"))
            cls_rows["direct_answer"].append((q1, f"營養師提醒，過量或方式不當時{subj}確實會增加{claim}風險，建議控制頻率與份量。"))
            cls_rows["supporting"].append((q1, f"日常生活中除了留意{subj}之外，保持均衡飲食與規律作息對整體健康同樣重要。"))
            cls_rows["supporting"].append((q2, f"這類關於{subj}的傳言在社群軟體上流傳多年，每隔一段時間就會被長輩群組轉發。"))
            cls_rows["noise_fluff"].append((q1, rng.choice(NOISE_TEMPLATES).format(e=subj)))
            cls_rows["noise_fluff"].append((q2, f"你每天都在{subj}嗎？小心健康亮紅燈！點此看完整影片與推薦保健品。"))
            # Pick another myth in same split as hard off-topic
            same_sp_myths = [(s2, c2) for s2, c2 in OPEN_ENTITIES["myths_health"] if split_bucket(s2) == sp and s2 != subj]
            if same_sp_myths:
                s2, c2 = rng.choice(same_sp_myths)
                cls_rows["off_topic"].append((q1, f"研究指出{s2}並不會造成{c2}，這也是常見的生活迷思。"))

        for a, b, adj, attr, va, vb, unit in OPEN_ENTITIES["measures"]:
            if split_bucket(a) != sp:
                continue
            q = f"{a}的{attr}是多少？"
            cls_rows["direct_answer"].append((q, f"根據官方測量資料，{a}的{attr}約為 {va} {unit}。"))
            cls_rows["supporting"].append((q, f"{a}是當地極具代表性的指標，每年吸引大量旅人與學者關注。"))
            cls_rows["noise_fluff"].append((q, rng.choice(NOISE_TEMPLATES).format(e=a)))
            cls_rows["off_topic"].append((q, f"根據最新紀錄，{b}的{attr}約為 {vb} {unit}。"))

        rows = []
        for lab, pool in cls_rows.items():
            # Deduplicate exact (q, s)
            seen = set()
            uniq = []
            for q, s in pool:
                k = (q, s)
                if k not in seen:
                    seen.add(k)
                    uniq.append((lab, q, s))
            rng.shuffle(uniq)
            if sp == "train":
                while len(uniq) < tgt and pool:
                    q, s = rng.choice(pool)
                    uniq.append((lab, rng.choice(PRE) + q, s))
                rows.extend(uniq[:tgt])
            else:
                rows.extend(uniq[:tgt])
        rng.shuffle(rows)
        out[sp] = rows
    return out


def perturb_number(s: str, rng) -> str:
    """Create a realistic conflicting numeric claim by altering a number significantly."""
    m = re.search(r"\d+(?:\.\d+)?", s)
    if not m:
        return s
    val = float(m.group(0))
    if val == 0:
        new_val = rng.choice([15, 30, 50])
    elif 1800 <= val <= 2030 and "." not in m.group(0):
        # Year conflict (shift by 12..80 years)
        delta = rng.choice([-65, -40, -25, -15, 15, 25, 40])
        new_val = int(max(1500, min(2025, val + delta)))
        return s[:m.start()] + str(new_val) + s[m.end():]
    else:
        mult = rng.choice([0.45, 0.6, 1.5, 2.2, 3.0])
        new_val = val * mult
        rep = f"{new_val:.1f}" if "." in m.group(0) else str(max(1, int(round(new_val))))
        return s[:m.start()] + rep + s[m.end():]
    return s[:m.start()] + str(new_val) + s[m.end():]


def slight_number(s: str, rng) -> str:
    """Create a corroborating numeric claim (rounded/approx within 2%)."""
    m = re.search(r"\d+(?:\.\d+)?", s)
    if not m:
        return s
    val = float(m.group(0))
    if 1800 <= val <= 2030 and "." not in m.group(0):
        return s
    new_val = val * rng.uniform(0.985, 1.015)
    rep = f"{new_val:.1f}" if "." in m.group(0) else str(max(1, int(round(new_val))))
    return s[:m.start()] + "約" + rep + s[m.end():]


def gen_stance(kb_entries, rng):
    """Dataset 3: (label, Q, S1, S2) across 3 classes: agree, complement, conflict."""
    by_sp = {"train": [], "dev": [], "heldout": []}
    for e in kb_entries:
        by_sp[e["split"]].append(e)

    out = {}
    targets = {"train": 9000, "dev": 200, "heldout": 200}  # per class!
    for sp, tgt in targets.items():
        ents = by_sp[sp]
        cls_rows = {"agree": [], "complement": [], "conflict": []}

        # 1) Fact-check myths (rich polarity agree + conflict + complement!)
        for subj, claim in OPEN_ENTITIES["myths_health"]:
            if split_bucket(subj) != sp:
                continue
            q = f"{subj}真的會{claim}嗎？"
            neg_variants = [
                f"根據醫學實證與事實查核，{subj}並不會導致{claim}，屬於常見謠言。",
                f"多位專科醫師闢謠指出，沒有科學根據顯示{subj}會引發{claim}，一般情況下相當安全。",
                f"實驗數據證實，日常{subj}與{claim}無關，並不會造成健康危害。",
                f"衛福部與學術單位皆澄清，{subj}不會引起{claim}，民眾無須擔心。",
            ]
            pos_variants = [
                f"部分臨床報告提醒，長期過度{subj}確實會增加{claim}的風險，不可掉以輕心。",
                f"營養專家警告，若忽略劑量與方式，{subj}容易造成{claim}，對身體有害。",
                f"研究觀察發現，頻繁{subj}真的會引起{claim}相關不適，建議盡量避免。",
            ]
            comp_variants = [
                f"專家也建議，平常除了注意{subj}的頻率外，保持充足睡眠與運動更能維持健康。",
                f"關於{subj}的討論最早源於早期動物實驗，後來在社群媒體上被簡化傳播。",
                f"若本身有慢性病或特殊體質，進行{subj}前可以先詢問家庭醫師的個人化建議。",
            ]
            # Agree (both debunk OR both warn)
            for i in range(len(neg_variants)):
                for j in range(i + 1, len(neg_variants)):
                    cls_rows["agree"].append((q, neg_variants[i], neg_variants[j]))
            for i in range(len(pos_variants)):
                for j in range(i + 1, len(pos_variants)):
                    cls_rows["agree"].append((q, pos_variants[i], pos_variants[j]))
            # Conflict (debunk vs warn!)
            for nv in neg_variants:
                for pv in pos_variants:
                    cls_rows["conflict"].append((q, nv, pv))
                    cls_rows["conflict"].append((q, pv, nv))
            # Complement (verdict + extra nuance/origin)
            for nv in neg_variants[:2]:
                for cv in comp_variants:
                    cls_rows["complement"].append((q, nv, cv))
                    cls_rows["complement"].append((q, cv, nv))

        # 2) Quantitative measures (numeric agree vs numeric conflict vs qualitative complement!)
        for a, b, adj, attr, va, vb, unit in OPEN_ENTITIES["measures"]:
            if split_bucket(a) != sp:
                continue
            q = f"{a}的{attr}是多少？"
            s_exact = f"根據官方地理統計，{a}的{attr}為 {va} {unit}。"
            s_approx = f"百科資料指出，{a}的{attr}大約落在 {slight_number(str(va), rng)} {unit}左右。"
            s_alt = f"測量紀錄顯示，{a}總{attr}達 {va} {unit}，與多數權威來源一致。"
            s_wrong1 = f"某旅遊網誌宣稱，{a}的{attr}只有 {perturb_number(str(va), rng)} {unit}。"
            s_wrong2 = f"部分舊版資料誤植{a}的{attr}為 {perturb_number(str(va), rng)} {unit}。"
            s_comp = f"{a}同時因獨特的地形與歷史背景聞名，每年吸引眾多研究者造訪。"
            cls_rows["agree"].append((q, s_exact, s_approx))
            cls_rows["agree"].append((q, s_exact, s_alt))
            cls_rows["conflict"].append((q, s_exact, s_wrong1))
            cls_rows["conflict"].append((q, s_alt, s_wrong2))
            cls_rows["complement"].append((q, s_exact, s_comp))

        # 3) Multi-hop bridge facts (entity agreement vs entity attribution conflict vs complement!)
        same_sp_mh = [x for x in OPEN_ENTITIES["multihop_bridges"] if split_bucket(x[0]) == sp]
        for idx_m, (root, rel, bridge, h2a, a1, h2b, a2) in enumerate(same_sp_mh):
            q = f"{root}的{rel}是誰？"
            s1 = f"資料顯示，{root}的{rel}是{bridge}。"
            s2 = f"根據維基百科介紹，創作出{root}的{rel}正是知名的{bridge}。"
            s_comp = f"{bridge}除了與{root}相關外，其背景資料指出他{h2a}的答案是{a1}。"
            cls_rows["agree"].append((q, s1, s2))
            cls_rows["complement"].append((q, s1, s_comp))
            if len(same_sp_mh) >= 2:
                other = same_sp_mh[(idx_m + 1) % len(same_sp_mh)]
                s_conf = f"網路上有文章誤稱，{root}的{rel}其實是{other[2]}而非{bridge}。"
                s_conf2 = f"另一來源指出{root}的{rel}是{other[2]}。"
                cls_rows["conflict"].append((q, s1, s_conf))
                cls_rows["conflict"].append((q, s2, s_conf2))

        # 4) KB entries (paraphrased agree, multi-field complement, natural standalone conflicts!)
        SYN_PAIRS = [
            ("大約", "約莫"), ("因為", "由於"), ("導致", "造成"), ("建議", "推薦"),
            ("可以", "能夠"), ("非常", "相當"), ("主要", "大多"), ("通常", "一般"),
            ("避免", "減少"), ("容易", "較易"), ("需要", "必須"), ("但是", "不過"),
            ("方法", "做法"), ("原因", "成因"), ("重要", "關鍵"), ("常見", "普遍"),
        ]
        def paraphrase(text):
            t = text
            for a, b in SYN_PAIRS:
                if a in t and rng.random() < 0.65:
                    t = t.replace(a, b, 1)
                elif b in t and rng.random() < 0.65:
                    t = t.replace(b, a, 1)
            parts = [p.strip() for p in re.split(r"[；;。]", t) if len(p.strip()) >= 8]
            if len(parts) >= 2 and rng.random() < 0.65:
                if rng.random() < 0.5:
                    parts = parts[:1] + parts[1:2]
                    parts.reverse()
                else:
                    parts = parts[:max(1, len(parts) - 1)]
                t = "，".join(parts)
            return t

        for e in ents:
            n = e["name"]
            fields = e["fields"]
            if not fields:
                continue
            q = f"{n}是什麼？" if any(k == "簡介" for k, _ in fields) else f"關於{n}的重點是什麼？"

            # Agree: genuinely paraphrased / reordered / approx-numeric independent website statements
            k0, v0 = fields[0]
            s_a1 = rng.choice(WEB_PREFIXES) + f"{n}：{v0}"
            v0_alt = slight_number(paraphrase(v0), rng) if re.search(r"\d", v0) else paraphrase(v0)
            s_a2 = rng.choice(["多數資料整理指出，", "綜合權威來源，", "百科說明提到，", "專家解釋，", "研究整理表示，"]) + f"就{n}來說，{v0_alt}"
            cls_rows["agree"].append((q, s_a1, s_a2))

            # Complement: field 0 + field 1 (different aspects of the SAME entity)
            if len(fields) >= 2:
                for idx2 in range(1, min(len(fields), 4)):
                    k2, v2 = fields[idx2]
                    if v2 != v0:
                        s_c2 = rng.choice(WEB_PREFIXES) + f"{n}的{k2.split(':')[0]}方面，{v2}"
                        cls_rows["complement"].append((q, s_a1, s_c2))

            # Conflict: standalone independent website statements with real contradiction (no artificial "但" clue!)
            for k_f, v_f in fields:
                if re.search(r"\d", v_f):
                    v_bad = perturb_number(v_f, rng)
                    if v_bad != v_f:
                        cls_rows["conflict"].append((
                            f"{n}的相關數據是多少？",
                            f"{rng.choice(WEB_PREFIXES)}{n}：{v_f}",
                            f"{rng.choice(WEB_PREFIXES)}{n}：{v_bad}",
                        ))
            if e["file"] == "howto.txt":
                q_h = f"{n}應該怎麼處理？"
                cls_rows["conflict"].append((
                    q_h,
                    f"專業指南建議處理{n}時採取這個做法：{v0}",
                    f"另有實測心得指出處理{n}千萬不要這樣做，實際上無效且容易造成反效果。",
                ))
                cls_rows["agree"].append((
                    q_h,
                    f"面對{n}，實務上建議：{v0}",
                    f"多位達人整理處理{n}的核心原則為：{paraphrase(v0)}",
                ))

        # 5) Qualitative comparison complements (A pros vs B pros!)
        for cat in ("tech", "places", "finance"):
            cat_ents = [x for x in OPEN_ENTITIES[cat] if split_bucket(x) == sp]
            for i in range(len(cat_ents)):
                for j in range(i + 1, min(i + 4, len(cat_ents))):
                    a, b = cat_ents[i], cat_ents[j]
                    q = f"{a}和{b}哪個比較推薦？"
                    sa = f"評測指出{a}在整體體驗與穩定度表現亮眼，適合重視長期品質的族群。"
                    sb = f"心得分析{b}的優勢在於性價比與彈性較高，對預算有限的人更有吸引力。"
                    sa_dup = f"多位使用者回饋{a}的質感與穩定度相當出色，長期使用滿意度高。"
                    sa_neg = f"實測報告批評{a}穩定度不如預期、缺點明顯，其實不推薦入手。"
                    cls_rows["complement"].append((q, sa, sb))
                    cls_rows["agree"].append((q, sa, sa_dup))
                    cls_rows["conflict"].append((q, sa, sa_neg))

        rows = []
        for lab, pool in cls_rows.items():
            seen = set()
            uniq = []
            for q, s1, s2 in pool:
                key = (q, min(s1, s2), max(s1, s2))
                if key not in seen:
                    seen.add(key)
                    # Randomize (S1, S2) order
                    if rng.random() < 0.5:
                        uniq.append((lab, q, s1, s2))
                    else:
                        uniq.append((lab, q, s2, s1))
            rng.shuffle(uniq)
            if sp == "train":
                while len(uniq) < tgt and pool:
                    q, s1, s2 = rng.choice(pool)
                    if rng.random() < 0.5:
                        s1, s2 = s2, s1
                    uniq.append((lab, rng.choice(PRE) + q, s1, s2))
                rows.extend(uniq[:tgt])
            else:
                rows.extend(uniq[:tgt])
        rng.shuffle(rows)
        out[sp] = rows
    return out


def verify_zero_overlap(name, splits):
    def norm(s):
        return re.sub(r"[\s\W_]+", "", s.lower())
    tr = {norm("\t".join(r[1:])) for r in splits["train"]}
    for sp in ("dev", "heldout"):
        ov = sum(1 for r in splits[sp] if norm("\t".join(r[1:])) in tr)
        assert ov == 0, f"LEAKAGE in {name} {sp}: {ov} exact overlaps!"
    print(f"  [{name:8s}] train={len(splits['train']):5d} dev={len(splits['dev']):4d} heldout={len(splits['heldout']):4d} (0 overlap verified!)")


def write_tsv(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write("\t".join(x.replace("\t", " ").replace("\n", " ") for x in r) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    rng = random.Random(33)
    kb = load_kb()
    print(f"Loaded {len(kb)} structured KB entries (train={sum(e['split']=='train' for e in kb)}, dev={sum(e['split']=='dev' for e in kb)}, heldout={sum(e['split']=='heldout' for e in kb)})")

    strat = gen_strategy(kb, rng)
    evid = gen_evidence(kb, rng)
    stance = gen_stance(kb, rng)

    verify_zero_overlap("strategy", strat)
    verify_zero_overlap("evidence", evid)
    verify_zero_overlap("stance", stance)

    for name, sp_map in [("strategy", strat), ("evidence", evid), ("stance", stance)]:
        for sp, rows in sp_map.items():
            write_tsv(os.path.join(args.out, f"{name}_{sp}.tsv"), rows)
    print(f"Wrote all ThinkerNet datasets to {args.out}")


if __name__ == "__main__":
    main()
