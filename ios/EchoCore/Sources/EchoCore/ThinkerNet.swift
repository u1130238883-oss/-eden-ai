import Foundation

/// NineSun 自己訓練的「思考與推理大腦」（think-f16-v1）：
/// 不靠死背世界知識，而是訓練三顆專責「怎麼想、怎麼查證、怎麼比對」的神經子網路：
///   1. StrategyHead（10 種思考策略）：讀懂問題屬於事實查證、多步驟推理、優缺點比較、量化計算、原因剖析還是最新動態
///   2. EvidenceHead（4 類證據檢驗）：讀網頁句子判斷是「直接回答」「相關補充」「廣告廢話」還是「離題內容」
///   3. StanceHead（3 類跨來源比對）：同時比對兩個網站的說法，判斷它們「互相印證」「互補」還是「互相矛盾」
public final class ThinkerNet: @unchecked Sendable {
    nonisolated(unsafe) public static var shared: ThinkerNet?

    public enum StrategyMode: String, Sendable, CaseIterable {
        case calcCompare = "calc_compare"
        case compareChoice = "compare_choice"
        case deepWhy = "deep_why"
        case defineConcept = "define_concept"
        case directFact = "direct_fact"
        case factCheck = "fact_check"
        case howTo = "how_to"
        case listEnum = "list_enum"
        case multiHop = "multi_hop"
        case recentNews = "recent_news"

        public var labelZh: String {
            switch self {
            case .calcCompare: return "量化比較計算"
            case .compareChoice: return "多面向比較分析"
            case .deepWhy: return "因果原理解析"
            case .defineConcept: return "概念定義理解"
            case .directFact: return "精準事實查詢"
            case .factCheck: return "真偽事實查證"
            case .howTo: return "實務步驟拆解"
            case .listEnum: return "多來源名單整理"
            case .multiHop: return "多步驟推理"
            case .recentNews: return "即時最新動態追蹤"
            }
        }
    }

    public struct EvidenceScore: Sendable {
        public let label: String
        public let direct: Float
        public let supporting: Float
        public let noise: Float
        public let offTopic: Float
    }

    public struct StanceScore: Sendable {
        public let label: String
        public let agree: Float
        public let complement: Float
        public let conflict: Float
    }

    struct StrategyHead {
        let labels: [String]
        let buckets, hidden, enc, maxN: Int
        let Wm, bm, gm, lbm: [Float]
        let E, be, ge, lbe: [Float]
        let W2, b2, gh, lbh: [Float]
        let P, c: [Float]
    }

    struct CrossHead {
        let labels: [String]
        let semDim, lexDim, hidden: Int
        let Ws, bs, gs, lbs: [Float]
        let Wl, bl, gl, lbl: [Float]
        let W2, b2, gh, lbh: [Float]
        let P, c: [Float]
    }

    struct Meta: Codable {
        struct StratMeta: Codable { let labels: [String]; let buckets, hidden, max_n: Int }
        struct CrossMeta: Codable { let labels: [String]; let sem_dim, lex_dim, hidden: Int }
        let format: String
        let enc: Int
        let strategy: StratMeta
        let evidence: CrossMeta
        let stance: CrossMeta
    }

    let enc: Int
    let strat: StrategyHead
    let evid: CrossHead
    let stance: CrossHead

    private let lock = NSLock()
    private var meaningCache: [String: [Float]] = [:]
    private var meaningOrder: [String] = []

    public init(weights: Data, metaJSON: Data) throws {
        let m = try JSONDecoder().decode(Meta.self, from: metaJSON)
        guard m.format == "think-f16-v1" else { throw EchoError.badFormat(m.format) }
        enc = m.enc

        let sH = m.strategy.hidden, sB = m.strategy.buckets, sK = m.strategy.labels.count
        let eH = m.evidence.hidden, eS = m.evidence.sem_dim, eL = m.evidence.lex_dim, eK = m.evidence.labels.count
        let tH = m.stance.hidden, tS = m.stance.sem_dim, tL = m.stance.lex_dim, tK = m.stance.labels.count

        let nStrat = enc * sH + sB * sH + sH * sH + sK * sH + 9 * sH + sK
        let nEvid = eS * eH + eL * eH + eH * eH + eK * eH + 9 * eH + eK
        let nStance = tS * tH + tL * tH + tH * tH + tK * tH + 9 * tH + tK
        let expected = nStrat + nEvid + nStance
        let n = weights.count / 2
        guard n == expected else { throw EchoError.missing("thinker.bin 大小不對 (\(n) != \(expected))") }

        var all = [Float](repeating: 0, count: n)
        weights.withUnsafeBytes { raw in
            for i in 0..<n { all[i] = Brain.half(UInt16(littleEndian: raw.loadUnaligned(fromByteOffset: i * 2, as: UInt16.self))) }
        }
        var off = 0
        func take(_ k: Int) -> [Float] { defer { off += k }; return Array(all[off..<off + k]) }

        strat = StrategyHead(
            labels: m.strategy.labels, buckets: sB, hidden: sH, enc: enc, maxN: max(1, m.strategy.max_n),
            Wm: take(enc * sH), bm: take(sH), gm: take(sH), lbm: take(sH),
            E: take(sB * sH), be: take(sH), ge: take(sH), lbe: take(sH),
            W2: take(sH * sH), b2: take(sH), gh: take(sH), lbh: take(sH),
            P: take(sK * sH), c: take(sK)
        )
        evid = CrossHead(
            labels: m.evidence.labels, semDim: eS, lexDim: eL, hidden: eH,
            Ws: take(eS * eH), bs: take(eH), gs: take(eH), lbs: take(eH),
            Wl: take(eL * eH), bl: take(eH), gl: take(eH), lbl: take(eH),
            W2: take(eH * eH), b2: take(eH), gh: take(eH), lbh: take(eH),
            P: take(eK * eH), c: take(eK)
        )
        stance = CrossHead(
            labels: m.stance.labels, semDim: tS, lexDim: tL, hidden: tH,
            Ws: take(tS * tH), bs: take(tH), gs: take(tH), lbs: take(tH),
            Wl: take(tL * tH), bl: take(tH), gl: take(tH), lbl: take(tH),
            W2: take(tH * tH), b2: take(tH), gh: take(tH), lbh: take(tH),
            P: take(tK * tH), c: take(tK)
        )
    }

    public convenience init(bundle: Bundle, name: String = "thinker") throws {
        guard let bin = bundle.url(forResource: name, withExtension: "bin"),
              let json = bundle.url(forResource: name, withExtension: "json") else { throw EchoError.missing("\(name).bin / \(name).json") }
        try self.init(weights: Data(contentsOf: bin), metaJSON: Data(contentsOf: json))
    }

    // MARK: - Math Helpers (exact match with ai/thinker/train.py)

    private static func layerNorm(_ x: [Float], _ g: [Float], _ b: [Float]) -> [Float] {
        let H = x.count
        var sum: Float = 0
        for i in 0..<H { sum += x[i] }
        let mean = sum / Float(H)
        var sq: Float = 0
        for i in 0..<H { let d = x[i] - mean; sq += d * d }
        let inv = 1 / (sq / Float(H) + 1e-5).squareRoot()
        var out = [Float](repeating: 0, count: H)
        for i in 0..<H { out[i] = (x[i] - mean) * inv * g[i] + b[i] }
        return out
    }

    private static func silu(_ x: Float) -> Float {
        let c = max(-30, min(30, x))
        if x >= 0 { return x / (1 + exp(-c)) }
        let e = exp(c)
        return x * e / (1 + e)
    }

    private static func softmax(_ lg: [Float]) -> [Float] {
        var mx = -Float.infinity
        for v in lg { if v > mx { mx = v } }
        var ex = [Float](repeating: 0, count: lg.count)
        var sum: Float = 0
        for i in 0..<lg.count { let v = exp(lg[i] - mx); ex[i] = v; sum += v }
        for i in 0..<lg.count { ex[i] /= sum }
        return ex
    }

    private static func unitNorm(_ v: [Float]) -> [Float] {
        var sq: Float = 0
        for x in v { sq += x * x }
        let inv = 1 / max(sq.squareRoot(), 1e-6)
        var out = [Float](repeating: 0, count: v.count)
        for i in 0..<v.count { out[i] = v[i] * inv }
        return out
    }

    private static func dot(_ a: [Float], _ b: [Float]) -> Float {
        var s: Float = 0
        for i in 0..<a.count { s += a[i] * b[i] }
        return s
    }

    private func cachedMeaning(_ text: String, brain: Brain) -> [Float] {
        lock.lock()
        if let hit = meaningCache[text] { lock.unlock(); return hit }
        lock.unlock()
        let v = brain.meaning(text)
        lock.lock()
        if meaningCache[text] == nil {
            meaningCache[text] = v
            meaningOrder.append(text)
            if meaningOrder.count > 256 {
                let old = meaningOrder.removeFirst()
                meaningCache.removeValue(forKey: old)
            }
        }
        lock.unlock()
        return v
    }

    // MARK: - Feature Extraction (exact match with ai/thinker/features.py)

    private static let stopChars = Set("的了是在有和與跟嗎呢吧啊喔哦耶啦嗎？?！!。，,、；;：:「」『』（）()《》〈〉\"' \t\n\r～~·・-—_")
    private static let units = ["公尺", "公里", "公分", "公斤", "公克", "公噸", "萬", "億", "%", "％", "度", "元", "歲", "倍", "小時", "分鐘", "光年", "平方", "伏特", "毫升", "公升"]
    private static let causalCues = ["因為", "由於", "原因", "導致", "造成", "因此", "所以", "機制", "散射", "反射", "來自", "是由", "引起", "使得", "原理", "透過", "促使", "加速", "作用"]
    private static let defineCues = ["是指", "指的是", "是一種", "是一個", "是一門", "又稱", "簡稱", "定義", "稱為", "意思是", "是用來", "屬於", "代表", "現象"]
    private static let actionCues = ["首先", "步驟", "建議", "可以", "避免", "先將", "接著", "方法", "注意", "先用", "嘗試", "定期", "記得", "應該", "不要", "搭配", "輕拍", "輕燙"]
    private static let promoCues = [
        "點此", "點擊", "訂閱", "按讚", "留言", "分享", "延伸閱讀", "本文將", "本文帶你",
        "整理了", "懶人包", "限時優惠", "立即購買", "免責聲明", "版權所有", "小編",
        "看更多", "加入會員", "歡迎追蹤", "好文推薦", "廣告", "業配", "贊助商", "本篇與", "折扣碼", "團購",
        "今天就來聊聊", "今天來聊聊", "意想不到", "必備的功課", "被燒到了", "感謝版主",
        "寫得好詳細", "看完這篇", "卡一個", "路過推", "大家都不陌生",
        "接下來我們", "踏上這趟", "說不完的", "越來越受重視", "百看不厭", "大開眼界",
        "心曠神怡", "提心吊膽", "眾說紛紜", "趕快看下去",
    ]
    private static let negVerdictCues = [
        "不會", "不是", "沒有證據", "闢謠", "是謠言", "屬謠言", "屬於謠言", "純屬謠言", "誇大謠言",
        "並非", "無關", "無效", "毫無療效", "無毒", "安全", "其實不", "並不會", "沒有科學根據",
        "假消息", "誤解", "不會致癌", "不會中毒", "沒這回事", "不推薦", "不建議", "不要放",
        "不舒服", "並不能", "沒有幫助", "反而刺激", "不適合", "不壞", "較低", "更省電", "耗電量更低",
    ]
    private static let posVerdictCues = [
        "會導致", "確實會", "有害", "致癌", "有毒", "危險", "容易造成", "真的會", "證實會",
        "會引起", "確實有", "會增加風險", "的確會", "會傷害", "會影響", "確實有效", "有效",
        "推薦", "值得", "舒適", "保鮮", "明顯改善", "有幫助", "確實可以", "較容易",
    ]
    private static let qFactCheckCues = ["真的", "會不會", "是不是", "有沒有", "能不能", "可以嗎", "嗎", "謠言", "假的"]
    private static let qStartFluff = ["你知道", "究竟", "到底", "你是否", "想知道", "大家知道", "其實"]
    private static let caveatCues = ["但若", "不過若", "若是", "如果", "除非", "例外", "心血管", "孕婦", "慢性病", "特殊族群", "平時", "清洗時", "另一方面", "除此之外", "切記"]
    private static let anaphoraCues = ["這座", "這條", "這艘", "這顆", "這項", "這個", "這類", "這股", "這時期", "這三", "這四", "兩款", "兩者", "該", "此", "它"]
    private static let sideTipCues = ["平時", "平常", "日常", "選購時", "清洗時", "料理時", "保存時", "開蓋", "有助於", "除此之外", "順帶一提", "多年來"]
    private static let solveHowCues = ["即可", "就能", "可將", "淡化", "剝落", "清除"]

    private static let qWhenCues = ["哪一年", "哪年", "什麼時候", "何時", "幾月幾號"]
    private static let qNumCues = ["多高", "多長", "多大", "多重", "多深", "多快", "多少", "幾首", "幾個", "幾歲", "幾次", "幾層", "佔比"]
    private static let qDefCues = ["什麼是", "是什麼", "意思", "定義", "代表什麼", "指什麼"]
    private static let qWhyCues = ["為什麼", "為甚麼", "為何", "為啥", "原因", "原理"]
    private static let qHowCues = ["怎麼", "如何", "怎樣"]
    private static let qListCues = ["有哪些", "哪幾", "哪三", "哪四", "哪五", "哪七", "是誰"]

    private static let qGenericWords = [
        "請問一下", "請問", "為什麼", "為甚麼", "為何", "為啥", "怎麼樣", "怎麼辦", "怎麼", "如何",
        "什麼時候", "什麼是", "什麼", "是不是", "會不會", "有沒有", "能不能", "可不可以", "可以嗎",
        "真的嗎", "真的", "假的", "哪一個", "哪一種", "哪一座", "哪一位", "哪一年", "哪裡", "哪邊",
        "哪副", "哪些", "哪個", "幾月幾號", "多少", "多高", "多長", "多大", "多久", "幾首", "幾個",
        "幾年", "幾次", "幾歲", "比較", "推薦", "舒服", "划算", "好用", "原理", "原因", "意思",
        "概念", "到底", "究竟", "大概", "大約", "其實", "通常", "一般", "目前", "最新", "最近",
        "最大", "最高", "最長", "最早", "海拔", "發射", "去掉", "恢復", "處理", "解決", "差別",
        "差異", "優缺點", "優點", "缺點",
    ]
    private static let cnDigits: [Character: Int] = ["零": 0, "〇": 0, "一": 1, "二": 2, "兩": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9]

    private static let numRegex = try! NSRegularExpression(pattern: #"\d+(?:,\d{3})*(?:\.\d+)?"#)
    private static let cnNumRegex = try! NSRegularExpression(pattern: #"[一二兩三四五六七八九十百千]+[餘多]?(?:公里|公尺|公分|公斤|公噸|公升|成|首|倍|小時|分鐘|歲|度|萬|億)"#)
    private static let yearRegex = try! NSRegularExpression(pattern: #"(?:1[0-9]{3}|20[0-3][0-9])"#)
    private static let calYearRegex = try! NSRegularExpression(pattern: #"(?:1[0-9]{3}|20[0-9]{2})年"#)

    private static func subChars(_ s: String) -> [Character] {
        s.lowercased().filter { !stopChars.contains($0) }
    }

    private static func bigrams(_ chars: [Character]) -> Set<String> {
        guard chars.count >= 2 else { return [] }
        var out = Set<String>()
        for i in 0..<(chars.count - 1) { out.insert(String([chars[i], chars[i + 1]])) }
        return out
    }

    private static func applyUnitScale(_ value: Double, tail: String) -> Double {
        var v = value
        var t = tail.lowercased()
        if t.hasPrefix("億") { v *= 1e8; t.removeFirst() }
        else if t.hasPrefix("萬") { v *= 1e4; t.removeFirst() }
        if t.hasPrefix("公里") || t.hasPrefix("km") { v *= 1000.0 }
        else if t.hasPrefix("公分") || t.hasPrefix("cm") { v *= 0.01 }
        else if t.hasPrefix("公斤") || t.hasPrefix("kg") { v *= 1000.0 }
        else if t.hasPrefix("公噸") { v *= 1e6 }
        else if t.hasPrefix("公升") { v *= 1000.0 }
        else if t.hasPrefix("成") { v *= 10.0 }
        return v
    }

    private static func parseCnInt(_ token: String) -> Double? {
        guard !token.isEmpty else { return nil }
        var total = 0, cur = 0
        for ch in token {
            if let d = cnDigits[ch] { cur = d }
            else if ch == "十" { total += (cur > 0 ? cur : 1) * 10; cur = 0 }
            else if ch == "百" { total += (cur > 0 ? cur : 1) * 100; cur = 0 }
            else if ch == "千" { total += (cur > 0 ? cur : 1) * 1000; cur = 0 }
            else { return nil }
        }
        let val = total + cur
        return val > 0 ? Double(val) : nil
    }

    private static func extractYears(_ s: String) -> [Int] {
        let ns = s as NSString
        let fullRange = NSRange(location: 0, length: ns.length)
        return calYearRegex.matches(in: s, range: fullRange).compactMap { m in
            let seg = ns.substring(with: NSRange(location: m.range.location, length: 4))
            return Int(seg)
        }
    }

    private static func extractNumbers(_ s: String) -> [Double] {
        let ns = s as NSString
        let fullRange = NSRange(location: 0, length: ns.length)
        var vals: [Double] = []
        for m in numRegex.matches(in: s, range: fullRange) {
            let raw = ns.substring(with: m.range).replacingOccurrences(of: ",", with: "")
            guard let v = Double(raw) else { continue }
            let end = m.range.location + m.range.length
            let tail = end < ns.length ? ns.substring(with: NSRange(location: end, length: min(4, ns.length - end))) : ""
            if v >= 1000.0 && v <= 2099.0 && tail.hasPrefix("年") { continue }
            vals.append(applyUnitScale(v, tail: tail))
        }
        let cnSet = Set("一二兩三四五六七八九十百千")
        for m in cnNumRegex.matches(in: s, range: fullRange) {
            let seg = ns.substring(with: m.range)
            var numPart = ""
            var unitPart = ""
            var inNum = true
            for ch in seg {
                if inNum && cnSet.contains(ch) { numPart.append(ch) }
                else { inNum = false; unitPart.append(ch) }
            }
            if unitPart.hasPrefix("餘") || unitPart.hasPrefix("多") { unitPart.removeFirst() }
            if let v = parseCnInt(numPart) {
                vals.append(applyUnitScale(v, tail: unitPart))
            }
        }
        return vals
    }

    private static func extractSubjectChars(_ q: String) -> [Character] {
        var t = q.lowercased()
        for w in qGenericWords { t = t.replacingOccurrences(of: w, with: "") }
        let sc = subChars(t)
        return sc.count >= 2 ? sc : subChars(q)
    }

    private static func evidenceLexFeatures(_ q: String, _ s: String, cosSim: Float) -> [Float] {
        let qc = subChars(q), sc = subChars(s)
        let qset = Set(qc), sset = Set(sc)
        let qbg = bigrams(qc), sbg = bigrams(sc)

        let qSubj = extractSubjectChars(q)
        let qSubjSet = Set(qSubj), qSubjBg = bigrams(qSubj)

        let qCharCov = Float(qset.intersection(sset).count) / Float(max(qset.count, 1))
        let qBgCov = Float(qbg.intersection(sbg).count) / Float(max(qbg.count, 1))
        let subjCharCov = Float(qSubjSet.intersection(sset).count) / Float(max(qSubjSet.count, 1))
        let subjBgCov = Float(qSubjBg.intersection(sbg).count) / Float(max(qSubjBg.count, 1))
        let sNovelty = Float(sset.subtracting(qset).count) / Float(max(sset.count, 1))
        let lenS = Float(min(s.count, 120)) / 120.0

        let qNums = extractNumbers(q)
        let sNums = extractNumbers(s)
        let hasDigitNew: Float = sNums.contains { v in
            !qNums.contains { qv in abs(v - qv) / max(abs(v), abs(qv), 1e-6) <= 0.01 }
        } ? 1 : 0
        let ns = s as NSString
        let hasYear: Float = (yearRegex.firstMatch(in: s, range: NSRange(location: 0, length: ns.length)) != nil
                              || s.contains("世紀") || s.contains("朝代") || s.contains("年代")) ? 1 : 0
        let hasUnit: Float = units.contains { s.contains($0) } ? 1 : 0
        let hasCausal: Float = causalCues.contains { s.contains($0) } ? 1 : 0
        let hasDefine: Float = defineCues.contains { s.contains($0) } ? 1 : 0
        let hasAction: Float = actionCues.contains { s.contains($0) } ? 1 : 0
        let sepCount = s.filter { $0 == "、" || $0 == "，" }.count
        let hasListSep = Float(min(sepCount, 8)) / 8.0

        let st = s.trimmingCharacters(in: .whitespacesAndNewlines)
        let isQ: Float = (st.hasSuffix("？") || st.hasSuffix("?") || st.hasSuffix("嗎")
                          || qStartFluff.contains { st.hasPrefix($0) }) ? 1 : 0
        let hasPromo: Float = promoCues.contains { s.contains($0) && !q.contains($0) } ? 1 : 0
        let hasVerdict: Float = (negVerdictCues.contains { s.contains($0) } || posVerdictCues.contains { s.contains($0) }) ? 1 : 0
        let qFC: Float = qFactCheckCues.contains { q.contains($0) } ? 1 : 0

        let leadMatch: Float
        if qSubj.count >= 2 {
            leadMatch = sbg.contains(String([qSubj[0], qSubj[1]])) ? 1 : 0
        } else if qSubj.count == 1 {
            leadMatch = sset.contains(qSubj[0]) ? 1 : 0
        } else {
            leadMatch = 0
        }

        let hasAnaphora: Float = anaphoraCues.contains { s.contains($0) } ? 1 : 0
        let hasSideTip: Float = sideTipCues.contains { s.contains($0) } ? 1 : 0
        let solveHow: Float = solveHowCues.contains { s.contains($0) } ? 1 : 0

        let qWhen = qWhenCues.contains { q.contains($0) }
        let qNum = qNumCues.contains { q.contains($0) }
        let qDef = qDefCues.contains { q.contains($0) }
        let qWhy = qWhyCues.contains { q.contains($0) }
        let qHow = qHowCues.contains { q.contains($0) } && !(q.contains("怎麼選") || q.contains("怎麼挑"))
        let qList = qListCues.contains { q.contains($0) }

        let matched = (qWhen && hasYear > 0.5)
            || (qNum && hasDigitNew > 0.5)
            || (qDef && hasDefine > 0.5)
            || (qWhy && hasCausal > 0.5)
            || (qHow && (hasAction > 0.5 || solveHow > 0.5))
            || (qFC > 0.5 && hasVerdict > 0.5)
            || (qList && hasListSep >= 0.25)
        let qTypeMatch: Float = matched ? 1 : 0
        let typedQ = qWhen || qNum || qDef || qWhy || qHow || (qFC > 0.5)
        let qTypeMismatch: Float = (typedQ && !matched) ? 1 : 0

        return [
            cosSim, qCharCov, qBgCov, sNovelty,
            lenS, hasDigitNew, hasYear, hasUnit,
            hasCausal, hasDefine, hasAction, hasListSep,
            isQ, hasPromo, hasVerdict, qFC,
            subjCharCov, subjBgCov, leadMatch, hasAnaphora,
            hasSideTip, qTypeMatch, qTypeMismatch, solveHow,
        ]
    }

    private static func stancePairFeatures(_ q: String, _ s1: String, _ s2: String, cos12: Float, cosQ1: Float, cosQ2: Float) -> [Float] {
        let qc = subChars(q), c1 = subChars(s1), c2 = subChars(s2)
        let qset = Set(qc), set1 = Set(c1), set2 = Set(c2)
        let bg1 = bigrams(c1), bg2 = bigrams(c2)

        let charJacc = Float(set1.intersection(set2).count) / Float(max(set1.union(set2).count, 1))
        let bgJacc = Float(bg1.intersection(bg2).count) / Float(max(bg1.union(bg2).count, 1))

        let qNums = extractNumbers(q)
        let filterQ: (Double) -> Bool = { v in
            !qNums.contains { qv in abs(v - qv) / max(abs(v), abs(qv), 1e-6) <= 0.01 }
        }
        let n1 = extractNumbers(s1).filter(filterQ)
        let n2 = extractNumbers(s2).filter(filterQ)
        let bothNum: Float = (!n1.isEmpty && !n2.isEmpty) ? 1 : 0
        var numMatch: Float = 0, numConflict: Float = 0
        if !n1.isEmpty && !n2.isEmpty {
            var matched = false
            outer: for a in n1 {
                for b in n2 {
                    let denom = max(abs(a), abs(b), 1e-6)
                    if abs(a - b) / denom <= 0.06 { matched = true; break outer }
                }
            }
            if matched { numMatch = 1 } else { numConflict = 1 }
        }

        let qy = Set(extractYears(q))
        let y1 = Set(extractYears(s1)).subtracting(qy)
        let y2 = Set(extractYears(s2)).subtracting(qy)
        let span1 = s1.contains("至") || s1.contains("年間")
        let span2 = s2.contains("至") || s2.contains("年間")
        let yearMatch: Float = (!y1.isEmpty && !y2.isEmpty && !y1.isDisjoint(with: y2)) ? 1 : 0
        let yearConflict: Float = (!y1.isEmpty && !y2.isEmpty && y1.isDisjoint(with: y2) && !span1 && !span2) ? 1 : 0

        let neg1 = negVerdictCues.contains { s1.contains($0) }
        let neg2 = negVerdictCues.contains { s2.contains($0) }
        let pos1 = posVerdictCues.contains { s1.contains($0) } && !neg1
        let pos2 = posVerdictCues.contains { s2.contains($0) } && !neg2

        let polOpp: Float = ((neg1 && pos2) || (neg2 && pos1)) ? 1 : 0
        let polBothNeg: Float = (neg1 && neg2) ? 1 : 0
        let polBothPos: Float = (pos1 && pos2) ? 1 : 0
        let lenRatio = Float(min(s1.count, s2.count)) / Float(max(s1.count, s2.count, 1))

        let cav1 = caveatCues.contains { s1.contains($0) }
        let cav2 = caveatCues.contains { s2.contains($0) }
        let asymCaveat: Float = (cav1 != cav2) ? 1 : 0

        let qOnly1 = qset.intersection(set1).subtracting(set2)
        let qOnly2 = qset.intersection(set2).subtracting(set1)
        let disjointQCov = Float(min(qOnly1.count, qOnly2.count)) / Float(max(qset.count, 1))

        return [
            cos12, 0.5 * (cosQ1 + cosQ2), abs(cosQ1 - cosQ2),
            charJacc, bgJacc, bothNum,
            numMatch, numConflict, polOpp,
            polBothNeg, polBothPos, lenRatio,
            asymCaveat, disjointQCov, yearMatch, yearConflict,
        ]
    }

    private func runCross(_ head: CrossHead, xs: [Float], xl: [Float]) -> [Float] {
        let H = head.hidden, K = head.labels.count
        var zsRaw = head.bs
        for i in 0..<head.semDim where xs[i] != 0 {
            let v = xs[i]; let base = i * H
            for j in 0..<H { zsRaw[j] += v * head.Ws[base + j] }
        }
        let zs = ThinkerNet.layerNorm(zsRaw, head.gs, head.lbs)

        var zlRaw = head.bl
        for i in 0..<head.lexDim where xl[i] != 0 {
            let v = xl[i]; let base = i * H
            for j in 0..<H { zlRaw[j] += v * head.Wl[base + j] }
        }
        let zl = ThinkerNet.layerNorm(zlRaw, head.gl, head.lbl)

        var u = [Float](repeating: 0, count: H)
        for j in 0..<H { u[j] = ThinkerNet.silu(zs[j] + zl[j]) }

        var rRaw = head.b2
        for i in 0..<H where u[i] != 0 {
            let v = u[i]; let base = i * H
            for j in 0..<H { rRaw[j] += v * head.W2[base + j] }
        }
        var ur = [Float](repeating: 0, count: H)
        for j in 0..<H { ur[j] = u[j] + ThinkerNet.silu(rRaw[j]) }

        let h = ThinkerNet.layerNorm(ur, head.gh, head.lbh)
        var lg = head.c
        for k in 0..<K {
            var v = lg[k]; let base = k * H
            for j in 0..<H { v += h[j] * head.P[base + j] }
            lg[k] = v
        }
        return ThinkerNet.softmax(lg)
    }

    // MARK: - Public Neural Reasoning APIs

    /// ① 思考策略規劃：辨識問題應該走哪一種網路搜尋與推理流程
    public func strategy(_ q: String, brain: Brain? = Brain.shared) -> (mode: StrategyMode, p: Float)? {
        guard let brain else { return nil }
        let m = cachedMeaning(q, brain: brain)
        guard m.count == strat.enc else { return nil }
        var t = q.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        t.removeAll { "？?！!。，,、～~ ".contains($0) }
        let chars = Array("^" + t + "$")
        var fset = Set<Int>()
        for n in 1...strat.maxN where chars.count >= n {
            for i in 0...(chars.count - n) {
                fset.insert(Int(Intent.fnv1a(String(chars[i..<i + n])) % UInt32(strat.buckets)))
            }
        }
        let f = fset.sorted()
        guard !f.isEmpty else { return nil }

        let H = strat.hidden, K = strat.labels.count
        var zmRaw = strat.bm
        for i in 0..<strat.enc where m[i] != 0 {
            let v = m[i]; let base = i * H
            for j in 0..<H { zmRaw[j] += v * strat.Wm[base + j] }
        }
        let zm = ThinkerNet.layerNorm(zmRaw, strat.gm, strat.lbm)

        var zeRaw = strat.be
        let s = 1 / Float(f.count).squareRoot()
        for x in f {
            let base = x * H
            for j in 0..<H { zeRaw[j] += strat.E[base + j] * s }
        }
        let ze = ThinkerNet.layerNorm(zeRaw, strat.ge, strat.lbe)

        var u = [Float](repeating: 0, count: H)
        for j in 0..<H { u[j] = ThinkerNet.silu(zm[j] + ze[j]) }

        var rRaw = strat.b2
        for i in 0..<H where u[i] != 0 {
            let v = u[i]; let base = i * H
            for j in 0..<H { rRaw[j] += v * strat.W2[base + j] }
        }
        var ur = [Float](repeating: 0, count: H)
        for j in 0..<H { ur[j] = u[j] + ThinkerNet.silu(rRaw[j]) }

        let h = ThinkerNet.layerNorm(ur, strat.gh, strat.lbh)
        var lg = strat.c
        for k in 0..<K {
            var v = lg[k]; let base = k * H
            for j in 0..<H { v += h[j] * strat.P[base + j] }
            lg[k] = v
        }
        let probs = ThinkerNet.softmax(lg)
        var best = 0
        for k in 1..<K where probs[k] > probs[best] { best = k }
        guard let mode = StrategyMode(rawValue: strat.labels[best]) else { return nil }
        return (mode, probs[best])
    }

    /// ② 證據品質與關聯檢驗：判斷某一句網頁內容是直接回答、補充、廢話廣告還是離題
    public func verifyEvidence(question q: String, sentence s: String, brain: Brain? = Brain.shared) -> EvidenceScore? {
        guard let brain else { return nil }
        let vq = cachedMeaning(q, brain: brain)
        let vs = cachedMeaning(s, brain: brain)
        guard vq.count == enc, vs.count == enc else { return nil }
        let uq = ThinkerNet.unitNorm(vq), us = ThinkerNet.unitNorm(vs)
        var xs = [Float](repeating: 0, count: enc * 4)
        for i in 0..<enc {
            xs[i] = uq[i]
            xs[enc + i] = us[i]
            xs[enc * 2 + i] = abs(uq[i] - us[i])
            xs[enc * 3 + i] = uq[i] * us[i]
        }
        let xl = ThinkerNet.evidenceLexFeatures(q, s, cosSim: ThinkerNet.dot(uq, us))
        let probs = runCross(evid, xs: xs, xl: xl)
        var best = 0
        for k in 1..<probs.count where probs[k] > probs[best] { best = k }
        func p(_ name: String) -> Float {
            evid.labels.firstIndex(of: name).map { probs[$0] } ?? 0
        }
        return EvidenceScore(
            label: evid.labels[best],
            direct: p("direct_answer"),
            supporting: p("supporting"),
            noise: p("noise_fluff"),
            offTopic: p("off_topic")
        )
    }

    /// ③ 跨來源比對：判斷兩個網站對同一題的證據是「互相印證」「互補」還是「互相矛盾」
    public func compareStance(question q: String, a s1: String, b s2: String, brain: Brain? = Brain.shared) -> StanceScore? {
        guard let brain else { return nil }
        let vq = cachedMeaning(q, brain: brain)
        let v1 = cachedMeaning(s1, brain: brain)
        let v2 = cachedMeaning(s2, brain: brain)
        guard vq.count == enc, v1.count == enc, v2.count == enc else { return nil }
        let uq = ThinkerNet.unitNorm(vq), u1 = ThinkerNet.unitNorm(v1), u2 = ThinkerNet.unitNorm(v2)
        var xs = [Float](repeating: 0, count: enc * 4)
        for i in 0..<enc {
            xs[i] = uq[i]
            xs[enc + i] = 0.5 * (u1[i] + u2[i])
            xs[enc * 2 + i] = abs(u1[i] - u2[i])
            xs[enc * 3 + i] = u1[i] * u2[i]
        }
        let xl = ThinkerNet.stancePairFeatures(
            q, s1, s2,
            cos12: ThinkerNet.dot(u1, u2),
            cosQ1: ThinkerNet.dot(uq, u1),
            cosQ2: ThinkerNet.dot(uq, u2)
        )
        let probs = runCross(stance, xs: xs, xl: xl)
        var best = 0
        for k in 1..<probs.count where probs[k] > probs[best] { best = k }
        func p(_ name: String) -> Float {
            stance.labels.firstIndex(of: name).map { probs[$0] } ?? 0
        }
        return StanceScore(
            label: stance.labels[best],
            agree: p("agree"),
            complement: p("complement"),
            conflict: p("conflict")
        )
    }
}
