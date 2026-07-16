#!/usr/bin/env python3
"""解析兩份薪資調查 CSV，輸出台灣軟體工程師薪資統計。

資料來源:
  data/2012-salary-survey.csv        — 2012 年 PTT 年薪大調查 (475 筆)
  data/2021-tech-salary-sharing.csv  — 2021–2026 科技業薪資分享表 (553 筆)
"""
import csv
import re
import statistics
from collections import defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"

# ---------- 共用: 金額字串 -> 年薪 TWD ----------

FOREIGN_CURRENCY = re.compile(r"(usd|cad|yen|jpy|sgd|eur|aud|hkd|rmb|cny|美金|美元|日圓|日币|日幣|加幣|新幣|歐元)", re.I)


def parse_twd_amount(text: str):
    """從自由文字解析 TWD 金額 (回傳元)。無法解析或外幣回傳 None。"""
    if not text:
        return None
    t = text.strip()
    if FOREIGN_CURRENCY.search(t):
        return None
    # 1.2m / 1.35 million / 2.7M TWD
    m = re.search(r"([\d.]+)\s*(?:m\b|million)", t, re.I)
    if m:
        return float(m.group(1)) * 1_000_000
    # 960k TWD
    m = re.search(r"([\d.]+)\s*k\b", t, re.I)
    if m:
        return float(m.group(1)) * 1_000
    # 144W / 45.6 萬 / 102 萬 / 180萬
    m = re.search(r"([\d.]+)\s*[Ww萬]", t)
    if m:
        return float(m.group(1)) * 10_000
    # 1,200,000 或純數字
    m = re.search(r"([\d,]{5,})", t)
    if m:
        return float(m.group(1).replace(",", ""))
    return None


def months_multiplier(text: str):
    """偵測 '14 個月' 之類的月數字樣，回傳月數 (預設 12)。"""
    m = re.search(r"[*x×]\s*(\d{2})\s*(?:個月|months?|mo)?", text) or re.search(
        r"(\d{2})\s*(?:個月|months?)", text
    )
    if m:
        n = int(m.group(1))
        if 12 <= n <= 24:
            return n
    return 12


# ---------- 2021+ 分享表 ----------

TAIWAN_HINT = re.compile(
    r"(台|臺|taiwan|taipei|hsinchu|新竹|竹科|台北|臺北|新北|桃園|台中|台南|高雄|內湖|南港|汐止|板橋|遠端|remote from taiwan|關渡|linkou|林口)",
    re.I,
)
OVERSEAS_HINT = re.compile(
    r"(灣區|bay ?area|seattle|nyc|new york|東京|tokyo|japan|日本|新加坡|singapore|toronto|canada|london|德國|germany|荷蘭|amsterdam|australia|sydney|us\b|usa|加州|california|mountain view|sunnyvale|remote.*(us|美))",
    re.I,
)

SWE_TITLE = re.compile(
    r"(軟體|软体|software|swe|sde|backend|back-end|frontend|front-end|full ?stack|全端|前端|後端|android|ios|app|web|devops|sre|qa|test|測試|data (engineer|scientist)|machine ?learning|ml |ai |演算法|algorithm|韌體|firmware|嵌入式|embedded|工程師|engineer|developer|r&d|研發)",
    re.I,
)

# 公司類型分類 (依公司名稱關鍵字)
COMPANY_TYPES = [
    (
        "外商 (軟體/科技)",
        re.compile(
            r"(google|microsoft|micron|美光|amazon|meta|facebook|apple|line\b|linecorp|line taiwan|synology 除外NEVER|ibm|oracle|sap|dell|hp\b|hpe|nvidia|輝達|intel|英特爾|qualcomm|高通|amd|超微|asml|synopsys|新思|cadence|益華|garmin|trend ?micro|趨勢|17live|agoda|shopee|蝦皮|booking|klook|paypal|rakuten|樂天|ubiquiti|ui\b|mstar|arm\b|tomofun|indeed|dcard 除外NEVER|星展|dbs|花旗|citi|hsbc|匯豐|jp ?morgan|摩根|goldman|godaddy|yahoo|verizon|criteo|dexcom|keysight|是德|nxp|恩智浦|ti\b|德州儀器|renesas|瑞薩|infineon|英飛凌|realtek 除外NEVER|sony|索尼|canon|nikon|ericsson|愛立信|nokia|諾基亞|摩托|motorola|siemens|西門子|bosch|博世|honeywell|漢威|3m\b|philips|飛利浦|foxconn 除外NEVER|wiwynn 除外NEVER)",
            re.I,
        ),
    ),
    (
        "IC 設計",
        re.compile(
            r"(聯發科|mediatek|mtk|瑞昱|realtek|聯詠|novatek|群聯|phison|創意|guc|世芯|alchip|智原|faraday|奇景|himax|敦泰|focaltech|矽創|sitronix|原相|pixart|義隆|elan|盛群|holtek|新唐|nuvoton|凌陽|sunplus|偉詮|weltrend|通嘉|leadtrend|立錡|richtek|茂達|anpec|致新|gmt|愛普|ap ?memory|晶豪|esmt|鈺創|etron|旺宏|macronix|華邦|winbond|晶心|andes|力旺|ememory|m31|circuit|芯片|ic ?design)",
            re.I,
        ),
    ),
    (
        "半導體 (製造/設備)",
        re.compile(
            r"(台積|tsmc|聯電|umc|力積電|psmc|世界先進|vis\b|日月光|ase\b|矽品|spil|京元電|kyec|南亞科|nanya|華亞科|inotera|漢微科|hermes|家登|gudeng|辛耘|scientech|帆宣|mic ?b|應材|applied ?materials|科林|lam ?research|東京威力|tel\b|kla)",
            re.I,
        ),
    ),
    (
        "網通廠",
        re.compile(
            r"(moxa|四零四|智邦|accton|edgecore|啟碁|wnc|wistron ?neweb|中磊|sercomm|明泰|alpha ?networks|合勤|zyxel|友訊|d-?link|正文|arcadyan|gemtek|神準|senao|兆勤|居易|draytek|普萊德|planet|安提|智易|askey|亞旭|建漢|cybertan|泓格|icp ?das|研華 除外NEVER|網通)",
            re.I,
        ),
    ),
    (
        "系統/代工/硬體大廠",
        re.compile(
            r"(鴻海|foxconn|富士康|廣達|quanta|仁寶|compal|緯創|wistron\b|緯穎|wiwynn|和碩|pegatron|英業達|inventec|華碩|asus|宏碁|acer|微星|msi|技嘉|gigabyte|光寶|liteon|lite-on|台達|delta|研華|advantech|凌華|adlink|樺漢|ennoconn|佳世達|qisda|明基|benq|群光|chicony|致伸|primax|神達|mitac|大同|tatung|東元|teco)",
            re.I,
        ),
    ),
    (
        "本土軟體/網路",
        re.compile(
            r"(趨勢 除外NEVER|synology|群暉|訊連|cyberlink|玩美|perfect|凌群|syscom|精誠|systex|叡揚|gss|資拓|iisi|緯軟|wits|關貿|tradevan|中華資安|安碁|acsi|果核|数位|敦陽|stark|零壹|zerone|伊雲谷|ecloudvalley|勤崴|kingwaytek|104|1111|yourator|cakeresume|pinkoi|kkbox|kkday|kkcompany|17直播 除外NEVER|旋轉|carousell|ichef|91app|cyberbiz|shopline|awoo|appier|沛星|gogolook|走著瞧|whoscall|licorice|梅竹|hahow|pressplay|udn|聯合報|東森|ettoday|pchome|momo|富邦媒|蝦皮 除外NEVER|yahoo 除外NEVER|遊戲橘子|gamania|雷亞|rayark|智冠|softworld|宇峻|鈊象|igs|樂陞|昱泉|網銀|wanin|夠麻吉|gomaji|創業家|kuobrothers|博弈|gaming|裕順)",
            re.I,
        ),
    ),
    (
        "新創",
        re.compile(
            r"(新創|startup|start-up|series [abc]|[abc] round|種子輪|天使輪)",
            re.I,
        ),
    ),
]


def classify_company(company: str, notes: str = ""):
    text = company or ""
    for name, pat in COMPANY_TYPES:
        # 「除外NEVER」標記僅為避免關鍵字誤觸，實際不會匹配
        if pat.search(text):
            return name
    if re.search(r"(新創|startup)", (text + " " + (notes or "")), re.I):
        return "新創"
    return "其他/未分類"


def parse_yoe(text: str):
    if not text:
        return None
    t = text.strip()
    if re.search(r"(new ?grad|新鮮人|應屆|畢業)", t, re.I):
        return 0.0
    m = re.search(r"([\d.]+)", t)
    if m:
        v = float(m.group(1))
        return v if v <= 40 else None
    zh = {"零": 0, "一": 1, "兩": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
    for ch, v in zh.items():
        if ch + "年" in t:
            return float(v)
    return None


def yoe_bucket(yoe):
    if yoe is None:
        return "未知"
    if yoe < 1:
        return "0 (新鮮人)"
    if yoe < 3:
        return "1-3"
    if yoe < 6:
        return "3-6"
    if yoe < 10:
        return "6-10"
    return "10+"


def load_sharing_csv():
    rows = []
    with open(DATA / "2021-tech-salary-sharing.csv", newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)
        for r in reader:
            if len(r) < 12:
                r = r + [""] * (12 - len(r))
            (_, ts, company, loc, when, title, base, stock, signon, bonus, level, yoe) = r[:12]
            notes = r[12] if len(r) > 12 else ""
            rows.append(
                dict(ts=ts, company=company, loc=loc, when=when, title=title, base=base,
                     stock=stock, signon=signon, bonus=bonus, level=level, yoe=yoe, notes=notes)
            )
    return rows


def analyze_sharing():
    rows = load_sharing_csv()
    parsed = []
    for r in rows:
        loc = r["loc"] or ""
        if OVERSEAS_HINT.search(loc) and not TAIWAN_HINT.search(loc):
            continue  # 海外 offer
        if not TAIWAN_HINT.search(loc):
            continue  # 地點不明
        if not SWE_TITLE.search(r["title"] or ""):
            continue
        base = parse_twd_amount(r["base"])
        if base is None:
            continue
        # 底薪若像月薪 (低於 25 萬) 則乘上月數
        if base < 250_000:
            base = base * months_multiplier(r["base"])
        if not (300_000 <= base <= 15_000_000):
            continue
        stock = parse_twd_amount(r["stock"]) or 0
        if stock > 0 and re.search(r"(4 ?年|four ?year|vest)", r["stock"], re.I):
            stock = stock / 4  # 四年 vest 攤提成年化
        bonus = 0
        bm = re.search(r"([\d.]+)\s*(?:個月|months?)", r["bonus"] or "")
        if bm:
            bonus = base / 12 * float(bm.group(1))
        else:
            pm = re.search(r"([\d.]+)\s*%", r["bonus"] or "")
            if pm:
                bonus = base * float(pm.group(1)) / 100
            else:
                b = parse_twd_amount(r["bonus"])
                if b and b < base:
                    bonus = b
        total = base + stock + bonus
        ym = re.search(r"(20[12]\d)", r["when"] or "") or re.search(r"(20[12]\d)", r["ts"] or "")
        year = int(ym.group(1)) if ym else None
        yoe = parse_yoe(r["yoe"])
        parsed.append(
            dict(company=r["company"].strip(), ctype=classify_company(r["company"], r["notes"]),
                 year=year, title=r["title"].strip(), base=base, total=total,
                 yoe=yoe, bucket=yoe_bucket(yoe))
        )
    return parsed


# ---------- 2012 調查 ----------

def analyze_2012():
    out = []
    with open(DATA / "2012-salary-survey.csv", newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)  # header
        for r in reader:
            if len(r) < 9:
                continue
            yoe_s, total_s, cash_s, edu, region, hours, title, mgr, industry = r[:9]
            try:
                total = float(total_s.replace(",", ""))
                yoe = float(re.search(r"[\d.]+", yoe_s).group()) if re.search(r"[\d.]+", yoe_s) else None
            except (ValueError, AttributeError):
                continue
            if not (200_000 <= total <= 20_000_000):
                continue
            is_sw = bool(re.search(r"(軟體|软体|software|韌體|firmware|程式|rd|研發|工程師|engineer)", title or "", re.I)) and bool(
                re.search(r"(軟體|software|資訊|網路|app|網通|遊戲|it|系統|韌體|firmware|半導體|ic|電子|科技)", (industry or "") + (title or ""), re.I)
            )
            out.append(dict(yoe=yoe, bucket=yoe_bucket(yoe), total=total, sw=is_sw))
    return out


# ---------- 統計輸出 ----------

def pct(vals, p):
    vals = sorted(vals)
    if not vals:
        return None
    k = (len(vals) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)


def stats_line(vals):
    if not vals:
        return "n=0"
    return (f"n={len(vals):3d}  P25={pct(vals,25)/10000:6.0f}萬  中位數={pct(vals,50)/10000:6.0f}萬  "
            f"P75={pct(vals,75)/10000:6.0f}萬  平均={statistics.mean(vals)/10000:6.0f}萬")


def main():
    print("=" * 80)
    print("【2021–2026 科技業薪資分享表】台灣境內、軟體相關職位、年薪總包 (TWD)")
    print("=" * 80)
    parsed = analyze_sharing()
    print(f"\n可解析的台灣軟體職位資料點: {len(parsed)} 筆\n")

    print("--- 依資料年份 ---")
    by_year = defaultdict(list)
    for p in parsed:
        if p["year"]:
            by_year[p["year"]].append(p["total"])
    for y in sorted(by_year):
        print(f"  {y}: {stats_line(by_year[y])}")

    print("\n--- 依年資 (全部年份) ---")
    by_bucket = defaultdict(list)
    for p in parsed:
        by_bucket[p["bucket"]].append(p["total"])
    for b in ["0 (新鮮人)", "1-3", "3-6", "6-10", "10+", "未知"]:
        if by_bucket[b]:
            print(f"  {b:10s}: {stats_line(by_bucket[b])}")

    print("\n--- 依公司類型 ---")
    by_type = defaultdict(list)
    for p in parsed:
        by_type[p["ctype"]].append(p["total"])
    for t, vals in sorted(by_type.items(), key=lambda kv: -statistics.mean(kv[1])):
        print(f"  {t:14s}: {stats_line(vals)}")

    print("\n--- 依公司類型 × 年資 (中位數/萬) ---")
    matrix = defaultdict(lambda: defaultdict(list))
    for p in parsed:
        matrix[p["ctype"]][p["bucket"]].append(p["total"])
    buckets = ["0 (新鮮人)", "1-3", "3-6", "6-10", "10+"]
    print(f"  {'類型':<14s}" + "".join(f"{b:>12s}" for b in buckets))
    for t in matrix:
        line = f"  {t:<14s}"
        for b in buckets:
            v = matrix[t][b]
            line += f"{pct(v,50)/10000:>10.0f}萬" if v else f"{'—':>11s}"
        print(line)

    print("\n--- 網通廠資料點明細 ---")
    for p in parsed:
        if p["ctype"] == "網通廠":
            print(f"  {p['year']}  {p['company'][:20]:<20s} {p['title'][:24]:<24s} "
                  f"年資={p['yoe']}  總包={p['total']/10000:.0f}萬")

    print("\n" + "=" * 80)
    print("【2012 年薪大調查】(歷史基準, 全職位 & 軟體/科技相關)")
    print("=" * 80)
    old = analyze_2012()
    print(f"\n可解析資料點: {len(old)} 筆 (其中軟體/科技相關 {sum(1 for o in old if o['sw'])} 筆)\n")
    print("--- 軟體/科技相關, 依年資 ---")
    by_b = defaultdict(list)
    for o in old:
        if o["sw"]:
            by_b[o["bucket"]].append(o["total"])
    for b in ["0 (新鮮人)", "1-3", "3-6", "6-10", "10+"]:
        if by_b[b]:
            print(f"  {b:10s}: {stats_line(by_b[b])}")


if __name__ == "__main__":
    main()
