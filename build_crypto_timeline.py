# -*- coding: utf-8 -*-
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

rows = [
    # (date, event, category, description, btc_direction)
    ("2018-01-26", "Coincheck 遭駭", "黑天鵝", "日本交易所Coincheck被駭，5.3億美元NEM幣被盜，當時史上最大交易所駭客案之一", "利空"),
    ("2018-02-01", "BitGrail 遭駭", "黑天鵝", "義大利交易所BitGrail損失約1.7億美元NANO幣", "利空"),
    ("2018-全年", "2018加密熊市", "黑天鵝", "BTC從2017年12月近$20,000高點持續下探至年底約$3,200，跌幅逾80%", "利空"),
    ("2019-01-28", "QuadrigaCX 交易所倒閉", "黑天鵝", "加拿大最大交易所QuadrigaCX因創辦人Cotten猝逝、無人能取得冷錢包私鑰而凍結提款，C$2.157億用戶資產無法取回，隔年宣告破產", "利空"),
    ("2019-06-01", "PlusToken 龐氏騙局爆雷", "黑天鵝", "號稱錢包/挖礦平台的PlusToken被揭穿為約30億美元龐氏騙局，清算拋售造成市場大量拋壓", "利空"),
    ("2019-06-18", "Facebook 發表 Libra 白皮書", "好消息", "Facebook宣布穩定幣計畫Libra，短期帶動市場關注，後續因各國監管圍剿而觸礁", "利多(短期)"),
    ("2020-03-12", "312 Black Thursday", "黑天鵝", "COVID恐慌性拋售疊加全球股災，BTC單日從$9,100暴跌58%至$3,800低點，全市值蒸發逾半", "利空(重大)"),
    ("2020-05-11", "⭐ 比特幣第三次減半", "好消息", "區塊高度630,000，區塊獎勵由12.5 BTC減半為6.25 BTC，為結構性供給面利多事件（史上第三次減半）", "利多(結構性)"),
    ("2020-08-11", "MicroStrategy 首次購入BTC", "好消息", "Michael Saylor帶領MicroStrategy成為首家將BTC納入企業資產負債表的上市公司，開啟機構化採用先例", "利多"),
    ("2020-08-01", "DeFi Summer", "好消息", "Uniswap、Compound等DeFi協議爆發式成長，帶動整體加密貨幣產業關注度與資金流入", "利多"),
    ("2020-10-21", "PayPal 宣布支援加密貨幣", "好消息", "PayPal開放用戶買賣及使用加密貨幣，被視為主流支付通路採用的重要訊號", "利多"),
    ("2020-12-16", "BTC 突破 2017 前高", "好消息", "BTC價格突破2017年底歷史高點，持續上攻至年底約$29,000", "利多"),
    ("2021-02-08", "特斯拉宣布購入15億美元BTC", "好消息", "特斯拉公告資產負債表配置15億美元BTC並將接受BTC付款，帶動價格大漲", "利多(重大)"),
    ("2021-04-14", "Coinbase 那斯達克直接上市", "好消息", "美國最大交易所之一Coinbase以直接上市方式掛牌那斯達克，市場視為產業成熟指標", "利多"),
    ("2021-05-19", "中國三部會聯合聲明打壓挖礦/交易", "黑天鵝", "中國國務院金融委及人行等機構重申禁止金融機構參與虛擬貨幣業務，BTC單日重挫逾30%，由約$43,000跌破$30,000", "利空(重大)"),
    ("2021-05-01", "馬斯克稱特斯拉暫停BTC付款", "黑天鵝", "以環保疑慮為由，馬斯克宣布暫停接受BTC付款，加劇當月賣壓", "利空"),
    ("2021-06-05", "薩爾瓦多通過比特幣法定貨幣法案", "好消息", "薩爾瓦多國會通過法案將BTC列為法定貨幣（9月7日正式生效），首個將BTC法定化的國家", "利多"),
    ("2021-06-01", "中國全面禁止挖礦與交易所業務", "黑天鵝", "中國持續加碼監管，6月起全面禁挖礦，9月人行明令禁止所有加密貨幣交易相關業務，礦工大遷徙至美國/哈薩克", "利空"),
    ("2021-11-10", "BTC 創歷史新高 $69,000", "好消息", "在機構資金與槓桿ETF（BITO）上市帶動下，BTC觸及當時歷史新高，隨後進入長達數月的下跌週期", "利多(但為週期頂點)"),
    ("2022-02-24", "俄羅斯入侵烏克蘭", "黑天鵝", "地緣政治衝突引發全球風險資產同步重挫，加密貨幣亦受牽連下跌", "利空"),
    ("2022-03-16", "美聯儲啟動升息循環", "黑天鵝", "聯準會開始一系列升息以對抗高通膨，全球流動性緊縮，為後續加密貨幣熊市的總經背景", "利空(長期)"),
    ("2022-05-09", "Terra/LUNA、UST 穩定幣崩盤", "黑天鵝", "算法穩定幣UST脫錨，LUNA代幣供給失控暴增後歸零，市值蒸發約400億美元，引發連鎖信用危機", "利空(重大)"),
    ("2022-06-12", "Celsius 凍結提款", "黑天鵝", "借貸平台Celsius以「市場狀況極端」為由凍結所有提款、轉帳與交易，用戶資產遭鎖住", "利空"),
    ("2022-06-27", "Three Arrows Capital (3AC) 違約", "黑天鵝", "對沖基金3AC遭Voyager發出違約通知，隨後遭BVI法院下令清算，7月1日申請破產保護", "利空"),
    ("2022-07-05", "Voyager Digital 申請破產", "黑天鵝", "受3AC違約牽連，加密借貸平台Voyager Digital申請Chapter 11破產保護", "利空"),
    ("2022-07-13", "Celsius 正式申請破產", "黑天鵝", "Celsius Network正式申請Chapter 11破產保護", "利空"),
    ("2022-09-15", "以太坊完成 The Merge", "好消息", "以太坊由工作量證明（PoW）成功轉換為權益證明（PoS），能耗大減，為重大技術里程碑", "利多"),
    ("2022-11-06", "FTX 交易所擠兌崩盤", "黑天鵝", "CoinDesk揭露Alameda資產負債表隱憂引發擠兌，FTX流動性枯竭、SBF詐欺曝光，11月11日申請破產，為2022年最大黑天鵝事件", "利空(全年最大)"),
    ("2022-11-28", "BlockFi 申請破產", "黑天鵝", "受FTX崩盤牽連，加密貸款平台BlockFi申請破產保護", "利空"),
    ("2023-01-19", "Genesis Trading 申請破產", "黑天鵝", "受3AC與FTX事件雙重打擊，加密借貸巨頭Genesis申請破產保護", "利空"),
    ("2023-03-10", "矽谷銀行（SVB）倒閉", "黑天鵝", "SVB與Signature Bank相繼倒閉，USDC因部分準備金存放SVB而短暫脫錨至約$0.87", "利空"),
    ("2023-06-15", "貝萊德（BlackRock）申請現貨BTC ETF", "好消息", "全球最大資產管理公司貝萊德遞件申請現貨比特幣ETF，被視為機構資金入場的重要轉折點", "利多(重大)"),
    ("2023-06-05", "SEC 對幣安、Coinbase提告", "黑天鵝", "美國證交會（SEC）分別對幣安（Binance）與Coinbase提起訴訟，監管壓力升溫", "利空"),
    ("2023-07-13", "Ripple(XRP) 對SEC訴訟部分勝訴", "好消息", "法院裁定XRP在交易所的程式化銷售不構成證券發行，市場解讀為監管訴訟的正面訊號", "利多"),
    ("2023-11-21", "幣安CZ認罪、與美司法部43億和解", "黑天鵝", "幣安創辦人趙長鵬（CZ）就洗錢防制疏失認罪，幣安與美國司法部達成43億美元和解，市場消化為利空出盡", "利空(但市場反應偏中性)"),
    ("2024-01-10", "SEC 核准11檔現貨BTC ETF", "好消息", "美國SEC正式核准包括貝萊德IBIT在內的11檔現貨比特幣ETF掛牌交易，結束逾十年申請角力，機構資金大量湧入", "利多(重大)"),
    ("2024-03-05", "BTC 突破2021前高 $69,000", "好消息", "受ETF資金流入帶動，BTC價格突破2021年11月歷史高點，創下新高", "利多"),
    ("2024-04-20", "⭐ 比特幣第四次減半", "好消息", "區塊獎勵由6.25 BTC減半為3.125 BTC，屬結構性供給面利多事件（史上第四次減半）", "利多(結構性)"),
    ("2024-05-23", "SEC 核准現貨以太坊ETF", "好消息", "美國SEC核准現貨以太坊ETF掛牌，加密貨幣ETF版圖擴大至以太坊", "利多"),
    ("2024-07-01", "Mt. Gox 開始賠付債權人", "黑天鵝", "已倒閉十年的Mt. Gox交易所開始將約14萬枚BTC返還債權人，市場擔憂拋壓湧現", "利空(潛在)"),
    ("2024-11-06", "川普當選美國總統", "好消息", "川普勝選，其親加密貨幣政見（含設立戰略儲備承諾）帶動市場樂觀情緒", "利多(重大)"),
    ("2024-12-05", "BTC 首次突破 $100,000", "好消息", "在ETF資金與川普當選利多帶動下，BTC歷史上首次站上10萬美元關卡", "利多"),
    ("2025-01-17", "川普就職前推出 $TRUMP 迷因幣", "好消息", "川普在就職前推出個人迷因幣，雖引發利益衝突爭議，短期帶動市場話題與資金活絡", "利多(爭議性)"),
    ("2025-01-20", "川普就職，任命親加密官員", "好消息", "川普就職美國總統並任命多位對加密貨幣友善的官員，市場預期監管環境將轉為寬鬆", "利多"),
    ("2025-02-21", "Bybit 交易所遭駭 14億美元", "黑天鵝", "北韓駭客組織Lazarus Group攻擊Bybit冷錢包簽署流程，盜走約14億美元以太幣，為史上最大單一竊案", "利空(重大)"),
    ("2025-03-06", "川普簽署設立「戰略比特幣儲備」行政命令", "好消息", "美國政府宣布以沒收充公取得的BTC設立戰略儲備，並承諾不出售，象徵國家級採用", "利多"),
    ("2025-04-02", "「解放日」關稅政策衝擊全球市場", "黑天鵝", "川普宣布大規模對等關稅政策，引發全球股市與加密貨幣同步劇烈震盪", "利空(總經)"),
    ("2025-07-18", "GENIUS Act 穩定幣法案簽署成法", "好消息", "美國首部聯邦層級穩定幣監管框架GENIUS Act正式生效，為產業提供法制明確性", "利多"),
    ("2025-10-06", "BTC 創歷史新高 約$126,000", "好消息", "BTC價格續創新高至約12.6萬美元，隨後進入2026年上半年的長期回落階段（週期頂點）", "利多(但為週期頂點)"),
    ("2026-01至2026-06", "2026上半年熊市：BTC從約$87,500跌至約$58,000", "黑天鵝", "主因並非產業內部事件，而是聯準會政策與比特幣現貨ETF資金大量流出（6月單月流出約45億美元），跌幅逾30%，創21個月新低", "利空(重大，總經/資金面)"),
    ("2026-上半年", "加密貨幣駭客損失創紀錄", "黑天鵝", "2026上半年加密貨幣專案因駭客攻擊損失總額超過10億美元，事件數量創歷史紀錄", "利空"),
    ("2026-07-07", "BTC 反彈至約$64,000附近", "好消息", "在觸及21個月低點後，BTC出現反彈，重新站回6萬美元上方", "利多(相對)"),
]

wb = openpyxl.Workbook()
ws = wb.active
ws.title = "加密貨幣事件時間序"

headers = ["日期", "事件", "類別", "簡述／影響", "對BTC價格影響方向"]
font_name = "Arial"

header_fill = PatternFill(start_color="305496", end_color="305496", fill_type="solid")
header_font = Font(name=font_name, bold=True, color="FFFFFF", size=11)
black_swan_fill = PatternFill(start_color="FCE4E4", end_color="FCE4E4", fill_type="solid")
good_news_fill = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")
halving_fill = PatternFill(start_color="FFE699", end_color="FFE699", fill_type="solid")
thin = Side(style="thin", color="BFBFBF")
thick_gold = Side(style="medium", color="BF8F00")
border = Border(left=thin, right=thin, top=thin, bottom=thin)
halving_border = Border(left=thick_gold, right=thick_gold, top=thick_gold, bottom=thick_gold)
wrap = Alignment(wrap_text=True, vertical="top")

for col_idx, h in enumerate(headers, start=1):
    c = ws.cell(row=1, column=col_idx, value=h)
    c.font = header_font
    c.fill = header_fill
    c.alignment = Alignment(horizontal="center", vertical="center")
    c.border = border

for r, row in enumerate(rows, start=2):
    date, event, category, desc, direction = row
    is_halving = "減半" in event
    values = [date, event, category, desc, direction]
    for col_idx, v in enumerate(values, start=1):
        c = ws.cell(row=r, column=col_idx, value=v)
        c.font = Font(name=font_name, size=10, bold=is_halving)
        c.alignment = wrap
        c.border = halving_border if is_halving else border
    if is_halving:
        fill = halving_fill
    else:
        fill = black_swan_fill if category == "黑天鵝" else good_news_fill
    for col_idx in range(1, len(headers) + 1):
        ws.cell(row=r, column=col_idx).fill = fill

col_widths = {"A": 16, "B": 30, "C": 10, "D": 70, "E": 20}
for col, w in col_widths.items():
    ws.column_dimensions[col].width = w

ws.freeze_panes = "A2"
ws.auto_filter.ref = f"A1:E{len(rows)+1}"

wb.save("crypto_black_swan_and_good_news_2018_2026.xlsx")
print("saved", len(rows), "rows")
