# -*- coding: utf-8 -*-
"""Generate V2 ultra-diverse real-world training datasets for ThinkerNet (think-f16-v1).

Preserves the exact frozen V1 synthetic dev/heldout TSVs from --v1-dir so V1 vs V2
comparisons are 100% apples-to-apples, and programmatically asserts ZERO overlap
against:
  1) synthetic dev & heldout TSVs
  2) natural_reasoning.py HARD_DEV & HARD_HELDOUT (strictly blind!)
"""
import argparse
import os
import random
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gen as gen_v1
import natural_reasoning as nr


def norm_text(s: str) -> str:
    return re.sub(r"[\s\W_]+", "", s.lower())


# ---------------------------------------------------------------------------
# Hand-crafted authentic colloquial Taiwanese Mandarin TRAIN_V2 suites
# (100% disjoint topics & phrasings from HARD_DEV and HARD_HELDOUT!)
# ---------------------------------------------------------------------------
STRAT_NATURAL_V2 = [
    # calc_compare
    ("calc_compare", "富士山跟玉山哪一座海拔比較高大概差了幾百公尺"),
    ("calc_compare", "台北101跟杜拜哈里發塔高度落差大概幾百公尺"),
    ("calc_compare", "尼羅河跟亞馬遜河全長相差大概幾公里"),
    ("calc_compare", "地球到月球跟地球到火星的距離差了幾倍"),
    ("calc_compare", "台灣面積跟冰島比起來大概小了幾倍"),
    ("calc_compare", "日本東京都會區人口是台北市的幾倍多"),
    ("calc_compare", "獵豹衝刺時速大概是人類百米冠軍的幾倍快"),
    ("calc_compare", "白銀跟純金的比重差了大概多少"),
    ("calc_compare", "音速跟光速在空氣裡的速度差了幾個數量級"),
    ("calc_compare", "波音747跟空中巴士A380最大載客量差幾個人"),
    ("calc_compare", "太陽體積大概可以裝下幾顆地球"),
    ("calc_compare", "日月潭跟俄羅斯貝加爾湖最大水深落差幾公尺"),
    ("calc_compare", "搭高鐵跟自己開高速公路從台北到左營差幾小時"),
    ("calc_compare", "新加坡跟香港的國土面積哪邊大多少平方公里"),
    ("calc_compare", "0050跟0056近五年的年化報酬率差了幾個百分點"),
    # compare_choice
    ("compare_choice", "整理家裡買無線吸塵器跟拖地機哪個先買比較划算"),
    ("compare_choice", "冬天出國滑雪去北海道跟韓國江原道氛圍跟交通各有哪些優點"),
    ("compare_choice", "換筆電買MacBook Air跟輕薄Windows筆電哪台對文書族更適合"),
    ("compare_choice", "存退休金買美國公債ETF跟台灣市值型ETF風險跟報酬怎麼取捨"),
    ("compare_choice", "在家追劇買OLED電視還是Mini LED電視哪種比較護眼耐用"),
    ("compare_choice", "新手學程式語言先學Python還是TypeScript職涯發展差在哪"),
    ("compare_choice", "買除濕機挑壓縮機式還是除濕輪式冬天用各有哪些優缺點"),
    ("compare_choice", "自由行去首爾還是釜山美食跟步調哪邊比較適合放空"),
    ("compare_choice", "租車環島選油電車還是純電車長途加油充電哪個省事"),
    ("compare_choice", "平常通勤戴入耳式降噪耳機還是耳罩式耳機哪種久戴舒服"),
    ("compare_choice", "買房要選重劃區新大樓還是市區中古公寓優缺點差在哪裡"),
    ("compare_choice", "學畫畫買iPad Pro配觸控筆還是專業繪圖板哪個先入手划算"),
    ("compare_choice", "吃保健食品選魚油還是磷蝦油吸收率跟價格各自有什麼好處"),
    ("compare_choice", "去歐洲蜜月選瑞士看山還是義大利逛古蹟哪邊行程更推薦"),
    ("compare_choice", "小資族定期定額買006208還是美股VOO長期存哪支比較好"),
    # deep_why
    ("deep_why", "砂石車轉彎的時候視野死角那麼危險物理原理是什麼"),
    ("deep_why", "潛水員下潛太深耳朵會劇痛是怎麼造成的"),
    ("deep_why", "為啥山谷白天吹谷風晚上卻反過來吹山風"),
    ("deep_why", "高爾夫球表面刻那麼多凹洞除了造型還有什麼空氣動力作用"),
    ("deep_why", "微波爐加熱食物從裡面先熱起來背後的物理道理是什麼"),
    ("deep_why", "為啥冬天的柏油路看起來不會發亮夏天大太陽卻像有積水"),
    ("deep_why", "熱氣球只靠加熱空氣就能飛上天空是什麼科學機制"),
    ("deep_why", "人剛起床的時候身高比晚上稍微高一點是怎麼形成的"),
    ("deep_why", "為啥鐵塊丟進水裡會沉下去幾萬噸的郵輪卻能浮在水面"),
    ("deep_why", "切完生洋蔥眼睛一直刺痛流淚背後的化學原理是什麼"),
    ("deep_why", "冬天車窗玻璃裡面常起霧外面卻不會是怎麼造成的"),
    ("deep_why", "閃電明明跟雷聲同時產生為啥總是先看到光才聽到聲音"),
    ("deep_why", "跑完步大腿隔天痠痛到走不動背後的生理機制是什麼"),
    ("deep_why", "北極圈夏天太陽整天都不會下山是什麼天文道理造成的"),
    ("deep_why", "為啥用吸管吸飲料水會自己往上跑而不是流下去"),
    # define_concept
    ("define_concept", "財經新聞常說的軟著陸跟硬著陸到底代表什麼現象"),
    ("define_concept", "股市常講的融資斷頭到底是怎麼一回事"),
    ("define_concept", "營養學講的升糖指數GI值白話怎麼理解"),
    ("define_concept", "天文課本上的紅移現象是指哪種物理效應"),
    ("define_concept", "心理學常提的確認偏誤用白話講到底是什麼意思"),
    ("define_concept", "經濟學課本裡的沉沒成本到底代表什麼概念"),
    ("define_concept", "科技新聞一直在說的邊緣運算到底是怎麼一回事"),
    ("define_concept", "醫學上說的基礎代謝率BMR白話怎麼理解"),
    ("define_concept", "投資圈常聽到的本益比跟股價淨值比是指哪種指標"),
    ("define_concept", "物理課提到的共振效應到底代表什麼現象"),
    ("define_concept", "法律新聞常講的無罪推定原則白話來說是什麼意思"),
    ("define_concept", "氣候科學講的聖嬰現象到底是怎麼一回事"),
    ("define_concept", "資訊安全常說的零信任架構是指哪種設計概念"),
    ("define_concept", "生物課學到的光合作用暗反應白話怎麼理解"),
    ("define_concept", "社會學說的同溫層效應到底代表什麼現象"),
    # direct_fact (LONG descriptive single-hop facts so length != multi_hop!)
    ("direct_fact", "全世界面積最大的內陸鹹水湖是哪一座"),
    ("direct_fact", "發明造紙術的中國東漢宦官叫什麼名字"),
    ("direct_fact", "台灣每年國慶日煙火與紀念日固定在幾月幾號舉行"),
    ("direct_fact", "蘇伊士運河全長大概是多少公里哪一年正式通航的"),
    ("direct_fact", "人體裡最長且最堅硬的一塊骨頭是哪一根"),
    ("direct_fact", "地殼裡含量比例最高的金屬元素是哪一種"),
    ("direct_fact", "台灣最北端的燈塔叫什麼名字位於新北市哪裡"),
    ("direct_fact", "莫札特一生總共創作了幾首編號交響曲"),
    ("direct_fact", "全世界海拔最低的陸地窪地叫什麼名字位於哪裡"),
    ("direct_fact", "發現萬有引力與三大運動定律的英國物理學家叫什麼名字"),
    ("direct_fact", "奧林匹克運動會每隔幾年舉辦一次夏季奧運"),
    ("direct_fact", "人體心臟總共有幾個腔室負責血液循環"),
    ("direct_fact", "台灣最長的一條河流叫什麼名字全長大概幾公里"),
    ("direct_fact", "全世界人口最多且面積排名第七的南亞國家是哪一個"),
    ("direct_fact", "首次提出日心說挑戰地心說的波蘭天文學家叫什麼名字"),
    ("direct_fact", "日本新幹線最早通車的東海道新幹線是哪一年啟用的"),
    ("direct_fact", "太陽系裡體積最大且自轉最快的行星是哪一顆"),
    ("direct_fact", "人體紅血球在血液中的平均壽命大概是幾天"),
    ("direct_fact", "全世界降雨量最高被稱為世界雨極的城鎮在哪個國家"),
    ("direct_fact", "完成環球航行證實地球是圓的葡萄牙航海家是誰"),
    # fact_check
    ("fact_check", "聽說吃菠菜配豆腐一定會得腎結石這是真的嗎"),
    ("fact_check", "網路傳言用微波爐加熱過的水澆花植物會死有這回事嗎"),
    ("fact_check", "長輩說吃醬油會讓受傷結痂的皮膚變黑留疤科學上對嗎"),
    ("fact_check", "聽說晚上剪指甲或吹口哨會招來厄運還是純屬迷信"),
    ("fact_check", "有人說每天喝黑咖啡會導致嚴重鈣質流失骨質疏鬆是真的嗎"),
    ("fact_check", "網傳手機電量低於20%電磁波會暴增一千倍是不是謠言"),
    ("fact_check", "聽說空腹吃香蕉會讓鎂離子過高傷心臟這有醫學根據嗎"),
    ("fact_check", "常聽到手指折出喀喀聲老了一定會得關節炎是真的假的"),
    ("fact_check", "聽說喝檸檬水可以把酸性體質調成鹼性體質這成立嗎"),
    ("fact_check", "網路上說冷凍過再解凍的肉反覆冰起來會產生劇毒嗎"),
    ("fact_check", "聽說關燈滑手機五分鐘就會立刻造成視網膜剝離是真的嗎"),
    ("fact_check", "長輩常講喝蜂蜜水可以快速解酒保護肝臟有沒有科學證據"),
    ("fact_check", "有人說拔一根白頭髮會長三根回來醫學上是真的嗎"),
    ("fact_check", "聽說吃隔夜葉菜類一定會亞硝酸鹽中毒致癌是真的嗎"),
    ("fact_check", "網傳鋁鍋煮菜會把鋁吃進腦袋導致失智症這有根據嗎"),
    # how_to
    ("how_to", "手機儲存空間紅字快爆滿了有哪些安全的快取垃圾可以刪"),
    ("how_to", "牛仔褲不小心染到紅酒漬還有辦法泡洗救回原狀嗎"),
    ("how_to", "白色帆布鞋沾到泥巴黃漬用什麼刷才不會發黃掉色"),
    ("how_to", "不沾鍋用久了底部積滿油垢有哪些安全不傷塗層的方法可以清"),
    ("how_to", "羊毛圍巾丟進洗衣機洗到縮水變形還有辦法拉回原本大小嗎"),
    ("how_to", "木地板被椅子刮出一條淺刮痕用什麼補才不會明顯"),
    ("how_to", "保溫杯裡面卡滿茶垢跟咖啡味要怎麼泡洗才能徹底除臭"),
    ("how_to", "冰箱門膠條發霉變黑用什麼擦才不會讓橡膠老化變硬"),
    ("how_to", "筆電風扇灰塵太多一直過熱降頻自己在家怎麼清比較安全"),
    ("how_to", "浴室水龍頭跟玻璃門卡滿白色水垢有哪些天然清潔方式"),
    ("how_to", "車子停在樹下滴到黏黏的樹膠鳥屎用什麼清才不會傷車漆"),
    ("how_to", "新買的鑄鐵鍋第一次開鍋養鍋要按照哪些步驟才不會生鏽"),
    ("how_to", "手機充電孔積灰塵接觸不良在家有辦法自己安全清理嗎"),
    ("how_to", "鍵盤不小心打翻含糖飲料按鍵黏住怎麼搶救才不會報銷"),
    ("how_to", "護照過期要自己線上預約換發需要準備哪些資料怎麼申請"),
    # list_enum
    ("list_enum", "中國三國時代最著名的魏蜀吳三大開國君主是哪三位"),
    ("list_enum", "唐宋八大家指的是中國古代哪八位散文大師"),
    ("list_enum", "營養學把人體必需的三大巨量營養素怎麼分類的"),
    ("list_enum", "世界五大洋跟七大洲分別包含哪些地理區域"),
    ("list_enum", "台灣四大溫泉跟三大林場通常是指哪幾個地方"),
    ("list_enum", "歐洲申根區裡最熱門的幾個旅遊國家有哪些"),
    ("list_enum", "古典音樂維也納三傑指的是哪三位作曲家"),
    ("list_enum", "常見的五大類血型系統或ABO血型怎麼分類的"),
    ("list_enum", "日本三大古都跟三大和牛分別指哪幾個名號"),
    ("list_enum", "國際奧運裡現代五項包含哪五種比賽項目"),
    ("list_enum", "世界四大古文明分別發源於哪四條大河流域"),
    ("list_enum", "美國科技股七巨頭通常是指哪七家上市公司"),
    ("list_enum", "中醫常說的五臟六腑具體包含哪些身體器官"),
    ("list_enum", "常見的四種雲端服務模式IaaS跟SaaS怎麼分類的"),
    ("list_enum", "台灣四大超商跟三大電信業者分別是哪幾家"),
    # multi_hop
    ("multi_hop", "提出演化論物種起源那位生物學家當年搭的考察船叫什麼名字"),
    ("multi_hop", "發現盤尼西林的英國科學家在哪一年獲得諾貝爾醫學獎"),
    ("multi_hop", "創辦亞馬遜的企業家另外成立的航太火箭公司叫什麼"),
    ("multi_hop", "執導全面啟動的導演是靠哪一部傳記電影拿到奧斯卡最佳導演"),
    ("multi_hop", "寫出百年孤寂的那位作家出生在南美洲哪個國家"),
    ("multi_hop", "台積電創辦人早年是在美國哪一間半導體大廠當副總裁"),
    ("multi_hop", "畫出星夜的荷蘭畫家生前最後定居過世的法國小鎮在哪"),
    ("multi_hop", "日本最高峰坐落於哪兩個縣的交界處"),
    ("multi_hop", "發明交流電系統的電機工程師出生在今天哪個歐洲國家"),
    ("multi_hop", "神隱少女的導演還創立了哪間舉世聞名的日本動畫工作室"),
    ("multi_hop", "澳洲首都所在的那個特區四周被哪一個州完全包圍"),
    ("multi_hop", "寫出三體的科幻作家是憑這本書拿到哪一項國際大獎"),
    ("multi_hop", "微軟共同創辦人從哪一間美國常春藤大學輟學創業"),
    ("multi_hop", "加拿大首都是位於哪一個省分官方使用哪兩種語言"),
    ("multi_hop", "寄生上流的導演之前還拍過哪一部改編自真實懸案的經典片"),
    # recent_news
    ("recent_news", "本週台灣氣象署有沒有發布冷氣團或大雨特報最新預報"),
    ("recent_news", "這陣子國際黃金價格跟美元匯率有沒有最新變動"),
    ("recent_news", "這禮拜輝達跟台積電財報公布後股價最新走勢如何"),
    ("recent_news", "近期台灣高鐵或台鐵票價有沒有傳出最新調整消息"),
    ("recent_news", "這個月國內汽柴油浮動油價最新一週是漲還是跌"),
    ("recent_news", "最近OpenAI跟Google這幾週有沒有釋出最新模型更新"),
    ("recent_news", "現在去韓國或日本入境電子通關最新規定有沒有改"),
    ("recent_news", "這陣子台灣新青安房貸審查標準有沒有最新政策變動"),
    ("recent_news", "本週MLB大谷翔平或NBA季後賽有沒有最新戰況消息"),
    ("recent_news", "近期聯準會利率會議對今年降息次數最新風向怎麼說"),
    ("recent_news", "這禮拜台灣流感或新冠疫情疾管署最新監測數據如何"),
    ("recent_news", "最近任天堂Switch 2發售日跟台灣定價有最新官方公告嗎"),
    ("recent_news", "這個月歐美海運運價跟航空貨運費率有沒有最新變化"),
    ("recent_news", "最近台灣夏季電價跟民生用電補助有沒有最新消息"),
    ("recent_news", "這陣子比特幣現貨ETF資金流入流出最新行情怎麼樣"),
]

# ---------------------------------------------------------------------------
# Hand-crafted realistic Evidence quadruples (Q, direct, supporting, noise, off_topic_sibling)
# Strictly disjoint from HARD_DEV and HARD_HELDOUT!
# ---------------------------------------------------------------------------
EVID_QUADS_V2 = [
    (
        "富士山海拔有多高？",
        "日本最高峰富士山主峰劍峰海拔高度為3,776.12公尺，是橫跨靜岡與山梨兩縣的活火山。",
        "這座聖山自古以來出現在葛飾北齋浮世繪等無數藝術作品中，並於2013年登錄為世界文化遺產。",
        "說到日本最具代表性的風景，相信大家腦中第一個浮現的畫面都讓人心曠神怡，今天就來聊聊！",
        "阿爾卑斯山脈最高峰白朗峰海拔約4,808公尺，位於法國與義大利邊界，是歐洲著名的登山勝地。",
    ),
    (
        "MacBook Air跟Windows輕薄筆電哪台續航比較好？",
        "多項實測顯示搭載Apple Silicon晶片的MacBook Air文書續航可達14至18小時，普遍優於同價位多數Windows輕薄筆電。",
        "兩款主流輕薄機型在台灣的入門售價皆落在新台幣三萬元上下，重量多控制在1.2公斤左右。",
        "感謝原PO超用心整理規格對比，看完直接選擇障礙發作，有沒有人兩台都用過可以分享？",
        "iPad Pro最新一代改採雙層串聯OLED螢幕，機身厚度僅5.1公釐並支援Apple Pencil Pro。",
    ),
    (
        "為什麼微波爐加熱食物這麼快？",
        "高頻電磁波會讓食物裡的水分子每秒震動數十億次，分子劇烈摩擦直接從內部產生熱能，不需靠外部慢慢導熱。",
        "使用該家電加熱帶殼雞蛋或完全密封的便當盒時，務必先開縫排氣以免蒸氣膨脹爆裂。",
        "其實廚房裡藏著很多每天都在用卻很少細想的科學小知識，今天就帶你一起來探索。",
        "電磁爐則是利用交變磁場在鐵質鍋底產生渦電流發熱，因此無法加熱純玻璃或陶瓷鍋具。",
    ),
    (
        "不鏽鋼鍋燒焦黑垢怎麼清掉？",
        "在鍋內加入淹過焦垢的清水與兩大匙小蘇打粉煮沸約十分鐘，熄火靜置放涼後用海綿輕刷即可輕鬆剝落。",
        "平時料理前先充分熱鍋再下冷油達成物理不沾，能大幅減少食材黏鍋與產生焦痕的機會。",
        "每次煮完飯看到黑黑的鍋底真的會讓人瞬間沒力，其實選對好工具做家事也能變得很輕鬆！",
        "鑄鐵鍋清潔後切記立刻擦乾並小火烘乾抹上一層薄油保養，否則極易受潮產生紅褐色鐵鏽。",
    ),
    (
        "什麼是確認偏誤？",
        "確認偏誤是一種認知偏差，指人們傾向主動尋找、解讀並記住符合自己既有信念的資訊，同時忽略或貶低相反證據。",
        "這個概念在1960年代由英國心理學家彼得·華生透過經典的數字序列實驗首次系統性命名。",
        "近年來資訊爆炸時代裡，了解人類大腦運作的小陷阱已經是現代人必備的基礎功課。",
        "沉沒成本謬誤是指人們因不願放棄已經投入且無法回收的時間或金錢，而繼續做出不理性的決策。",
    ),
    (
        "吃菠菜配豆腐真的會結石嗎？",
        "營養學證實菠菜中的草酸與豆腐的鈣質會在腸道內直接結合並隨糞便排出，反而降低草酸被腎臟吸收的機會，不會造成腎結石。",
        "將深綠色蔬菜先用滾水快速汆燙三十秒再拌炒，除了能去掉澀味也能讓色澤更翠綠爽口。",
        "你知道餐桌上大家天天吃的家常菜組合其實藏著驚人真相嗎？看完這篇絕對讓你意想不到！",
        "長期喝水量過少且攝取過高鈉分與動物性蛋白，才是造成尿液濃縮形成泌尿道結石的主因。",
    ),
    (
        "人體最長的骨頭是什麼？",
        "股骨（大腿骨）是人體最長也最堅固的骨骼，平均長度約佔成人身高的四分之一。",
        "日常多攝取鈣質與維生素D並進行適度負重運動，有助於維持全身骨密度預防骨質疏鬆。",
        "你知道自己身體裡支撐全身重量的最強英雄是誰嗎？答案可能跟你想的不太一樣！",
        "鐙骨位於中耳腔內，長度僅約三公釐，是人體骨骼系統中體積最小的一塊聽小骨。",
    ),
    (
        "航海家一號探測器哪一年發射？",
        "美國太空總署於1977年9月5日發射航海家一號，它是目前距離地球最遠的人造飛行器。",
        "這艘探測器攜帶了一張鍍金唱片，收錄了地球多種語言問候語與古典樂曲，目前已飛出太陽圈進入星際空間。",
        "每次仰望星空都覺得宇宙好浩瀚，人類探索太空的故事真的百看不厭，歡迎留言聊聊你的想法。",
        "新視野號探測器於2006年1月19日發射，並在2015年首度近距離飛掠冥王星傳回清晰表面影像。",
    ),
    (
        "中國古代四大發明是哪四項？",
        "中國古代四大發明通常指造紙術、指南針、火藥與活字印刷術，對世界文明交流影響深遠。",
        "這四項技術後來經由絲綢之路與海上貿易傳入阿拉伯世界與歐洲，間接促成大航海時代與知識普及。",
        "歷史課本背過的名詞長大後還記得幾個呢？今天我們就來複習一下超有趣的文化小故事。",
        "中國古典四大名著分別為三國演義、水滸傳、西遊記與紅樓夢，代表明清長篇章回小說的高峰。",
    ),
    (
        "為什麼冬天脫毛衣會被靜電電到？",
        "冬季空氣乾燥使水分導電能力下降，毛衣與皮膚摩擦累積的電荷無法順利散失，接觸金屬瞬間放電就會產生刺痛與火花。",
        "平常洗滌針織衣物時適量使用衣物柔軟精並在室內保持適當濕度，能讓穿著觸感更服貼舒適。",
        "一到寒流來襲開車門跟穿衣服都要提心吊膽，難道沒有方法能跟這種小煩惱說掰掰嗎？",
        "雷雨雲內部冰晶與水滴劇烈碰撞分離正負電荷，當電位差擊穿空氣絕緣時便會形成高壓閃電。",
    ),
    (
        "蘇伊士運河全長多長？",
        "連接地中海與紅海的蘇伊士運河全長約193.3公里，於1869年正式通航大幅縮短歐亞航程。",
        "這條人工水道沒有設置船閘，每年承載全球超過一成的海運貿易量，是埃及最重要的外匯來源之一。",
        "國際航運路線瞬息萬變，看懂全球關鍵水道已經是關心財經新聞的朋友必備的常識。",
        "基爾運河位於德國北部，全長約98公里，連接北海與波羅的海，避免船隻繞行丹麥日德蘭半島。",
    ),
    (
        "關燈滑手機真的會立刻視網膜剝離嗎？",
        "眼科醫師澄清關燈看手機並不會直接導致視網膜剝離，但瞳孔放大加上近距離高亮度刺激容易誘發眼睛疲勞、乾眼與急性青光眼。",
        "睡前滑手機時建議開啟室內柔和夜燈並調降螢幕亮度，同時遵守用眼三十分鐘休息十分鐘的原則。",
        "現代人睡前滑手機根本戒不掉，快把這篇文章轉傳給你身邊那個每天熬夜追劇的朋友吧！",
        "高度近視超過六百度與眼球曾受外力撞擊，才是臨床上引發視網膜裂孔與剝離最常見的高危險因子。",
    ),
    (
        "什麼是沉沒成本？",
        "沉沒成本是指已經付出且無論未來如何選擇都無法收回的時間、金錢或心力，理性決策時不應再受其左右。",
        "這個經濟學觀念常被應用在企業專案停損、投資紀律以及日常生活中的斷捨離判斷上。",
        "人生處處充滿選擇題，今天小編就要來分享一個讓你瞬間清醒的理財思維小故事！",
        "機會成本是指為了選擇某一方案而必須放棄的其他最佳替代方案所帶來的潛在最大價值。",
    ),
    (
        "保溫杯裡面的茶垢怎麼去掉？",
        "在杯內注入溫熱水並加入一匙過碳酸鈉浸泡約三十分鐘，待氧化氣泡將茶垢浮起後以清水沖洗乾淨即可恢復光亮。",
        "平時裝完拿鐵或濃茶後盡快沖洗並倒扣晾乾，可避免色素與蛋白質殘留在矽膠密封圈內產生異味。",
        "每天上班都離不開手搖跟熱茶，一個好用的杯子真的能大大提升整天的幸福感！",
        "不鏽鋼熱水壺底部累積的白色硬塊屬於碳酸鈣水垢，使用食品級檸檬酸煮沸浸泡即可溶解清除。",
    ),
    (
        "日本三大古都是哪三個城市？",
        "日本傳統所稱的三大古都為京都、奈良與鎌倉，分別見證了平安時代、奈良時代與武家幕府的歷史文化。",
        "這三座城市至今仍保留大量木造佛寺、神社與傳統町家建築，每年春秋兩季吸引大批國際旅客造訪。",
        "去日本玩了這麼多次，你收集完這些充滿歷史韻味的必去城市了嗎？快來留言分享！",
        "日本三大名城一般指姬路城、熊本城與松本城（或名古屋城），以宏偉的天守閣與防禦石垣聞名。",
    ),
    (
        "太陽系裡哪顆行星自轉最快？",
        "木星是太陽系自轉速度最快的行星，赤道自轉一圈僅需約9小時55分鐘。",
        "由於這顆氣態巨行星自轉極快，強大的離心力使它的赤道明顯向外鼓起，並驅動表面壯觀的雲帶與大紅斑風暴。",
        "天文學的世界總是充滿驚奇，每次讀到太陽系的冷知識都讓人大開眼界！",
        "金星則是太陽系自轉最慢的行星，自轉一圈需要243個地球日，甚至比它繞太陽公轉一圈還要久。",
    ),
    (
        "吃隔夜菜真的會亞硝酸鹽中毒嗎？",
        "食安檢測指出只要妥善冷藏保存並在兩天內充分加熱，隔夜蔬菜的亞硝酸鹽含量遠低於安全上限，正常食用並不會中毒致癌。",
        "烹調後趁熱分裝並盡速降溫放入四度以下冰箱，比放涼好幾個小時才冰更能抑制細菌繁殖。",
        "帶便當上班省錢又方便，但網路上的說法眾說紛紜到底該信誰？趕快看下去！",
        "醃漬時間不足數天的半發酵鹹菜與來路不明的工業亞硝酸鈉誤食，才是臨床急性亞硝酸鹽中毒的常見原因。",
    ),
    (
        "白襯衫領口發黃怎麼洗才白？",
        "先在泛黃領口塗抹少量洗碗精或酵素洗衣精靜置十分鐘分解皮脂，再搭配攝氏四十度溫水與氧系漂白粉浸泡後刷洗即可去黃。",
        "平常穿完襯衫當天就清洗並避免高溫烘乾未洗淨的汗漬，能防止油脂氧化深入纖維變黃。",
        "衣櫃裡總有幾件超愛穿卻領口黃掉的衣服，丟掉又覺得好可惜真的超困擾！",
        "衣服沾到原子筆油墨時，建議用藥用酒精輕拍吸出墨水，切忌直接用熱水浸泡以免色素固色。",
    ),
    (
        "為什麼高山上煮泡麵水開了麵還是不熟？",
        "高海拔地區大氣壓力較低，水的沸點會隨氣壓下降跌破攝氏100度（約85至90度），水溫不足導致澱粉糊化變慢難以煮透。",
        "登山露營時攜帶附蓋鍋具並選用快煮拉麵或乾燥飯，可以大幅節省高山瓦斯燃料與烹煮時間。",
        "爬山累了一整天能在山頂喝到一碗熱湯簡直是人間美味，你有在山上煮過泡麵的經驗嗎？",
        "在海平面一大氣壓下純水的沸點精確為攝氏100度，而壓力鍋則是藉由提高內部氣壓使沸點升至約120度。",
    ),
    (
        "什麼是本益比？",
        "本益比（P/E Ratio）是股價除以每股盈餘的倍數，用來衡量投資人願意為公司每一元獲利付出多少價格及大概幾年回本。",
        "分析這項估值指標時通常會與同產業平均水準及企業未來成長率一起對照，單看絕對數字容易失真。",
        "剛踏入股市的新手看到滿螢幕的財務名詞總是頭昏眼花，今天就帶你輕鬆打好基本功！",
        "股價淨值比（P/B Ratio）則是股價除以每股淨值，常用於評估金融股或景氣循環股的資產折溢價程度。",
    ),
]

# ---------------------------------------------------------------------------
# Hand-crafted realistic Stance triples (label, Q, S1, S2)
# Covering deep paraphrases, cross-unit numbers, Q-number conflicts,
# conditional caveats, A-vs-B parallel complements, and standalone conflicts!
# Strictly disjoint from HARD_DEV and HARD_HELDOUT!
# ---------------------------------------------------------------------------
STANCE_TRIPLES_V2 = [
    # --- AGREE (deep paraphrase / zero literal overlap / cross-unit / CN numerals) ---
    ("agree", "富士山海拔多高？",
     "日本國土地理院測量富士山最高點劍峰海拔為3,776公尺。",
     "地理百科記載富士山主峰標高約3.78公里，高居全日本第一。"),
    ("agree", "地球表面海洋佔多少比例？",
     "衛星測繪顯示地球表面有約71%被海洋覆蓋，陸地僅佔29%。",
     "海洋科學指出這顆藍色星球將近七成都是海水，陸地面積大約三成左右。"),
    ("agree", "太陽系有幾大行星？",
     "國際天文聯合會認定太陽系目前共有八大行星，冥王星已歸類為矮行星。",
     "天文教材明確寫出太陽系的行星總數為8顆，冥王星不在行星之列。"),
    ("agree", "蘇伊士運河全長多長？",
     "埃及運河管理局資料顯示蘇伊士運河總長約193公里，連接紅海與地中海。",
     "航運百科記載這條關鍵人工水道全長大約一百九十餘公里，大幅縮短歐亞航程。"),
    ("agree", "吃隔夜菜會亞硝酸鹽中毒嗎？",
     "食安實驗證實妥善冷藏並在兩天內吃完的隔夜菜，亞硝酸鹽含量極低並不會造成中毒。",
     "營養師闢謠表示只要及時冰存且充分覆熱，日常帶隔夜便當完全安全無毒，無須恐慌。"),
    ("agree", "吃菠菜配豆腐會得腎結石嗎？",
     "臨床營養學指出菠菜草酸與豆腐的鈣會在腸道先結合排出，並不能造成腎結石反而更安全。",
     "醫師澄清兩者同吃會在消化道內形成不溶物直接代謝掉，沒有證據會增加泌尿道結石風險。"),
    ("agree", "微波爐加熱食物會破壞全部營養嗎？",
     "食品科學實測發現微波加熱時間短且不需大量泡水，反而比傳統水煮保留更多維生素C。",
     "營養研究說明快速短時微波烹調對水溶性營養素流失較少，營養保存率往往優於長時間燉煮。"),
    ("agree", "關燈滑手機會傷眼嗎？",
     "眼科醫師提醒摸黑近距離看高亮度螢幕容易誘發乾眼、視覺疲勞並增加急性青光眼風險。",
     "視力保健研究指出全暗環境下瞳孔擴張盯著亮光手機，確實容易引起眼壓波動與眼睛不適。"),
    ("agree", "不鏽鋼鍋燒焦怎麼刷？",
     "清潔達人建議加水與小蘇打粉煮滾浸泡，軟化焦黑積碳後用海綿即可輕鬆刷除不傷鍋面。",
     "居家家事指南說明將小蘇打溶液加熱靜置能有效分解焦垢，比硬刮更能無損恢復鍋底光亮。"),
    ("agree", "什麼是確認偏誤？",
     "心理學定義確認偏誤是人類偏好搜尋與相信支持自身立場的資訊，而下意識排斥反面證據。",
     "認知科學指出人們往往只看想看的論點來強化既有成見，對打臉事實選擇視而不見。"),
    ("agree", "除濕機開一整天會很耗電嗎？",
     "台電實測指出一級能效除濕機功率約150至250瓦，連續運作十小時電費通常僅需幾元相當省電。",
     "家電耗電測試證實選購變頻或一級節能除濕機長時間開機耗電量很低，電費負擔其實不大。"),
    ("agree", "運動一定要流汗才算燃脂嗎？",
     "運動生理學說明排汗只是散熱調節體溫，脂肪氧化取決於熱量消耗與心率，不流汗一樣能減脂。",
     "健身教練澄清汗水多寡和消耗脂肪量無關，在冷氣房做足強度訓練就算幾乎沒流汗同樣有效燃脂。"),
    ("agree", "木星自轉一圈要多久？",
     "天文觀測測得木星自轉週期約為9.9小時，是太陽系轉得最快的行星。",
     "太空百科資料指出木星自轉一圈大約十小時不到，居八大行星之冠。"),
    ("agree", "手指折出喀喀聲會得關節炎嗎？",
     "骨科醫學研究證實折手指的聲響來自關節液氣泡破裂，並不會導致退化性關節炎。",
     "醫師闢謠說明把關節扳響與關節炎無關，這只是滑液腔減壓產生的物理現象。"),
    ("agree", "定期定額投資0050適合新手嗎？",
     "理財專家普遍認為每月固定金額扣款市值型ETF能分散進場時點風險，非常推薦給上班族新手。",
     "投資教學指出採用定期定額長期累積台灣五十等大盤指數，能省去擇時煩惱確實適合初學者。"),
    ("agree", "藍鯨體重有多重？",
     "海洋生物學紀錄成年藍鯨體重可達150公噸以上，是地球史上最龐大的動物。",
     "動物百科寫道這種巨型鬚鯨重達一百五十噸左右，體型遠超古代恐龍。"),
    ("agree", "日本三大古都是哪裡？",
     "歷史文化界慣稱京都、奈良與鎌倉為日本三大古都。",
     "旅遊與文史資料同樣將奈良、京都及鎌倉並列為日本最具代表性的三座古都。"),
    ("agree", "切洋蔥為什麼會流淚？",
     "切開細胞會釋放蒜胺酸酶將硫化物轉成揮發性催淚氣體，飄進眼睛接觸水分形成微酸刺激淚腺。",
     "食品化學解釋洋蔥受刀切破壞後生成具刺激性的含硫揮發物，遇眼球淚液會引發刺痛與流淚反應。"),

    # --- COMPLEMENT (conditional caveats with 但若/如果, precautions with 切記不要, A-vs-B parallel pros/cons!) ---
    ("complement", "喝黑咖啡對身體好嗎？",
     "多項流行病學研究指出適量飲用無糖黑咖啡有助提神並與降低心血管死亡風險相關。",
     "但若本身有嚴重胃潰瘍、失眠或懷孕族群，建議將每日咖啡因攝取量嚴格減半並避免空腹喝。"),
    ("complement", "不鏽鋼鍋燒焦怎麼清理？",
     "加入清水與小蘇打粉小火煮沸十分鐘放涼，能讓焦黑油垢自然剝落。",
     "清洗時切記不要趁熱直接沖冷水或用鋼刷猛刮，否則容易造成鍋底變形與刮痕。"),
    ("complement", "MacBook Air跟Windows筆電怎麼選？",
     "MacBook Air在電池續航、靜音表現與觸控板手感上相當出色，適合行動辦公。",
     "Windows輕薄筆電則是介面相容性廣且同價位硬體擴充性佳，但高負載時風扇聲通常較明顯。"),
    ("complement", "0050跟0056長期存股怎麼挑？",
     "0050追蹤台灣前五十大企業市值成長，長期總報酬與資本利得潛力較具優勢。",
     "0056主打高股息現金流配息穩定，但填息速度與成長爆發力相對不如市值型ETF。"),
    ("complement", "吃隔夜菜安全嗎？",
     "只要在烹煮後兩小時內冷藏保存並徹底覆熱，隔夜菜並不會造成亞硝酸鹽中毒。",
     "不過如果是海鮮貝類或半熟蛋等高風險食材，建議當餐食用完畢切勿隔夜反覆加熱。"),
    ("complement", "跑步減肥有效嗎？",
     "規律慢跑能穩定提升有氧耐力與每日總熱量消耗，確實有助於體脂下降。",
     "除此之外搭配每週兩次肌力訓練與蛋白質飲食控制，能避免減重過程中流失肌肉量。"),
    ("complement", "保溫杯茶垢怎麼洗？",
     "使用溫水配過碳酸鈉浸泡半小時能輕鬆分解頑固茶漬與咖啡色素。",
     "平時蓋子上的矽膠墊圈也要記得定期拆下來刷洗晾乾，才不會藏汙納垢發霉。"),
    ("complement", "泡溫泉對健康有幫助嗎？",
     "適度浸泡溫熱泉水能促進末梢血液循環並幫助緊繃肌肉放鬆紓壓。",
     "但若患有未控制的高血壓、心血管疾病或剛飲酒完畢，切記不要貿然下水以免發生暈眩危險。"),
    ("complement", "去首爾還是釜山自由行比較好玩？",
     "首爾逛街購物、流行咖啡廳與交通地鐵密度極高，適合喜歡都會時尚的旅人。",
     "釜山擁有海雲台海岸線與平價海鮮市場步調悠閒，但景點間移動車程比首爾稍長一些。"),
    ("complement", "白襯衫發黃怎麼漂白？",
     "以酵素洗衣精預先刷洗領口再泡溫水氧系漂白粉，能有效分解汗漬油脂。",
     "清洗時切記不要對含聚酯或花色拼接衣物直接使用氯系漂白水，以免纖維脆化褪色。"),
    ("complement", "吃魚油保健品有什麼好處？",
     "魚油富含Omega-3脂肪酸EPA與DHA，有助於調節血脂與維持日常循環健康。",
     "若是正在服用抗凝血藥物或即將接受手術的患者，補充前務必先諮詢主治醫師評估劑量。"),
    ("complement", "OLED跟Mini LED電視怎麼選？",
     "OLED每個像素獨立發光，暗部呈現純黑無光暈且視角極廣，看電影對比度驚豔。",
     "Mini LED電視在全螢幕峰值亮度與抗烙印壽命上更具優勢，適合採光極亮的客廳環境。"),
    ("complement", "富士山海拔有多高？",
     "富士山主峰海拔3,776公尺，是日本第一高峰與著名層狀火山。",
     "另一方面每年僅在七月至九月上旬開放一般登山步道，其餘季節積雪封山風險極高。"),
    ("complement", "關燈滑手機會傷眼嗎？",
     "全暗環境近距離看螢幕容易造成睫狀肌痙攣與眼睛乾澀疲勞。",
     "平時把手機調成自動亮度並開啟護眼暖色模式，同時在床頭留一盞微弱小夜燈能減輕不適。"),
    ("complement", "定期醫療險跟儲蓄險差別在哪？",
     "定期實支實付能以較低保費轉嫁高額自費手術與住院雜費風險。",
     "儲蓄險著重強迫存錢與滿期保本增值，但早期解約會面臨本金損失且缺乏高額醫療保障。"),
    ("complement", "微波爐加熱安全嗎？",
     "微波屬於非游離輻射，只讓水分子震動生熱，並不會在食物中殘留任何放射性物質。",
     "加熱湯品或飲水時切記不要裝太滿並放根木筷，以避免液體過熱突沸噴濺燙傷。"),

    # --- CONFLICT (standalone opposite verdicts, reviews, advice, Q-number filtered numeric clashes!) ---
    ("conflict", "燙傷塗牙膏有幫助嗎？",
     "皮膚科醫師強調燙傷塗牙膏毫無療效，反而會鎖住熱度、刺激傷口並大幅提高細菌感染風險。",
     "民間偏方宣稱輕微燙傷馬上敷薄荷牙膏確實有效，涼涼的能快速消炎止痛防止起水泡。"),
    ("conflict", "麵包買回來要放冷藏室保鮮嗎？",
     "烘焙師傅建議不要放冷藏，零到四度會加速澱粉老化回生讓麵包變得又乾又硬失去風味。",
     "另有生活達人實測指出直接放冰箱冷藏室保存確實有效防發霉，比室溫更能延長口感與新鮮度。"),
    ("conflict", "iPhone 16電池續航表現如何？",
     "科技媒體實測稱讚iPhone 16能效控制優秀、日常滑社群一整天電力充裕，相當推薦購買。",
     "部分重度用戶批評iPhone 16電池掉電偏快、外出不帶行動電源很不安心，其實不推薦升級。"),
    ("conflict", "Switch 2官方定價是多少美元？",
     "官方發表會公布Switch 2標準版建議售價為449美元。",
     "一篇過時爆料報導寫稱Switch 2標準版首發定價只有299美元。"),
    ("conflict", "喝檸檬水能改變酸性體質嗎？",
     "醫學專家闢謠指出人體血液酸鹼值由腎臟與肺部嚴格恆定，喝檸檬水完全無效且並不會改變體質。",
     "養生文章宣稱每天早起喝溫檸檬水確實有效中和酸性體質，能明顯改善疲勞預防癌症。"),
    ("conflict", "魚刺卡喉嚨吞大口白飯有用嗎？",
     "耳鼻喉科醫師警告吞飯毫無幫助且極危險，容易把魚刺硬推刺穿食道甚至傷及主動脈。",
     "長輩流傳的居家偏方認為趕快吞一大口白飯或饅頭確實可以順利把細魚刺一起帶進胃裡。"),
    ("conflict", "吃膠原蛋白粉能直接補進臉部皮膚嗎？",
     "營養師說明吃下肚的膠原蛋白會先被消化分解成一般胺基酸，並不能直接補進臉皮，效果有限。",
     "廣告心得宣稱每天一匙膠原蛋白粉確實有效直達真皮層，兩週就能讓皮膚明顯澎潤回春。"),
    ("conflict", "MacBook Air M4重量是多少公斤？",
     "蘋果官網規格表載明13吋MacBook Air M4機身重量精確為1.24公斤。",
     "某網拍賣場規格誤標13吋MacBook Air M4重量高達2.15公斤。"),
    ("conflict", "鋁鍋煮菜會導致阿茲海默症嗎？",
     "阿茲海默症協會與多項大型研究證實日常使用鋁鍋安全無毒，並不會引發失智症。",
     "網路警世文聲稱長期用鋁鍋加熱溶出的鋁離子有毒，會堆積大腦確實會導致阿茲海默症。"),
    ("conflict", "戴藍光眼鏡能預防近視加深嗎？",
     "考科藍系統性回顧顯示抗藍光鏡片對減緩眼疲勞與預防近視度數增加沒有明顯幫助，不建議花冤枉錢。",
     "眼鏡品牌宣傳指出日常配戴濾藍光鏡片確實有效保護視網膜，能明顯改善酸澀並推薦上班族必備。"),
    ("conflict", "AirPods Pro 3配戴感舒服嗎？",
     "開箱評測大讚這款入耳耳機耳塞柔軟貼合、配戴數小時依然相當舒適推薦。",
     "多名實測網友抱怨它的入耳壓迫感重、戴半小時耳朵就痛很不舒服，其實不推薦。"),
    ("conflict", "發燒蓋厚棉被逼出汗會退燒嗎？",
     "小兒科醫師澄清發燒捂厚被悶汗完全無效，反而阻礙散熱容易導致體溫飆升甚至熱痙攣。",
     "傳統偏方說法認為感冒發燒時多蓋兩層棉被把汗逼出來確實有效，流完汗馬上就會退燒。"),
    ("conflict", "台北101大樓有幾層樓？",
     "建築官方資料顯示台北101地上樓層精確為101層，地下為5層。",
     "一份錯誤旅遊簡介將台北101的地上樓層數寫成只有78層。"),
    ("conflict", "空腹喝牛奶會傷胃嗎？",
     "腸胃科醫師表示健康無乳糖不耐症的人空腹喝牛奶相當安全，並不會傷害胃黏膜。",
     "養生傳言聲稱空腹喝牛奶蛋白質會直接浪費且嚴重刺激胃酸，對胃部有害不建議空腹飲用。"),
    ("conflict", "生酮飲食適合每個人長期減肥嗎？",
     "部分健身網紅大力推薦生酮飲食能快速燃脂瘦身，宣稱對所有人都有幫助且值得長期執行。",
     "臨床營養師警告極端低碳高脂飲食容易造成血脂異常與腎臟負擔，並不適合所有人長期採用。"),
    ("conflict", "睡前喝一小杯紅酒有助深層睡眠嗎？",
     "睡眠醫學證實酒精雖會讓人較快入睡，但代謝過程會嚴重破壞後半夜深層睡眠品質，其實不推薦睡前飲酒。",
     "生活專欄宣稱睡前微醺喝杯紅酒確實有效放鬆神經，能明顯改善失眠讓你一覺熟睡到天亮。"),
]


def build_strategy_v2(kb_entries, v1_dir, rng):
    """Build V2 strategy_train.tsv while keeping V1 dev/heldout frozen & verified 0-overlap."""
    MODES = [
        "calc_compare", "compare_choice", "deep_why", "define_concept", "direct_fact",
        "fact_check", "how_to", "list_enum", "multi_hop", "recent_news",
    ]
    mi = {m: i for i, m in enumerate(MODES)}

    # Load frozen dev, heldout, and HARD_DEV / HARD_HELDOUT blocklists
    blocked = set()
    for path in [os.path.join(v1_dir, "strategy_dev.tsv"), os.path.join(v1_dir, "strategy_heldout.tsv")]:
        for line in open(path, encoding="utf-8"):
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 2:
                blocked.add(norm_text(parts[1]))
    for lst in (nr.STRATEGY_HARD_DEV, nr.STRATEGY_HARD_HELDOUT):
        for _, q in lst:
            blocked.add(norm_text(q))

    # Start with V1 strategy_train.tsv base
    pools = {m: [] for m in MODES}
    for line in open(os.path.join(v1_dir, "strategy_train.tsv"), encoding="utf-8"):
        parts = line.rstrip("\n").split("\t")
        if len(parts) == 2 and norm_text(parts[1]) not in blocked:
            pools[parts[0]].append(parts[1])

    def add(mode, q, weight=1):
        if norm_text(q) in blocked:
            return
        for _ in range(weight):
            pools[mode].append(q)

    # 1) Add hand-crafted natural training questions (weighted so authentic colloquial style is strong!)
    for mode, q in nr.STRATEGY_TRAIN_EXTRA:
        add(mode, q, weight=8)
    for mode, q in STRAT_NATURAL_V2:
        add(mode, q, weight=8)

    # 2) Targeted high-diversity templates strictly on TRAIN split entities!
    train_kb = [e for e in kb_entries if e["split"] == "train"]
    train_tech = [x for x in gen_v1.OPEN_ENTITIES["tech"] if gen_v1.split_bucket(x) == "train"]
    train_places = [x for x in gen_v1.OPEN_ENTITIES["places"] if gen_v1.split_bucket(x) == "train"]
    train_fin = [x for x in gen_v1.OPEN_ENTITIES["finance"] if gen_v1.split_bucket(x) == "train"]
    train_orgs = [x for x in gen_v1.OPEN_ENTITIES["orgs_people"] if gen_v1.split_bucket(x) == "train"]

    # Fix A: LONG descriptive single-hop direct_fact (destroys "long + 的 -> multi_hop" shortcut!)
    LONG_DF_TEMPLATES = [
        "全世界規模最大最知名的{e}是在哪一年正式啟用的",
        "歷史上最早提出或發明{e}的那位專家叫什麼名字",
        "關於{e}目前官方公認的精確數字或尺寸是多少",
        "位於當地最具代表性的{e}確切地址在哪一個城市或地區",
        "{e}一生或歷史上總共累積了多少件主要紀錄或作品",
        "課本上記載的{e}是在西元哪一年的幾月幾號發生的",
        "在相關領域裡比例最高排名第一的{e}叫什麼名稱",
        "{e}全長大概是多少公里當年是在哪一年通車或完工的",
        "目前世界紀錄保持者當中關於{e}的最高數值是多少",
        "這項著名的{e}目前正版真跡或總部坐落在哪一個國家",
    ]
    for e in train_kb[:160]:
        n = e["name"]
        for tmpl in rng.sample(LONG_DF_TEMPLATES, 4):
            add("direct_fact", tmpl.format(e=n), weight=2)
    for x in train_orgs + train_places + train_tech:
        for tmpl in rng.sample(LONG_DF_TEMPLATES, 3):
            add("direct_fact", tmpl.format(e=x), weight=2)

    # Fix B: SHORT multi_hop (destroys length cue!) + richer 2-hop phrasing
    for root, rel, bridge, h2a, _, h2b, _ in gen_v1.OPEN_ENTITIES["multihop_bridges"]:
        if gen_v1.split_bucket(root) != "train":
            continue
        for q in [
            f"{root}{rel}哪裡人", f"{root}{rel}幾歲", f"{root}{rel}讀哪間學校",
            f"做出{root}的那位{rel}{h2a}", f"打造{root}的關鍵人物{h2b}",
            f"負責{root}的{rel}一共拿過幾次大獎", f"創造{root}的{rel}後來去哪了",
        ]:
            add("multi_hop", q, weight=3)

    # Fix C: Natural deep_why without leading "為什麼" ("原理是什麼", "怎麼造成的", "為啥", "物理作用", "背後的道理")
    for e in train_kb:
        n = e["name"]
        fkeys = [k for k, _ in e["fields"]]
        if any(k.startswith("因:") for k in fkeys):
            for k, _ in e["fields"]:
                if k.startswith("因:"):
                    sub = k[2:].split("/")[0].strip()
                    for q in [
                        f"為啥{n}常常會{sub}",
                        f"{n}突然{sub}到底是怎麼造成的",
                        f"{n}會{sub}背後的物理或科學道理是什麼",
                        f"{n}出現{sub}這種現象原理是什麼",
                        f"好奇{n}之所以會{sub}是身體或自然界哪裡在作用",
                    ]:
                        add("deep_why", q, weight=2)
    for x in train_tech + train_places:
        add("deep_why", f"為啥{x}在設計上要這樣做背後有什麼科學作用", weight=2)
        add("deep_why", f"{x}出現這種特點到底是怎麼形成的道理是什麼", weight=2)

    # Fix D: Natural define_concept ("到底代表什麼現象", "到底是怎麼一回事", "白話怎麼理解", "是指哪種現象")
    for e in train_kb:
        if any(k == "簡介" for k, _ in e["fields"]):
            n = e["name"]
            for q in [
                f"新聞常說的{n}到底代表什麼現象",
                f"大家常提的{n}到底是怎麼一回事",
                f"專業領域講的{n}用白話怎麼理解",
                f"課本上提到的{n}是指哪種概念或現象",
                f"{n}這個專有名詞白話來說到底在講什麼",
            ]:
                add("define_concept", q, weight=2)
    for x in train_tech + train_fin:
        for q in [
            f"新聞一直在報的{x}到底代表什麼現象",
            f"圈內常說的{x}到底是怎麼一回事",
            f"專家講的{x}用白話怎麼理解比較容易懂",
            f"{x}在專業領域上是指哪種機制或現象",
        ]:
            add("define_concept", q, weight=2)

    # Fix E: Natural list_enum ("三大/四大/五大/六大...是哪幾位/怎麼分類")
    for e in train_kb:
        if e["file"] == "lists.txt" or any(k == "項目" for k, _ in e["fields"]):
            n = e["name"]
            for q in [
                f"歷史上最著名的{n}分別是哪幾位或哪幾個",
                f"常見的{n}專業上通常是怎麼分類的",
                f"公認的{n}指的是哪幾個代表人物或項目",
                f"大家常說的{n}完整名單怎麼劃分",
            ]:
                add("list_enum", q, weight=3)

    # Fix F: Natural recent_news with "本週/這禮拜/這陣子/近期 + 有沒有 + 最新..."
    for x in train_tech + train_fin + train_places + train_orgs:
        for q in [
            f"本週關於{x}有沒有發布什麼最新預報或公告",
            f"這陣子{x}的價格或費率有沒有最新變動",
            f"這禮拜{x}有沒有傳出什麼最新消息或進度",
            f"近期{x}最新政策或行情有沒有任何調整",
        ]:
            add("recent_news", q, weight=2)

    # Fix G: Natural how_to with "有哪些安全的...可以刪/清", "還有辦法...嗎", "用什麼擦才不會..."
    for e in train_kb:
        if e["file"] == "howto.txt" or any(k in ("步驟", "做法", "方法") for k, _ in e["fields"]):
            n = e["name"]
            for q in [
                f"遇到{n}還有辦法救回原本的狀態嗎",
                f"處理{n}有哪些安全有效的方法可以試",
                f"碰到{n}用什麼擦洗或工具才不會越弄越糟",
                f"{n}快撐不住了有哪些安全的步驟可以先處理",
            ]:
                add("how_to", q, weight=2)

    # Fix H: Natural compare_choice with "各有哪些優點", "買A跟B哪個先買划算"
    for lst in (train_tech, train_places, train_fin):
        for i in range(0, len(lst) - 1, 2):
            a, b = lst[i], lst[i + 1]
            for q in [
                f"預算有限買{a}跟{b}哪個先買比較划算",
                f"選擇{a}還是{b}體驗跟CP值各有哪些優點",
                f"{a}跟{b}各自有哪些優缺點比較適合一般人",
            ]:
                add("compare_choice", q, weight=2)

    # Fix I: Natural calc_compare with "落差大概幾...", "誰多出多少"
    for a, b, adj, attr, va, vb, unit in gen_v1.OPEN_ENTITIES["measures"]:
        if gen_v1.split_bucket(a) != "train":
            continue
        for q in [
            f"{a}跟{b}{attr}落差大概幾{unit}",
            f"{a}跟{b}比起來{attr}相差幾倍或多少{unit}",
            f"換算一下{a}和{b}的{attr}差距大概多大",
        ]:
            add("calc_compare", q, weight=4)

    # Sample balanced 3,500 per class = 35,000 train examples
    rows = []
    for mode in MODES:
        pool = pools[mode]
        rng.shuffle(pool)
        out_m = []
        idx = 0
        while len(out_m) < 3500:
            base = pool[idx % len(pool)]
            idx += 1
            if idx > len(pool):
                q = rng.choice(gen_v1.PRE) + base + rng.choice(gen_v1.SUF)
            else:
                q = base
            if norm_text(q) not in blocked:
                out_m.append((mode, q))
        rows.extend(out_m)
    rng.shuffle(rows)
    return rows


def build_evidence_v2(kb_entries, v1_dir, rng):
    """Build V2 evidence_train.tsv with heavy hard sibling-entity off_topic, rich anaphora/synonym supporting, subtle non-keyword fluff, and paraphrased direct answers."""
    blocked = set()
    for path in [os.path.join(v1_dir, "evidence_dev.tsv"), os.path.join(v1_dir, "evidence_heldout.tsv")]:
        for line in open(path, encoding="utf-8"):
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 3:
                blocked.add((norm_text(parts[1]), norm_text(parts[2])))
    for lst in (nr.EVIDENCE_HARD_DEV, nr.EVIDENCE_HARD_HELDOUT):
        for _, q, s in lst:
            blocked.add((norm_text(q), norm_text(s)))

    cls_pools = {"direct_answer": [], "supporting": [], "noise_fluff": [], "off_topic": []}

    def add(lab, q, s, weight=1):
        if (norm_text(q), norm_text(s)) in blocked:
            return
        for _ in range(weight):
            cls_pools[lab].append((q, s))

    # Load clean V1 train rows first (subsample slightly so V2 hard examples have strong share!)
    v1_by_cls = {k: [] for k in cls_pools}
    for line in open(os.path.join(v1_dir, "evidence_train.tsv"), encoding="utf-8"):
        parts = line.rstrip("\n").split("\t")
        if len(parts) == 3 and (norm_text(parts[1]), norm_text(parts[2])) not in blocked:
            v1_by_cls[parts[0]].append((parts[1], parts[2]))
    for lab, lst in v1_by_cls.items():
        rng.shuffle(lst)
        # Keep 55% from V1 base, 45% from rich V2 targeted generators!
        for q, s in lst[:6500]:
            cls_pools[lab].append((q, s))

    # 1) Add hand-crafted realistic quadruples (high weight, with mild Q variations!)
    Q_WRAPS = ["", "請問", "想問一下", "幫我查"]
    for q, s_dir, s_sup, s_noi, s_off in EVID_QUADS_V2:
        for w in Q_WRAPS:
            qw = w + q
            add("direct_answer", qw, s_dir, weight=18)
            add("supporting", qw, s_sup, weight=18)
            add("noise_fluff", qw, s_noi, weight=18)
            add("off_topic", qw, s_off, weight=18)

    # 2) MASSIVE Hard Same-Domain Sibling-Entity Off-Topic Traps (on TRAIN entities!)
    train_measures = [m for m in gen_v1.OPEN_ENTITIES["measures"] if gen_v1.split_bucket(m[0]) == "train"]
    for a, b, adj, attr, va, vb, unit in train_measures:
        q = f"{a}的{attr}有多{adj}？"
        q2 = f"{a}{attr}是多少{unit}？"
        # Direct answer (retains entity or close alias + exact measurement!)
        add("direct_answer", q, f"{a}的{attr}精確測量為{va}{unit}，在同類指標中名列前茅。", weight=8)
        add("direct_answer", q2, f"最新官方測繪顯示{a}的{attr}約為{va}{unit}左右。", weight=8)
        # Supporting (anaphora or geographic/historical context WITHOUT answering the number!)
        add("supporting", q, f"這座指標性地點橫跨重要自然保護區，每年吸引大批旅人與地理學者造訪。", weight=9)
        add("supporting", q2, f"{a}周邊地形與氣候獨特，數十年來累積超過百萬筆觀測紀錄。", weight=9)
        # Hard Sibling Off-Topic (exact same attribute & unit, DIFFERENT entity B!)
        add("off_topic", q, f"{b}的{attr}為{vb}{unit}，同樣是當地極具代表性的自然或建築奇觀。", weight=14)
        add("off_topic", q2, f"官方資料顯示{b}總{attr}達{vb}{unit}。", weight=14)
        same_attr = [m for m in train_measures if m[3] == attr and m[0] != a]
        if same_attr:
            c = rng.choice(same_attr)
            add("off_topic", q, f"{c[0]}的{attr}測量為{c[4]}{c[6]}，屬於著名地理座標。", weight=12)

    # Shared-suffix / container sibling traps (strictly disjoint from HARD_DEV and HARD_HELDOUT!)
    SHARED_SUFFIX_TRAPS = [
        ("凱克天文望遠鏡哪一年啟用？",
         "位於夏威夷毛納基山頂的凱克望遠鏡第一座於1993年正式啟用觀測。",
         "這座光學與紅外線天文台三十多年來協助天文學家發現大量系外行星。",
         "帕洛瑪天文望遠鏡早於1948年完工啟用，曾長期穩居全球口徑最大光學望遠鏡。"),
        ("人體最大的消化腺是什麼？",
         "肝臟是人體體積最大的消化腺，負責分泌膽汁幫助乳化與吸收脂肪。",
         "平時維持規律作息、少吃高油脂油炸物並定期健檢，有助於維護消化系統機能。",
         "甲狀腺是人體最大的內分泌腺體，位於頸部氣管前方負責調控全身新陳代謝率。"),
        ("金磚五國最初包含哪些國家？",
         "金磚五國最初成員包含巴西、俄羅斯、印度、中國與2010年加入的南非。",
         "這個新興市場經濟體合作架構旨在提升發展中國家在國際金融體系的話語權。",
         "北歐理事會成立於1952年，總部設於丹麥哥本哈根，目前共有五個北歐主權成員國。"),
        ("什麼是流動性陷阱？",
         "流動性陷阱是指名目利率已經降到接近零，即使央行再印鈔寬鬆也無法刺激投資與消費的總體經濟現象。",
         "這個總經理論最早由英國經濟學家凱因斯在1930年代大蕭條背景下提出。",
         "購買力平價是指利用不同國家一籃子相同商品的價格比例，來衡量兩國貨幣合理匯率的方法。"),
        ("鑄鐵鍋生鏽斑點怎麼去掉？",
         "在鏽斑處撒上粗鹽或小蘇打粉刷洗除鏽後沖淨，開小火徹底烘乾再均勻塗抹一層薄食用油即可恢復保護膜。",
         "平時使用完鑄鐵鍋趁微溫用熱水與棕刷清洗並立即擦乾，能有效預防表面氧化受潮。",
         "玻璃烤盤沾黏頑固焗烤起司垢時，先泡溫熱小蘇打水軟化半小時再擦拭最不傷表面。"),
    ]
    for q, s_dir, s_sup, s_off in SHARED_SUFFIX_TRAPS:
        for w in ("", "請問", "想問"):
            add("direct_answer", w + q, s_dir, weight=20)
            add("supporting", w + q, s_sup, weight=20)
            add("off_topic", w + q, s_off, weight=22)

    # Hard sibling traps across tech / places / finance / orgs_people (TRAIN split only!)
    for cat, q_tmpl, dir_tmpl, sup_tmpl, off_tmpl in [
        ("tech",
         "{a}跟{b}哪款比較推薦好用？",
         "實測指出{a}在效能與日常流暢度領先，而{b}則勝在性價比與輕量化設計。",
         "兩款機型在台灣專櫃售價皆落在新台幣一萬至三萬元區間，皆支援最新快充與無線連接。",
         "{c}今年全新改款主打螢幕亮度升級與長續航，並提供多種新色可選。"),
        ("places",
         "去{a}自由行哪個季節最好玩？",
         "春秋兩季氣溫舒爽少雨且正值{a}花季與紅葉季，是規劃前往當地旅遊最推薦的時段。",
         "這座城市的大眾運輸系統相當密集，購買交通周遊券能省下不少跨區移動車資。",
         "{c}位於熱帶氣候區全年溫暖，冬季乾季是最受歐美遊客歡迎的避寒度假旺季。"),
        ("finance",
         "{a}是什麼？適合存股嗎？",
         "{a}是一種追蹤一籃子成分標的的投資工具，透過分散風險適合長期定期定額累積資產。",
         "這類商品在台美股市交易熱絡，管理費用率普遍低於傳統主動型共同基金。",
         "{c}主要鎖定單一產業或固定收益債券市場，波動特性與配息頻率與大盤明顯不同。"),
    ]:
        ents = [x for x in gen_v1.OPEN_ENTITIES[cat] if gen_v1.split_bucket(x) == "train"]
        for i in range(len(ents)):
            a = ents[i]
            b = ents[(i + 1) % len(ents)]
            c = ents[(i + 2) % len(ents)]
            q = q_tmpl.format(a=a, b=b)
            add("direct_answer", q, dir_tmpl.format(a=a, b=b), weight=5)
            add("supporting", q, sup_tmpl.format(a=a, b=b), weight=7)
            add("off_topic", q, off_tmpl.format(c=c), weight=9)

    # 3) Rich subtle non-keyword noise_fluff (domain-aware blog intros, forum replies, clickbait teasers!)
    SUBTLE_NOISE_V2 = [
        "近年來市場與科技環境瞬息萬變，搞懂這些基礎指標已經是每個人必備的功課。",
        "感謝版主這麼用心寫的實測開箱文，整理得好詳細看完直接被燒到了！",
        "其實日常生活中藏著很多我們習以為常卻很少細想的小現象，今天就來好好聊聊。",
        "你知道這件事背後最讓人驚訝的真相是什麼嗎？答案絕對讓你意想不到！",
        "卡一個！我最近也遇到完全一樣的煩惱，坐等板上專業大神現身解答。",
        "路過推一個，這篇真的寫得超用心，先按收藏回家再慢慢研究！",
        "說到這個熱門話題相信大家都不陌生，每次在社群上總能引發正反兩派熱烈討論。",
        "不管你是剛入門的新手還是老鳥，了解這門學問絕對能幫你少走很多冤枉路！",
        "看完這篇文章是不是覺得收穫滿滿呢？歡迎在底下留言告訴我們你最在意哪一點！",
        "這陣子身邊朋友都在聊這個主題，到底背後的眉角在哪裡就讓我們繼續看下去。",
        "這幾年相關議題越來越受重視，每個人對細節的感受跟看法都不太一樣。",
        "提到這段歷史總有說不完的精彩故事，接下來我們就一起踏上這趟探索之旅。",
    ]
    train_kb = [e for e in kb_entries if e["split"] == "train"]
    for e in train_kb:
        n = e["name"]
        fkeys = [k for k, _ in e["fields"]]
        if not e["fields"]:
            continue
        q = f"為什麼{n}會這樣？" if any(k.startswith("因:") for k in fkeys) else (
            f"{n}怎麼處理？" if e["file"] == "howto.txt" else f"什麼是{n}？"
        )
        add("noise_fluff", q, rng.choice(SUBTLE_NOISE_V2), weight=4)
        add("noise_fluff", q, rng.choice(SUBTLE_NOISE_V2), weight=4)

        if len(e["fields"]) >= 2:
            k0, v0 = e["fields"][0]
            k1, v1 = e["fields"][1]
            # Always keep subject n in synthetic direct_answer so subj_char_cov=0 isn't mislearned as direct_answer!
            s_dir = v0 if n[:2] in v0 else (f"{n}是指{v0}" if k0 == "簡介" else f"{n}：{v0}")
            add("direct_answer", q, s_dir, weight=3)
            ana = rng.choice(["這個概念最初", "這項現象在實務上", "平時在日常生活中，", "除此之外，"])
            v1_clean = v1.replace(n, "它") if n in v1 and len(n) >= 2 else v1
            add("supporting", q, f"{ana}{v1_clean}", weight=4)

    # Same-file hard sibling off-topic from KB (strictly train!)
    by_file = {}
    for e in train_kb:
        by_file.setdefault(e["file"], []).append(e)
    for f_name, ents in by_file.items():
        if len(ents) < 2:
            continue
        for i, e in enumerate(ents):
            other = ents[(i + 1) % len(ents)]
            k0, v0 = e["fields"][0]
            _, v_off = other["fields"][0]
            q = f"什麼是{e['name']}？" if k0 == "簡介" else f"{e['name']}怎麼辦？" if e["file"] == "howto.txt" else f"{e['name']}的重點是什麼？"
            s_off = v_off if other["name"] in v_off else f"{other['name']}是指{v_off}"
            add("off_topic", q, s_off, weight=6)

    # Sample balanced 12,000 per class = 48,000 train examples
    rows = []
    for lab, pool in cls_pools.items():
        rng.shuffle(pool)
        out_c = []
        idx = 0
        while len(out_c) < 12000:
            q, s = pool[idx % len(pool)]
            idx += 1
            if idx > len(pool):
                q = rng.choice(gen_v1.PRE) + q
            if (norm_text(q), norm_text(s)) not in blocked:
                out_c.append((lab, q, s))
        rows.extend(out_c)
    rng.shuffle(rows)
    return rows


def build_stance_v2(kb_entries, v1_dir, rng):
    """Build V2 stance_train.tsv with deep paraphrases, cross-unit/CN numeric agree, Q-filtered numeric conflict, conditional caveat & A-vs-B complements, and standalone conflicts."""
    blocked = set()
    for path in [os.path.join(v1_dir, "stance_dev.tsv"), os.path.join(v1_dir, "stance_heldout.tsv")]:
        for line in open(path, encoding="utf-8"):
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 4:
                blocked.add((norm_text(parts[1]), min(norm_text(parts[2]), norm_text(parts[3])), max(norm_text(parts[2]), norm_text(parts[3]))))
    for lst in (nr.STANCE_HARD_DEV, nr.STANCE_HARD_HELDOUT):
        for _, q, a, b in lst:
            blocked.add((norm_text(q), min(norm_text(a), norm_text(b)), max(norm_text(a), norm_text(b))))

    cls_pools = {"agree": [], "complement": [], "conflict": []}

    def add(lab, q, s1, s2, weight=1):
        key = (norm_text(q), min(norm_text(s1), norm_text(s2)), max(norm_text(s1), norm_text(s2)))
        if key in blocked:
            return
        for _ in range(weight):
            if rng.random() < 0.5:
                cls_pools[lab].append((q, s1, s2))
            else:
                cls_pools[lab].append((q, s2, s1))

    # Keep 50% of clean V1 train base
    v1_by_cls = {k: [] for k in cls_pools}
    for line in open(os.path.join(v1_dir, "stance_train.tsv"), encoding="utf-8"):
        parts = line.rstrip("\n").split("\t")
        if len(parts) == 4:
            key = (norm_text(parts[1]), min(norm_text(parts[2]), norm_text(parts[3])), max(norm_text(parts[2]), norm_text(parts[3])))
            if key not in blocked:
                v1_by_cls[parts[0]].append((parts[1], parts[2], parts[3]))
    for lab, lst in v1_by_cls.items():
        rng.shuffle(lst)
        for q, s1, s2 in lst[:5500]:
            cls_pools[lab].append((q, s1, s2))

    # 1) Add hand-crafted realistic triples (high weight so deep paraphrases & conditional caveats dominate!)
    for lab, q, s1, s2 in STANCE_TRIPLES_V2:
        for w in ("", "請問", "想確認一下"):
            add(lab, w + q, s1, s2, weight=40)

    # 2) Cross-unit & rounded numeric AGREE + Q-entity-number numeric CONFLICT on TRAIN measures!
    for a, b, adj, attr, va, vb, unit in gen_v1.OPEN_ENTITIES["measures"]:
        if gen_v1.split_bucket(a) != "train":
            continue
        q = f"{a}{attr}多{adj}？"
        if unit == "公尺" and va >= 1000:
            km = round(va / 1000.0, 2)
            s_m = f"官方測量資料顯示{a}{attr}精確為{int(va):,}公尺，位居該區前段。"
            s_km = f"地理百科記載{a}標高約{km}公里，相當具有代表性。"
            add("agree", q, s_m, s_km, weight=30)
            s_bad = f"一份錯誤舊資料把{a}{attr}寫成只有{int(va * 0.55)}公尺。"
            add("conflict", q, s_m, s_bad, weight=20)
        elif unit == "公里" and va >= 50:
            approx = int(round(va / 10.0) * 10)
            s_exact = f"測量紀錄指出{a}總{attr}約{va}公里。"
            s_round = f"交通與地理手冊說明這段總長大約{approx}公里上下。"
            add("agree", q, s_exact, s_round, weight=25)
            s_bad = f"某網誌誤植{a}{attr}高達{int(va * 1.9)}公里。"
            add("conflict", q, s_exact, s_bad, weight=20)

    # 3) Deeply paraphrased Myth AGREE (low lexical overlap!) + Conditional Caveat COMPLEMENT + Standalone CONFLICT!
    for subj, claim in gen_v1.OPEN_ENTITIES["myths_health"]:
        if gen_v1.split_bucket(subj) != "train":
            continue
        q = f"{subj}會{claim}嗎？"
        # Deep paraphrase agree (different vocabulary, SAME conclusion)
        a_neg1 = f"多項臨床系統性回顧顯示，一般民眾日常{subj}並不能直接誘發{claim}。"
        a_neg2 = f"專科醫師闢謠指出正常情境下這件事完全安全無毒，缺乏醫學證據會造成該病症。"
        a_pos1 = f"腸胃與臨床門診觀察到，若過量頻繁{subj}確實容易刺激身體並增加{claim}風險。"
        a_pos2 = f"健康研究提醒在錯誤時機或過度接觸時，這種習慣的確會引起相關不適與危害。"
        # Conditional caveat complement (contains 但若/切記不要 — MUST be complement, NOT conflict!)
        c_cav = f"但若本身患有嚴重心血管慢性病或正值懷孕期間，建議減量並先諮詢醫師評估體質。"
        c_tip = f"平時除了留意這項習慣外，切記不要長期熬夜與高糖飲食更能守住健康底線。"
        add("agree", q, a_neg1, a_neg2, weight=16)
        add("agree", q, a_pos1, a_pos2, weight=14)
        add("complement", q, a_neg1, c_cav, weight=18)
        add("complement", q, a_neg2, c_tip, weight=18)
        add("conflict", q, a_neg1, a_pos1, weight=16)
        add("conflict", q, a_neg2, a_pos2, weight=16)

    # 4) Product / Place / Finance A-vs-B parallel COMPLEMENT (with 但!) + Review AGREE & CONFLICT!
    for cat in ("tech", "places", "finance"):
        ents = [x for x in gen_v1.OPEN_ENTITIES[cat] if gen_v1.split_bucket(x) == "train"]
        for i in range(len(ents)):
            a = ents[i]
            b = ents[(i + 1) % len(ents)]
            q_ab = f"{a}跟{b}怎麼選比較好？"
            sa_p = f"多數評測稱讚{a}整體體驗順暢、表現穩定，對重視品質的族群來說相當值得推薦。"
            sb_p = f"{b}的強項在於入門門檻低與彈性高，但進階功能與長期保值度相對略遜一籌。"
            sa_p2 = f"使用者長期實測回饋對{a}滿意度極高，耐用度與舒適感確實出色推薦入手。"
            sa_n = f"部分買家實測批評{a}實際表現不如宣傳、久用缺點明顯很不舒服，其實不推薦購買。"
            add("complement", q_ab, sa_p, sb_p, weight=14)
            add("agree", f"{a}值得買嗎？", sa_p, sa_p2, weight=12)
            add("conflict", f"{a}值得買嗎？", sa_p, sa_n, weight=14)

    # 5) How-to Action + Don't-Do Precaution COMPLEMENT (killing "不要 -> conflict" shortcut!)
    train_howto = [e for e in kb_entries if e["split"] == "train" and (e["file"] == "howto.txt" or any(k in ("步驟", "做法", "方法") for k, _ in e["fields"]))]
    for e in train_howto:
        n = e["name"]
        v0 = e["fields"][0][1]
        q = f"{n}怎麼處理最有效？"
        s_step = f"實務步驟建議先這樣做：{v0}"
        s_prec = f"處理過程中切記不要使用強酸強鹼或過度用力拉扯，以免造成不可逆的二次損傷。"
        s_bad = f"另有實測心得直言這種傳統做法毫無療效，反而刺激受損部位讓狀況更糟，完全不建議嘗試。"
        add("complement", q, s_step, s_prec, weight=14)
        add("conflict", q, s_step, s_bad, weight=10)

    # 6) Calendar-year AGREE / span COMPLEMENT / wrong-year CONFLICT + Mechanism/Method Paraphrase AGREE
    YEAR_TRIPLES = [
        ("航海家一號哪年發射？", "NASA於1977年9月由泰坦三號火箭將航海家一號送入太空。",
         "航太史料記載航海家一號探測器在1977年秋季成功發射升空。",
         "這艘深空探測器於1979至1980年間陸續飛掠木星與土星傳回珍貴影像。",
         "某篇網誌誤寫航海家一號是在1989年才首次發射升空。"),
        ("蘇伊士運河哪年通航？", "蘇伊士運河歷經十年開鑿後於1869年11月正式通航。",
         "近代海運史記錄這條連接地中海與紅海的水道在1869年啟用。",
         "埃及政府曾於2014至2015年間完成新蘇伊士運河拓寬雙向航道工程。",
         "一份錯誤講義把蘇伊士運河首次通航年份寫成1914年。"),
        ("阿波羅11號哪年登月？", "阿姆斯壯與艾德林於1969年7月駕駛登月小艇成功踏上月球表面。",
         "太空探索史記載人類首次載人登月任務在1969年夏季圓滿達成。",
         "美國隨後在1969至1972年間共完成六次阿波羅載人登月任務。",
         "某簡報誤植阿波羅11號是在1975年才完成首次登月。"),
    ]
    for q, ya1, ya2, y_span, y_bad in YEAR_TRIPLES:
        add("agree", q, ya1, ya2, weight=35)
        add("complement", q, ya1, y_span, weight=35)
        add("conflict", q, ya1, y_bad, weight=35)

    MECH_AGREE_EXTRA = [
        ("agree", "毛衣可以機洗烘乾嗎？",
         "羊毛針織衫建議裝洗衣袋以冷水柔洗並平鋪陰乾，比高溫烘乾更能避免縮水變形。",
         "家事達人說明清洗毛衣應採低溫輕柔模式搭配平放晾乾，效果遠勝直接丟烘衣機。"),
        ("agree", "通貨緊縮代表什麼？",
         "整體物價水準持續下跌的通縮結構，歷史上往往反映內需疲軟與企業投資萎縮風險。",
         "總經分析指出當消費者物價指數長期陷入負成長時，通常預示經濟活動降溫與景氣衰退壓力。"),
        ("agree", "香蕉放久變黑的原因？",
         "果皮細胞受乙烯催熟或低溫凍傷破裂後，多酚類物質接觸氧氣受酵素催化產生黑色素沉澱。",
         "食品科學解釋這是香蕉皮內的多酚氧化酶遇氧產生酵素性褐變，果肉未腐敗仍可食用。"),
        ("complement", "買指數ETF跟高股息ETF怎麼選？",
         "市值型指數ETF費用率低且緊貼大盤成長，能完整參與龍頭企業長期資本利得。",
         "高股息ETF提供穩定現金流配息，但成長動能較溫和且頻繁換股內扣成本壓力較大。"),
        ("conflict", "喝檸檬水會傷腎嗎？",
         "營養師說明適量飲用稀釋檸檬水只是補充水分與檸檬酸，無毒且並不會傷害腎臟功能。",
         "謠言聲稱天天喝檸檬水會讓草酸堆積代表腎臟中毒受損，喝多了對腎臟有害。"),
    ]
    for lab, q, s1, s2 in MECH_AGREE_EXTRA:
        add(lab, q, s1, s2, weight=35)

    # Sample balanced 12,000 per class = 36,000 train examples
    rows = []
    for lab, pool in cls_pools.items():
        rng.shuffle(pool)
        out_c = []
        idx = 0
        while len(out_c) < 12000:
            q, s1, s2 = pool[idx % len(pool)]
            idx += 1
            if idx > len(pool):
                q = rng.choice(gen_v1.PRE) + q
            if rng.random() < 0.5:
                s1, s2 = s2, s1
            key = (norm_text(q), min(norm_text(s1), norm_text(s2)), max(norm_text(s1), norm_text(s2)))
            if key not in blocked:
                out_c.append((lab, q, s1, s2))
        rows.extend(out_c)
    rng.shuffle(rows)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--v1-dir", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    # Copy exact frozen V1 dev & heldout TSVs verbatim!
    for name in ("strategy", "evidence", "stance"):
        for sp in ("dev", "heldout"):
            shutil.copy2(os.path.join(args.v1_dir, f"{name}_{sp}.tsv"),
                         os.path.join(args.out, f"{name}_{sp}.tsv"))

    rng = random.Random(3302)
    kb = gen_v1.load_kb()

    strat_tr = build_strategy_v2(kb, args.v1_dir, rng)
    evid_tr = build_evidence_v2(kb, args.v1_dir, rng)
    stance_tr = build_stance_v2(kb, args.v1_dir, rng)

    gen_v1.write_tsv(os.path.join(args.out, "strategy_train.tsv"), strat_tr)
    gen_v1.write_tsv(os.path.join(args.out, "evidence_train.tsv"), evid_tr)
    gen_v1.write_tsv(os.path.join(args.out, "stance_train.tsv"), stance_tr)

    # Strict final leakage audit against V1 dev/heldout AND HARD_DEV / HARD_HELDOUT
    for name, tr_rows, hard_sets in [
        ("strategy", strat_tr, [nr.STRATEGY_HARD_DEV, nr.STRATEGY_HARD_HELDOUT]),
        ("evidence", evid_tr, [nr.EVIDENCE_HARD_DEV, nr.EVIDENCE_HARD_HELDOUT]),
        ("stance", stance_tr, [nr.STANCE_HARD_DEV, nr.STANCE_HARD_HELDOUT]),
    ]:
        tr_set = {norm_text("\t".join(r[1:])) for r in tr_rows}
        for sp in ("dev", "heldout"):
            sp_rows = [l.rstrip("\n").split("\t") for l in open(os.path.join(args.out, f"{name}_{sp}.tsv"), encoding="utf-8") if l.strip()]
            ov = sum(1 for r in sp_rows if norm_text("\t".join(r[1:])) in tr_set)
            assert ov == 0, f"LEAKAGE in {name} {sp}: {ov}"
        for idx, hs in enumerate(hard_sets):
            ov = sum(1 for r in hs if norm_text("\t".join(r[1:])) in tr_set)
            assert ov == 0, f"LEAKAGE in {name} HARD_{idx}: {ov}"
        print(f"  [V2 {name:8s}] train={len(tr_rows):5d} (0 overlap with dev, heldout, HARD_DEV, HARD_HELDOUT verified!)")


if __name__ == "__main__":
    main()
