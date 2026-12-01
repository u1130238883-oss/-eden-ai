import Foundation

/// NineSun 自己訓練的「情緒與潛台詞理解」神經模型（affect-f16-v1）：
/// 當對方用自然、間接、沒出現固定關鍵字的說法表達心情（「整個人被掏空」「老闆當眾把我提案打槍」「身邊沒半個可以說心裡話的人」），
/// 用閱讀模型（Brain，512 維語意）＋ 1～3 字片段雙分支 LayerNorm＋SiLU 殘差網路辨識出真正的情緒狀態；
/// 對於純粹問知識、查資料、算命的句子回傳 info，不干擾正常問答。
public final class AffectNet: @unchecked Sendable {
    nonisolated(unsafe) public static var shared: AffectNet?

    public let labels: [String]
    let buckets: Int, hidden: Int, enc: Int, maxN: Int
    public let affectMin: Float
    let Wm: [Float], bm: [Float], gm: [Float], lbm: [Float]
    let E: [Float], be: [Float], ge: [Float], lbe: [Float]
    let W2: [Float], b2: [Float], gh: [Float], lbh: [Float]
    let P: [Float], c: [Float]

    struct Meta: Codable {
        let format: String
        let labels: [String]
        let buckets: Int
        let hidden: Int
        let enc: Int
        let max_n: Int?
        let affect_min: Float?
    }

    public init(weights: Data, metaJSON: Data) throws {
        let m = try JSONDecoder().decode(Meta.self, from: metaJSON)
        guard m.format == "affect-f16-v1" else { throw EchoError.badFormat(m.format) }
        labels = m.labels; buckets = m.buckets; hidden = m.hidden; enc = m.enc
        maxN = max(1, m.max_n ?? 3)
        affectMin = m.affect_min ?? 0.80
        let n = weights.count / 2
        let K = labels.count, H = hidden
        guard n == enc * H + buckets * H + H * H + K * H + 9 * H + K else { throw EchoError.missing("affect.bin 大小不對") }
        var all = [Float](repeating: 0, count: n)
        weights.withUnsafeBytes { raw in
            for i in 0..<n { all[i] = Brain.half(UInt16(littleEndian: raw.loadUnaligned(fromByteOffset: i * 2, as: UInt16.self))) }
        }
        var off = 0
        func take(_ k: Int) -> [Float] { defer { off += k }; return Array(all[off..<off + k]) }
        Wm = take(enc * H); bm = take(H); gm = take(H); lbm = take(H)
        E = take(buckets * H); be = take(H); ge = take(H); lbe = take(H)
        W2 = take(H * H); b2 = take(H); gh = take(H); lbh = take(H)
        P = take(K * H); c = take(K)
    }

    public convenience init(bundle: Bundle, name: String = "affect") throws {
        guard let bin = bundle.url(forResource: name, withExtension: "bin"),
              let json = bundle.url(forResource: name, withExtension: "json") else { throw EchoError.missing("\(name).bin / \(name).json") }
        try self.init(weights: Data(contentsOf: bin), metaJSON: Data(contentsOf: json))
    }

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

    /// 最可能的情緒標籤與信心值；沒有閱讀模型時不猜
    public func top(_ q: String, brain: Brain? = Brain.shared) -> (label: String, p: Float)? {
        guard let brain else { return nil }
        let m = brain.meaning(q)
        guard m.count == enc else { return nil }
        let f = features(q)
        guard !f.isEmpty else { return nil }
        let H = hidden, K = labels.count

        var zmRaw = bm
        for i in 0..<enc where m[i] != 0 { let v = m[i]; for j in 0..<H { zmRaw[j] += v * Wm[i * H + j] } }
        let zm = AffectNet.layerNorm(zmRaw, gm, lbm)

        var zeRaw = be
        let s = 1 / Float(f.count).squareRoot()
        for x in f { for j in 0..<H { zeRaw[j] += E[x * H + j] * s } }
        let ze = AffectNet.layerNorm(zeRaw, ge, lbe)

        var u = [Float](repeating: 0, count: H)
        for j in 0..<H { u[j] = AffectNet.silu(zm[j] + ze[j]) }

        var rRaw = b2
        for i in 0..<H where u[i] != 0 { let v = u[i]; for j in 0..<H { rRaw[j] += v * W2[i * H + j] } }
        var ur = [Float](repeating: 0, count: H)
        for j in 0..<H { ur[j] = u[j] + AffectNet.silu(rRaw[j]) }

        let h = AffectNet.layerNorm(ur, gh, lbh)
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

    private var cacheText = "", cacheResult: (label: String, p: Float)?
    private let lock = NSLock()

    func cachedTop(_ q: String) -> (label: String, p: Float)? {
        lock.lock(); defer { lock.unlock() }
        if q == cacheText { return cacheResult }
        cacheText = q
        cacheResult = top(q)
        return cacheResult
    }

    /// 高把握情緒判定（低於門檻或為 info 時回傳 nil）
    public func mood(_ q: String) -> Affect.Mood? {
        guard q.count >= 4, let t = cachedTop(q), t.label != "info", t.p >= affectMin else { return nil }
        return Affect.Mood(rawValue: t.label)
    }
}
