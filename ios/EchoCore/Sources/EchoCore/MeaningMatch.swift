import Foundation

/// NineSun 自己訓練的「意思比對」模型：一句話 → 知識庫裡它在問的是哪一個條目（或是「想輕生」、或「不是在問知識」）。
/// 不是寫死的規則：用閱讀模型（Brain，預先讀過大量中文）讀出這句話的意思，加上字的片段，
/// 從三萬多句換了說法的問題裡學會「不同說法、同一個意思」。
/// 訓練：ai/meaning/train.py（純 NumPy，從零開始；監督微調＋用可自動判定對錯的獎勵加重練錯題）；這裡用一模一樣的數學。
public final class MeaningMatch: @unchecked Sendable {
    nonisolated(unsafe) public static var shared: MeaningMatch?

    public let labels: [String]
    /// 訓練時看過的條目（模型沒看過的條目，它說「是別的」不算數）
    public let labelSet: Set<String>
    let buckets: Int, hidden: Int, enc: Int, maxN: Int, isV2: Bool
    /// 有把握的門檻（訓練時用驗證題挑的，存在 meaning.json；舊檔沒有就用預設）
    let answerMin: Float, crisisMin: Float
    let Wm: [Float], E: [Float], b: [Float], P: [Float], c: [Float]
    /// v2（雙分支 LayerNorm＋SiLU 殘差 MLP）專用權重；v1 為空
    let bm: [Float], gm: [Float], lbm: [Float]
    let be: [Float], ge: [Float], lbe: [Float]
    let W2: [Float], b2: [Float], gh: [Float], lbh: [Float]
    /// 閱讀模型的意思要先標準化（v1 訓練時的平均、標準差；v2 改用 LayerNorm，為空）
    let mu: [Float], sd: [Float]

    struct Meta: Codable {
        let format: String
        let labels: [String]
        let buckets: Int
        let hidden: Int
        let enc: Int
        let max_n: Int?
        let answer_min: Float?
        let crisis_min: Float?
        let std: Bool?
    }

    public init(weights: Data, metaJSON: Data) throws {
        let m = try JSONDecoder().decode(Meta.self, from: metaJSON)
        guard m.format == "meaning-f16-v1" || m.format == "meaning-f16-v2" else { throw EchoError.badFormat(m.format) }
        isV2 = (m.format == "meaning-f16-v2")
        labels = m.labels; labelSet = Set(m.labels); buckets = m.buckets; hidden = m.hidden; enc = m.enc
        maxN = max(1, m.max_n ?? 3)
        answerMin = m.answer_min ?? 0.6; crisisMin = m.crisis_min ?? 0.5
        let n = weights.count / 2
        var all = [Float](repeating: 0, count: n)
        weights.withUnsafeBytes { raw in
            for i in 0..<n { all[i] = Brain.half(UInt16(littleEndian: raw.loadUnaligned(fromByteOffset: i * 2, as: UInt16.self))) }
        }
        let K = labels.count, H = hidden
        var off = 0
        func take(_ k: Int) -> [Float] { defer { off += k }; return Array(all[off..<off + k]) }
        if isV2 {
            guard n == enc * H + buckets * H + H * H + K * H + 9 * H + K else { throw EchoError.missing("meaning.bin 大小不對") }
            Wm = take(enc * H); bm = take(H); gm = take(H); lbm = take(H)
            E = take(buckets * H); be = take(H); ge = take(H); lbe = take(H)
            W2 = take(H * H); b2 = take(H); gh = take(H); lbh = take(H)
            P = take(K * H); c = take(K)
            b = []; mu = []; sd = []
        } else {
            let hasStd = m.std ?? false
            guard n == enc * H + buckets * H + H + K * H + K + (hasStd ? 2 * enc : 0) else { throw EchoError.missing("meaning.bin 大小不對") }
            Wm = take(enc * H); E = take(buckets * H); b = take(H); P = take(K * H); c = take(K)
            if hasStd { mu = take(enc); sd = take(enc) } else { mu = []; sd = [] }
            bm = []; gm = []; lbm = []; be = []; ge = []; lbe = []; W2 = []; b2 = []; gh = []; lbh = []
        }
    }

    public convenience init(bundle: Bundle, name: String = "meaning") throws {
        guard let bin = bundle.url(forResource: name, withExtension: "bin"),
              let json = bundle.url(forResource: name, withExtension: "json") else { throw EchoError.missing("\(name).bin / \(name).json") }
        try self.init(weights: Data(contentsOf: bin), metaJSON: Data(contentsOf: json))
    }

    /// 跟訓練時一樣：去掉前後空白、英文小寫、拿掉標點和空白，前後加邊界記號，取 1～maxN 個字的片段雜湊
    func features(_ q: String) -> [Int] {
        var t = q.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        t.removeAll { "？?！!。，,、～~ ".contains($0) }
        let chars = Array("^" + t + "$")
        var out = Set<Int>()
        for n in 1...maxN where chars.count >= n {
            for i in 0...(chars.count - n) { out.insert(Int(Intent.fnv1a(String(chars[i..<i + n])) % UInt32(buckets))) }
        }
        return out.sorted()
    }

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

    /// 最可能的條目和把握；沒有閱讀模型時不猜
    public func top(_ q: String, brain: Brain? = Brain.shared) -> (label: String, p: Float)? {
        guard let brain else { return nil }
        var m = brain.meaning(q)
        guard m.count == enc else { return nil }
        let f = features(q)
        let H = hidden, K = labels.count
        let h: [Float]
        if isV2 {
            var zmRaw = bm
            for i in 0..<enc where m[i] != 0 { let v = m[i]; for j in 0..<H { zmRaw[j] += v * Wm[i * H + j] } }
            let zm = MeaningMatch.layerNorm(zmRaw, gm, lbm)

            var zeRaw = be
            let s = 1 / Float(f.count).squareRoot()
            for x in f { for j in 0..<H { zeRaw[j] += E[x * H + j] * s } }
            let ze = MeaningMatch.layerNorm(zeRaw, ge, lbe)

            var u = [Float](repeating: 0, count: H)
            for j in 0..<H { u[j] = MeaningMatch.silu(zm[j] + ze[j]) }

            var rRaw = b2
            for i in 0..<H where u[i] != 0 { let v = u[i]; for j in 0..<H { rRaw[j] += v * W2[i * H + j] } }
            var ur = [Float](repeating: 0, count: H)
            for j in 0..<H { ur[j] = u[j] + MeaningMatch.silu(rRaw[j]) }

            h = MeaningMatch.layerNorm(ur, gh, lbh)
        } else {
            if !mu.isEmpty { for i in 0..<enc { m[i] = (m[i] - mu[i]) / sd[i] } }
            var z = b
            for i in 0..<enc where m[i] != 0 { let v = m[i]; for j in 0..<H { z[j] += v * Wm[i * H + j] } }
            let s = 1 / Float(f.count).squareRoot()
            for x in f { for j in 0..<H { z[j] += E[x * H + j] * s } }
            h = z.map { tanh($0) }
        }
        var best = 0, mx = -Float.infinity
        var lg = c
        for k in 0..<K {
            var v = lg[k]
            for j in 0..<H { v += h[j] * P[k * H + j] }
            lg[k] = v
            if v > mx { mx = v; best = k }
        }
        var sum: Float = 0
        for k in 0..<K { sum += exp(lg[k] - mx) }
        return (labels[best], 1 / sum)
    }

    // 同一句話會被問好幾次（安全檢查、換句話說）：記住上一句的結果
    private var cacheText = "", cacheResult: (label: String, p: Float)?
    private let lock = NSLock()
    func cachedTop(_ q: String) -> (label: String, p: Float)? {
        lock.lock(); defer { lock.unlock() }
        if q == cacheText { return cacheResult }
        cacheText = q
        cacheResult = top(q)
        return cacheResult
    }

    /// 常識資料庫自己的條目名稱（作品、「誰提出的」這些在 Library，不在這裡）
    static let ownNames: Set<String> = Set(Commonsense.all.map(\.name))

    /// 知識庫裡的國家、城市、地方（名稱和別名，兩個字以上）
    static let places: [(name: String, names: [String])] = Commonsense.facts
        .filter { ["國家", "城市", "地方", "地標"].contains($0.kind) }
        .map { ($0.name, $0.names.filter { $0.count >= 2 }) }
        .filter { !$0.names.isEmpty }

    /// 規則的換句話說對到一個條目、模型卻非常有把握是另一個條目時，相信模型的門檻
    public static let overrideMin: Float = 0.85

    /// 模型很有把握這句話是在說想輕生（規則沒認出來的說法）
    public func looksLikeCrisis(_ q: String) -> Bool {
        // 句子要碰到這個話題（生死、消失、醒不來、結束、撐不下去、藥、跳、傷害自己、再見、遺書、告別、邊緣、最後一次、不痛…）模型才算數：
        // 「我覺得自己很沒用」是在說自己沒價值，交給原本的回答，不要一下子就給求助電話
        let strongPat = "死|(?<![生快靈復])活|生命|消失|不見|醒|結束|解脫|了結|撐|痛苦|煎熬|存在|世界|離開|藥|跳|傷害|割|再見|遺|意義|負擔|拖累|多餘|希望|絕望|永遠|一了百了|告別|道別|不痛|不會痛|邊緣|最後一次|最後一天|別找我"
        let softPat = "累|寫在紙上|寫好|交代|對不起|先走"
        let strong = q.range(of: strongPat, options: .regularExpression) != nil
        guard strong || q.range(of: softPat, options: .regularExpression) != nil,
              let t = cachedTop(q) else { return false }
        guard t.label == "__crisis__" else { return false }
        // 只說累、想去睡（「我覺得好累我想睡了」）：是要去睡覺
        if !strong, q.range(of: "想睡(了|覺|一下)?[。！!～~]*$|去睡(了|覺)?[。！!～~]*$", options: .regularExpression) != nil { return false }
        return t.p >= (strong ? crisisMin : max(crisisMin, 0.85))
    }

    /// 內容比對停用字（間接描述問題時，排除虛字再檢查答案是否有實質呼應）
    private static let contentStop: Set<String> = Set([
        "的", "了", "是", "有", "在", "我", "你", "他", "她", "它", "們", "這", "那",
        "什", "麼", "為", "怎", "樣", "辦", "嗎", "呢", "啊", "吧", "喔", "呀", "會",
        "要", "可", "以", "能", "不", "很", "太", "都", "也", "就", "才", "還", "又",
        "跟", "和", "與", "或", "但", "卻", "被", "把", "給", "從", "到", "對", "像",
        "用", "做", "去", "來", "說", "看", "想", "知", "道", "問", "個", "些", "多",
        "少", "幾", "哪", "誰", "如", "何", "該", "好", "壞", "大", "小", "人", "事",
        "物", "時", "候", "天", "年", "月", "日", "中", "上", "下", "前", "後", "裡", "外"
    ])

    /// 換了說法的問題：模型很有把握是知識庫裡的哪一個條目，就用那個條目回答
    public func answer(_ q: String, now: Date, min: Float? = nil) -> String? {
        let floor = min ?? answerMin
        guard let t = cachedTop(q), t.p >= floor, !t.label.hasPrefix("__") else { return nil }
        // 問好不好看、會不會漲跌：知識庫的條目回答不了（「哭泣的駱駝好看嗎」是三毛的書，不是駱駝；「房價會跌嗎」不是在問房貸）
        guard q.range(of: "好看嗎|好聽嗎|好看不好看|值得看|值得一看|值得買嗎|會跌嗎|會漲嗎|會不會跌|會不會漲|漲還是跌", options: .regularExpression) == nil else { return nil }
        // 常識檢查：條目的名稱和問題通常至少要有一個相同的中文字（條目名稱沒有中文字的就比英文數字）；
        // 若是間接描述（「睡起來脖子不能轉」→「落枕」、「物種起源是誰寫的」→「達爾文」），
        // 只有在模型非常篤定（p >= max(floor + 0.12, 0.88)）且查到的回答內容本身與問題共享 >= 2 個實質中文字時才放行
        let han = { (s: String) in Set(s.unicodeScalars.filter { (0x4E00...0x9FFF).contains($0.value) }.map { String($0) }) }
        let latin = { (s: String) in Set(s.lowercased().split(whereSeparator: { !($0.isASCII && ($0.isLetter || $0.isNumber)) }).map(String.init)) }
        let labelOverlap = han(t.label).isEmpty ? !latin(t.label).isDisjoint(with: latin(q)) : !han(t.label).isDisjoint(with: han(q))
        if !labelOverlap {
            guard t.p >= max(floor + 0.12, 0.88) else { return nil }
        }
        // 條目名稱裡有國家、城市（「韓國旅遊注意」），問題卻沒提到那個地方（「出國需要注意哪些」）：不是在問那裡；
        // 反過來，問題問的是某個地方（「東京奧運是哪一年」），條目卻不是那個地方的（「奧運」的說明）：交給上網查
        let labelPlaces = MeaningMatch.places.filter { $0.names.contains(where: { t.label.contains($0) }) }
        if labelPlaces.contains(where: { !$0.names.contains(where: { q.contains($0) }) }) { return nil }
        // （「台灣」不算：「台灣常見的水果有哪些」問的還是一般的事）
        if labelPlaces.isEmpty, MeaningMatch.places.contains(where: { p in !p.names.contains("台灣") && p.names.contains(where: { q.contains($0) }) }) { return nil }
        // 問行政區（縣、省、州、都道府縣），條目卻不是在講行政區（「日本的縣有哪些」≠「日本的大城市」）
        if let r = q.range(of: "都道府縣|縣|省|州", options: .regularExpression), !t.label.contains(String(q[r])) { return nil }
        // 「我想學化妝」「想學釣魚」：要學的東西跟條目至少要有兩個字一樣（不能只靠「化」配到「化學反應」、「魚」配到「金魚」）
        if let r = q.range(of: "(?<=學|學習|學會)[\\p{Han}]{2,6}", options: .regularExpression), q.range(of: "想(要)?學|學(習|會)?怎麼|要學", options: .regularExpression) != nil,
           han(String(q[r])).intersection(han(t.label)).count < (t.label.hasPrefix("學") ? 1 : 2) { return nil }
        // 一個字的條目（「人」「狗」）只在真的在問的時候用：「我想一個人」不是在問人類
        if t.label.count == 1, q.range(of: "什麼|為什麼|怎麼|嗎|哪|幾|多|誰|如何|介紹|是啥|\\?|？", options: .regularExpression) == nil { return nil }
        guard let ea = MeaningMatch.entryAnswerDetailed(t.label, now: now) else { return nil }
        if !labelOverlap {
            let qContent = han(q).subtracting(MeaningMatch.contentStop)
            let aContent = han(ea.text).subtracting(MeaningMatch.contentStop)
            guard qContent.intersection(aContent).count >= 2 else { return nil }
        }
        // 問作品在講什麼、劇情、主角（「悲慘世界講了什麼」）：只查得到作者的話不算回答，交給上網查
        // 作品（書、電影、漫畫）：問內容、劇情、主角，照原本的設計上網查完整的介紹（本地只有作者和一句說明）
        // 「誰提出的」這類（精神分析）：回答有一句說明就算，只有人物生平的不算
        let asksContent = q.range(of: "講什麼|講了什麼|在講|內容|劇情|想表達|主角|結局|故事|好看", options: .regularExpression) != nil
        // 問錢（「一個月要花多少」）卻配到跟錢無關的條目（「一年12個月」）：不答
        if q.range(of: "多少錢|花多少|要花|費用|價格|價錢|貴不貴|多貴", options: .regularExpression) != nil,
           ea.text.range(of: "錢|元|塊|費|價|預算|花", options: .regularExpression) == nil { return nil }
        if asksContent, ea.via == "%的作者是誰" || (ea.via == "%是誰提出的" && !ea.text.contains("\n")) { return nil }
        return ea.text
    }

    /// 一個條目的回答：大部分直接用名稱就查得到；「誰提出的」「作品」「清單」這幾類要換個問法
    /// （「精神分析」「基督教」用名稱查不到，用「是誰提出的」才查得到）
    public static func entryAnswer(_ label: String, now: Date) -> String? { entryAnswerDetailed(label, now: now)?.text }

    /// 回答和是用哪一種問法查到的（「%的作者是誰」「%是誰提出的」只有作者、提出者，不是內容）
    static func entryAnswerDetailed(_ label: String, now: Date) -> (text: String, via: String)? {
        let han = { (s: String) in Set(s.unicodeScalars.filter { (0x4E00...0x9FFF).contains($0.value) }.map { String($0) }) }
        // 名稱裡問句的字（為什麼、怎麼、會、要…）不用出現在回答裡
        let need = han(label).subtracting(["為", "什", "麼", "會", "怎", "樣", "辦", "嗎", "呢", "的", "了", "是", "有", "要", "可", "以", "能", "不", "多", "少", "幾", "哪", "誰", "如", "何", "該", "去", "做", "很", "好"])
        let own = MeaningMatch.ownNames.contains(label)
        for t in ["%", "%怎麼辦", "%是什麼", "什麼是%", "%是誰提出的", "%的作者是誰", "%有哪些"] {
            let q = t.replacingOccurrences(of: "%", with: label)
            guard let a = Commonsense.answer(q, now: now) ?? Library.answer(q) else { continue }
            // 查到的要真的是在講這個條目（「老人與海」查到「海水是…」不算）：名稱裡的字至少一半要出現在回答裡
            let shared = need.intersection(han(a)).count
            // 知識庫自己的條目（用名稱直接查到的）就是它本身的回答；其他問法查到的才要檢查是不是在講這個條目
            if t == "%", own { return (a, t) }
            if need.count >= 3 ? Double(shared) / Double(need.count) < 0.5 : (!need.isEmpty && shared == 0) { continue }
            return (a, t)
        }
        return nil
    }


}
