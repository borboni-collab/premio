"""Teste offline do calculo com dados sinteticos (rode: python scripts/test_fundamentos.py)."""
import csv, io, sys, zipfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fundamentos as F

HDR = ["CNPJ_CIA", "DT_REFER", "DENOM_CIA", "CD_CVM", "CD_CONTA", "DS_CONTA", "VL_CONTA", "ESCALA_MOEDA", "ORDEM_EXERC"]

def dfp_zip(ano, cias):
    """cias: {cnpj: dict(ll, lpa, pl, rec, ebit, da, div, cx, ativo, dpag)} em milhares"""
    arq = {k: [] for k in ("DRE", "BPA", "BPP", "DFC_MI")}
    for cnpj, c in cias.items():
        def add(k, cd, ds, v, esc="MIL"):
            arq[k].append([cnpj, f"{ano}-12-31", "X", "1", cd, ds, str(v).replace(".", ","), esc, "ÚLTIMO"])
        add("DRE", "3.01", "Receita", c["rec"]); add("DRE", "3.05", "Resultado antes do resultado financeiro", c["ebit"])
        add("DRE", "3.11", "Lucro consolidado", c["ll"]); add("DRE", "3.11.01", "Atribuído a Sócios da Empresa Controladora", c["ll"])
        # Na CVM real, o LPA vem em reais/acao mesmo com ESCALA_MOEDA=MIL
        add("DRE", "3.99.01.01", "ON", c["lpa"]); add("DRE", "3.99.01.02", "PN", c["lpa"])
        add("BPA", "1", "Ativo Total", c["ativo"]); add("BPA", "1.01.01", "Caixa e Equivalentes", c["cx"])
        add("BPP", "2.01.04", "Empréstimos e Financiamentos", c["div"] / 2); add("BPP", "2.02.01", "Empréstimos e Financiamentos", c["div"] / 2)
        add("BPP", "2.03", "Patrimônio Líquido Consolidado", c["pl"]); add("BPP", "2.03.09", "Participação dos Não Controladores", 0)
        add("DFC_MI", "6.01.01.02", "Depreciação e Amortização", c["da"])
        add("DFC_MI", "6.03.05", "Dividendos e JCP pagos", -c["dpag"])
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for k, rows in arq.items():
            s = io.StringIO(); w = csv.writer(s, delimiter=";"); w.writerow(HDR); w.writerows(rows)
            z.writestr(f"dfp_cia_aberta_{k}_con_{ano}.csv", s.getvalue().encode("latin-1"))
    return b.getvalue()

def cia(ll, pl=1000, ebit=300, div=200, cx=100, dpag=40, lpa=None, rec=2000, ativo=3000):
    return dict(ll=ll, lpa=ll / 100 if lpa is None else lpa, pl=pl, rec=rec, ebit=ebit, da=50, div=div, cx=cx, ativo=ativo, dpag=dpag)

CN = {f"T{i}": f"{i:02d}000000000100" for i in range(1, 8)}      # T1..T7
TK = {"AAAA3": CN["T1"], "BBBB3": CN["T2"], "CCCC3": CN["T3"], "DDDD3": CN["T4"], "EEEE3": CN["T5"], "LOSS3": CN["T6"], "BANK4": CN["T7"]}
SET = {CN["T7"]: "Bancos"}
for k, c in CN.items():
    SET.setdefault(c, "Comércio (Atacado e Varejo)")

dfp = {}
for ano in range(2020, 2026):
    base = {CN["T1"]: cia(150), CN["T2"]: cia(120), CN["T3"]: cia(100), CN["T4"]: cia(90),
            CN["T5"]: cia(200, div=4000, ebit=250),                     # muito endividada
            CN["T6"]: cia(-80, lpa=-0.8),                              # prejuizo
            CN["T7"]: cia(300, pl=2500, ativo=40000, lpa=3)}
    dfp[ano] = F.ler_dfp(dfp_zip(ano, base))

# 1) leitura da CVM
ctx = dfp[2025][CN["T1"]]
d = F.derivar(ctx, "AAAA3")
assert abs(d["shares"] - 100000) < 1, d          # ll 150k / lpa 1,5
assert d["ebitda"] == (300 + 50) * 1000 and d["nd"] == (200 - 100) * 1000, d
assert d["dpag"] == 40000 and d["pl"] == 1_000_000, d

# 2) precos: 60 meses, preco cai no fim para AAAA3 (mais barata vs historico)
precos = {}
for tk in TK:
    precos[tk] = {}
    for i in range(60):
        ano, mes = 2021 + (i + 0) // 12, 1 + i % 12
        ym = f"{ano}{mes:02d}"
        px = 20.0 + (i % 7) * 1.5
        precos[tk][ym] = (ym + "28", px)
spots = {"AAAA3": 15.0, "BBBB3": 30.0, "CCCC3": 30.0, "DDDD3": 30.0, "EEEE3": 12.0, "LOSS3": 8.0, "BANK4": 25.0}

# 3) DY ultimos 12 meses: ITR acumulado + DFP ano anterior - ITR ano anterior
def itr_zip(ano, dt, cias):
    rows = []
    for cnpj, dpag in cias.items():
        rows.append([cnpj, dt, "X", "1", "6.03.05", "Dividendos e JCP pagos",
                     str(-dpag), "MIL", "ÚLTIMO"])
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        s_ = io.StringIO(); w = csv.writer(s_, delimiter=";"); w.writerow(HDR); w.writerows(rows)
        z.writestr(f"itr_cia_aberta_DFC_MI_con_{ano}.csv", s_.getvalue().encode("latin-1"))
    return b.getvalue()

itr = {}
for ano, dt, dpag in ((2025, "2025-09-30", 35), (2026, "2026-09-30", 5)):
    for c, tags in F.ler_itr(itr_zip(ano, dt, {CN["T1"]: dpag})).items():
        d = itr.setdefault(c, {"con": {}, "ind": {}})
        for tag in ("con", "ind"):
            d[tag].update(tags.get(tag, {}))
# AAAA3: 5k (2026 ate set) + 40k (DFP 2025) - 35k (2025 ate set) = 10k nos 12 meses
assert F.dpag_ltm(itr[CN["T1"]], {2025: 40000}, "2026-12-17") == 10000
assert F.dpag_ltm(None, {2025: 40000}, "2026-12-17") is None

from datetime import date
out = F.montar(sorted(TK), TK, SET, dfp, precos, spots, hoje=date(2026, 12, 17), itr=itr)
# DY da AAAA3 na base 12 meses (10k/100k acoes/R$15 = 0,7%), nao no ano fiscal (2,7%)
assert out["AAAA3"]["i"]["dy"] < 0.02, out["AAAA3"]["i"]
for tk, v in sorted(out.items()):
    print(tk, v["n"], v["p"], v["q"], v["s"], v["g"], v["t"], "|", v["m"])
assert out["LOSS3"]["t"] and "prejuízo recente" in out["LOSS3"]["t"]
assert any("dívida líquida/EBITDA" in t for t in out["EEEE3"]["t"])
assert not out["AAAA3"]["t"] and out["AAAA3"]["n"] > out["BBBB3"]["n"]       # preco 15 < historico
assert out["BANK4"]["g"] == "fin" and out["BANK4"]["s"] is not None
assert all(0 <= v["n"] <= 100 for v in out.values())

# 4) Holding: DY usa dividendos da controladora (individual), nao o
# consolidado, que soma os pagos a minoritarios das controladas.
def zip_rows(files):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for nome, rows in files.items():
            s_ = io.StringIO(); w = csv.writer(s_, delimiter=";")
            w.writerow(HDR); w.writerows(rows)
            z.writestr(nome, s_.getvalue().encode("latin-1"))
    return b.getvalue()

def linha(cnpj, dt, cd, ds, v):
    return [cnpj, dt, "X", "1", cd, ds, str(v), "MIL", "ÚLTIMO"]

HOLD = "99000000000100"
# DFP: consolidado pagou 400 (quase tudo a minoritarios), controladora 10
z = zip_rows({
    "dfp_cia_aberta_DRE_con_2025.csv": [linha(HOLD, "2025-12-31", "3.11", "Lucro", 150),
                                        linha(HOLD, "2025-12-31", "3.99.01.01", "ON", "1,5")],
    "dfp_cia_aberta_BPP_con_2025.csv": [linha(HOLD, "2025-12-31", "2.03", "Patrimônio Líquido", 1000)],
    "dfp_cia_aberta_DFC_MI_con_2025.csv": [linha(HOLD, "2025-12-31", "6.03.05", "Dividendos pagos", -400)],
    "dfp_cia_aberta_DFC_MI_ind_2025.csv": [linha(HOLD, "2025-12-31", "6.03.05", "Dividendos pagos", -10)],
})
assert F.derivar(F.ler_dfp(z)[HOLD], "HOLD3")["dpag"] == 10000
# Controladora com DFC individual e nenhum dividendo: 0, sem cair no consolidado
z = zip_rows({
    "dfp_cia_aberta_DRE_con_2025.csv": [linha(HOLD, "2025-12-31", "3.11", "Lucro", 150),
                                        linha(HOLD, "2025-12-31", "3.99.01.01", "ON", "1,5")],
    "dfp_cia_aberta_BPP_con_2025.csv": [linha(HOLD, "2025-12-31", "2.03", "Patrimônio Líquido", 1000)],
    "dfp_cia_aberta_DFC_MI_con_2025.csv": [linha(HOLD, "2025-12-31", "6.03.05", "Dividendos pagos", -400)],
    "dfp_cia_aberta_DFC_MI_ind_2025.csv": [linha(HOLD, "2025-12-31", "6.01.01.02", "Depreciação", 5)],
})
assert F.derivar(F.ler_dfp(z)[HOLD], "HOLD3")["dpag"] == 0
# ITR: serie individual (inclusive zerada) ganha da consolidada
itr_hold = {}
for ano, dt in ((2025, "2025-09-30"), (2026, "2026-09-30")):
    z = zip_rows({
        f"itr_cia_aberta_DFC_MI_con_{ano}.csv": [linha(HOLD, dt, "6.03.05", "Dividendos pagos", -300)],
        f"itr_cia_aberta_DFC_MI_ind_{ano}.csv": [linha(HOLD, dt, "6.01.01.02", "Depreciação", 5)],
    })
    for c, tags in F.ler_itr(z).items():
        d = itr_hold.setdefault(c, {"con": {}, "ind": {}})
        for tag in ("con", "ind"):
            d[tag].update(tags.get(tag, {}))
assert F.dpag_ltm(itr_hold[HOLD], {2025: 0}, "2026-12-17") == 0
print("OK")
