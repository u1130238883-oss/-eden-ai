import XCTest
@testable import EchoCore

/// 情緒與潛台詞理解模型（NineSun 自己訓練的 affect-f16-v1）：Swift 算出來的要跟 Python（同一份 f16 權重）一樣
final class AffectNetTests: XCTestCase {
    func testMatchesPython() throws {
        let res = EchoCoreTests.resources
        guard FileManager.default.fileExists(atPath: res.appendingPathComponent("affect.bin").path) else { throw XCTSkip("沒有 affect.bin") }
        let brain = try Brain(weights: Data(contentsOf: res.appendingPathComponent("reader.bin")),
                              metaJSON: Data(contentsOf: res.appendingPathComponent("reader.json")))
        let aff = try AffectNet(weights: Data(contentsOf: res.appendingPathComponent("affect.bin")),
                                metaJSON: Data(contentsOf: res.appendingPathComponent("affect.json")))
        let cases: [(String, String, Float)] = [
            ("連續加班三個禮拜感覺整個人都被掏空了", "tired", 0.9793),
            ("手機通訊錄翻了一圈卻不知道能打給誰說心裡話", "lonely", 0.9915),
            ("剛剛面試結束等結果心臟跳得好快坐立難安", "anxious", 0.9039),
            ("辛辛苦苦做好的簡報被同事整份拿去搶功勞氣到發抖", "angry", 0.6719),
            ("好不容易熬過半年複習今天終於考上理想的證照了", "goodNews", 0.6411),
            ("早知道當初就應該聽勸不要亂投資現在賠了這麼多", "regret", 0.9934),
            ("房間裡安靜得嚇人每天回家只有自己一個人吃飯", "lonely", 0.9834),
            ("今天吃壞肚子胃一直絞痛全身發冷沒力氣", "sick", 0.9962),
            ("台灣最高的山是哪一座海拔幾公尺", "info", 0.9904),
            ("請問量子電腦跟傳統電腦有什麼差別", "info", 0.9885)
        ]
        for (q, label, p) in cases {
            let t = try XCTUnwrap(aff.top(q, brain: brain), q)
            XCTAssertEqual(t.label, label, q)
            XCTAssertEqual(t.p, p, accuracy: 0.01, q)
        }
    }
}
