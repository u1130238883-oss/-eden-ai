# ThinkerNet (`think-f16-v1`) — NineSun 思考與跨網站推理大腦

NineSun 不把世界海量知識硬塞進本機記憶體，而是訓練一顆專責「**怎麼理解問題、怎麼拆解步驟、怎麼檢驗網頁證據、怎麼跨站比對共識與矛盾**」的三頭神經推理模型 `thinker.bin`（`think-f16-v1`），搭配 `ThinkingEngine.swift` 與 `WebAgent.swift` 在真實網路上搜尋、閱讀多網站全文、交叉查證並推演出答案。

## 三顆神經推理子網路架構

共用 NineSun 自訓凍結閱讀骨幹 `reader.bin`（512 維語意向量），以純 NumPy 手寫前向／反向傳播（通過雙精度數值梯度檢驗 `worst_rel_err = 2.99e-08`）、多教師集成、兩代 Born-Again 軟標籤知識蒸餾（KD）與軌跡隨機權重平均（SWA）訓練：

1. **`StrategyHead`（10 種思考策略分類）**
   - 標籤：`calc_compare`（量化比較計算）、`compare_choice`（多面向優缺點比較）、`deep_why`（因果原理解析）、`define_concept`（概念定義理解）、`direct_fact`（精準事實查詢）、`fact_check`（真偽事實查證）、`how_to`（實務步驟拆解）、`list_enum`（多來源名單整理）、`recent_news`（即時最新動態追蹤）、`multi_hop`（多步驟跳躍推理）。
   - 架構：`reader.bin` 512 維語意分支（LayerNorm）＋ 1～3 字元 FNV-1a 雜湊特徵袋（`B=8192`，LayerNorm）→ SiLU 融合 ＋ 殘差層（`H=128`）。

2. **`EvidenceHead`（4 類網頁句子證據品質檢驗）**
   - 標籤：`direct_answer`（直接回答問題核心）、`supporting`（同主題補充背景／注意事項）、`noise_fluff`（廣告導購／SEO 空話／論壇灌水／反問釣魚）、`off_topic`（同領域其他實體或離題內容）。
   - 架構：2048 維單位化跨語意互動 `[uq, us, |uq-us|, uq*us]` ＋ 24 維精確詞彙／單位化數值／主詞核心與題型配對特徵 → 雙分支 LayerNorm + SiLU ResMLP（`H=192`）。

3. **`StanceHead`（3 類跨網站說法比對，100% 順序不變）**
   - 標籤：`agree`（跨站互相印證，含不同措辭與跨單位數值換算）、`complement`（互補切角／條件提醒／A vs B 各自優缺點）、`conflict`（實質數據衝突或正反結論矛盾）。
   - 架構：2048 維對稱跨來源語意互動 `[uq, (u1+u2)/2, |u1-u2|, u1*u2]` ＋ 16 維對稱跨站特徵（去題幹數值比對、年份一致／衝突、中文數詞與單位換算、正反判詞對立、條件但書對稱度、題幹差異覆蓋） → 雙分支 LayerNorm + SiLU ResMLP（`H=192`）。

## 單次獨立盲測表現（凍結 `thinker.bin` float16，4.01 MB）

| 子網路 | `HELDOUT`（實體零重疊） | `HARD_HELDOUT`（自然口語困難題） |
|---|---:|---:|
| `StrategyHead`（10 類） | `100.00%` (600/600) | `91.00%` (91/100) |
| `EvidenceHead`（4 類） | `89.62%` (717/800) | `68.33%` (41/60) |
| `StanceHead`（3 類） | `99.00%` (594/600) | `73.33%` (44/60) |

## 重現訓練與打包流程

```bash
# 1. 產生實體嚴格互斥（train / dev / heldout 零重疊）之基礎與 V2 真實口語資料集
python3 ai/thinker/gen.py --out /tmp/ns_work/r33/thinker
python3 ai/thinker/gen_v2.py --v1-dir /tmp/ns_work/r33/thinker --out /tmp/ns_work/r33/thinker_v2

# 2. 驗證解析梯度
python3 ai/thinker/train.py --gradcheck

# 3. 訓練三顆子網路（5 教師集成 → Gen-1 蒸餾 → Gen-2 超級集成蒸餾 + SWA）
python3 ai/thinker/train.py --task strategy --stage all --data /tmp/ns_work/r33/thinker_v2 --out /tmp/ns_work/r33/thinker_v2/models
python3 ai/thinker/train.py --task evidence --stage all --data /tmp/ns_work/r33/thinker_v2 --out /tmp/ns_work/r33/thinker_v2/models
python3 ai/thinker/train.py --task stance   --stage all --data /tmp/ns_work/r33/thinker_v2 --out /tmp/ns_work/r33/thinker_v2/models

# 4. 匯出 float16 權重與設定檔至 App Bundle
python3 ai/thinker/train.py --task pack --out /tmp/ns_work/r33/thinker_v2/models --export ios/NineSun/Resources
```
