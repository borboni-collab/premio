"""Gera data/fundamentos.json com a nota (0-100) de cada acao que tem opcoes.

Nota = preco 50% (percentil vs historico de 5 anos da propria acao e vs pares do setor)
     + qualidade 30% (ROE, margem, consistencia do lucro)
     + solidez 20% (divida liquida/EBITDA; capital nos bancos).
DY em base de ultimos 12 meses: dividendos pagos pela controladora, do
demonstrativo individual (DFC do ITR acumulado do ano + DFP do ano anterior
- ITR acumulado do mesmo periodo do ano anterior). O consolidado inclui
dividendos pagos a minoritarios das controladas e infla o DY de holdings;
ele so entra como reserva quando nao ha DFC individual.
Fontes gratuitas: CVM (cadastro, FCA, DFP anual, ITR trimestral) e cotacoes da B3 (COTAHIST).
Aproximacoes e limites: ver README.md.
"""
import csv, io, json, re, sys, unicodedata, urllib.request, urllib.error, zipfile
from datetime import date
from pathlib import Path
from statistics import mean, median

RAIZ = Path(__file__).resolve().parent.parent
CVM = "https://dados.cvm.gov.br/dados/CIA_ABERTA/"
B3 = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/"
HOJE = date.today()

IND = {"ind": ["pl", "evebitda", "pvp", "dy"], "fin": ["pl", "pvpadj", "dy"],
       "util": ["pl", "evebitda", "dy"], "com": ["evebitda", "pvp", "dy"]}
NOME = {"pl": "P/L", "evebitda": "EV/EBITDA", "pvp": "P/VP", "pvpadj": "P/VP ajustado pelo ROE", "dy": "DY"}
MENOR_MELHOR = {"pl": True, "evebitda": True, "pvp": True, "pvpadj": True, "dy": False}


# ---------------------------------------------------------------- utilidades
def norm(s):
    s = unicodedata.normalize("NFD", str(s or ""))
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower().strip()


def num(s):
    try:
        return float(str(s).strip().replace(",", "."))
    except ValueError:
        return None


def digitos(s):
    return re.sub(r"\D", "", s or "")


def baixar(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return None
        raise
    except Exception as e:  # rede instavel: segue sem este arquivo
        print("  falha ao baixar", url, e)
        return None


def leitor(zf, nome):
    with zf.open(nome) as f:
        for r in csv.DictReader(io.TextIOWrapper(f, encoding="latin-1", newline=""), delimiter=";"):
            yield {norm(k).replace(" ", "_"): (v or "").strip() for k, v in r.items() if k}


def acha(r, *partes):
    for k in r:
        if all(p in k for p in partes):
            return r[k]
    return ""


# ---------------------------------------------------------------- CVM
def grupo_de(setor):
    s = norm(setor)
    if any(x in s for x in ("banco", "seguro", "intermed", "previd", "financeir")):
        return "fin"
    if any(x in s for x in ("energia", "saneamento", "agua")):
        return "util"
    if any(x in s for x in ("petr", "extra", "siderur", "metalur", "mineral", "papel", "celulose")):
        return "com"
    return "ind"


def ler_cadastro(z):
    """cad_cia_aberta.csv -> {cnpj: setor}"""
    out = {}
    for r in csv.DictReader(io.StringIO(z.decode("latin-1")), delimiter=";"):
        r = {norm(k): (v or "").strip() for k, v in r.items() if k}
        if r.get("cnpj_cia"):
            out[digitos(r["cnpj_cia"])] = r.get("setor_ativ", "")
    return out


def ler_tickers(z):
    """FCA valor mobiliario -> {ticker: cnpj}"""
    zf = zipfile.ZipFile(io.BytesIO(z))
    out = {}
    for nm in zf.namelist():
        if "valor_mobiliario" not in nm.lower():
            continue
        for r in leitor(zf, nm):
            cnpj = digitos(acha(r, "cnpj"))
            for tk in re.split(r"[;, ]+", acha(r, "codigo", "negoc").upper()):
                if re.fullmatch(r"[A-Z]{4}\d{1,2}", tk) and cnpj:
                    out[tk] = cnpj
    return out


def ler_dfp(z):
    """DFP anual -> {cnpj: {'con': {...}, 'ind': {...}}} com as contas que importam."""
    zf = zipfile.ZipFile(io.BytesIO(z))
    out = {}
    for nm in zf.namelist():
        n = nm.lower()
        kind = ("dre" if "_dre_" in n else "bpa" if "_bpa_" in n else "bpp" if "_bpp_" in n
                else "dfc" if "_dfc_mi_" in n or "_dfc_md_" in n else None)
        tag = "con" if "_con_" in n else "ind" if "_ind_" in n else None
        if not kind or not tag:
            continue
        for r in leitor(zf, nm):
            if norm(r.get("ordem_exerc")) != "ultimo":
                continue
            v = num(r.get("vl_conta"))
            if v is None:
                continue
            cd, ds = r.get("cd_conta", ""), norm(r.get("ds_conta"))
            # LPA (3.99.*) ja vem em reais/acao, mesmo quando a escala do
            # demonstrativo e "mil": nao multiplicar, senao P/L, P/VP, DY e
            # EV/EBITDA saem fora de escala (numero de acoes 1000x menor).
            if norm(r.get("escala_moeda")) == "mil" and not cd.startswith("3.99"):
                v *= 1000
            d = out.setdefault(digitos(r.get("cnpj_cia")), {"con": {}, "ind": {}})[tag]
            if kind == "dre":
                k = {"3.01": "rec", "3.05": "ebit", "3.11": "ll", "3.11.01": "llc",
                     "3.99.01.01": "lpa_on", "3.99.01.02": "lpa_pn"}.get(cd)
                if k:
                    d[k] = v
            elif kind == "bpa":
                k = {"1": "ativo", "1.01.01": "cx", "1.01.02": "apl"}.get(cd)
                if k:
                    d[k] = v
            elif kind == "bpp":
                if cd in ("2.01.04", "2.02.01"):
                    d["div"] = d.get("div", 0) + v
                elif cd.count(".") == 1 and ds.startswith("patrimonio liquido"):
                    d["pl"] = v
                elif cd.count(".") == 2 and "nao controlador" in ds:
                    d["min"] = v
            else:  # dfc
                d["dfc"] = True  # DFC presente: sem linha de dividendo = pagou 0
                if cd.startswith("6.01.01") and cd.count(".") == 3 and ("deprecia" in ds or "amortiza" in ds):
                    d["da"] = d.get("da", 0) + v
                if cd.startswith("6.03") and cd.count(".") == 2 and v < 0 and (
                        "dividendo" in ds or "juros sobre o capital" in ds):
                    d["dpag"] = d.get("dpag", 0) - v
    return out


def derivar(ctx, tk, banco=False):
    """Indicadores basicos de um ano fiscal. Retorna None se faltar o essencial."""
    d = ctx["con"] if ("ll" in ctx["con"] or "llc" in ctx["con"]) else ctx["ind"]
    ll = d.get("llc", d.get("ll"))
    on = tk[4:] == "3"
    lpa = d.get("lpa_on") if on else d.get("lpa_pn")
    if lpa is None:
        lpa = d.get("lpa_on", d.get("lpa_pn"))
    pl = d.get("pl")
    if ll is None or pl is None:
        return None
    pl -= d.get("min", 0)
    shares = ll / lpa if lpa and ll and ll / lpa > 0 else None
    ebit = d.get("ebit")
    nd = None if banco or d.get("div") is None and d.get("cx") is None else \
        d.get("div", 0) - d.get("cx", 0) - d.get("apl", 0)
    # Dividendos pagos: os da controladora (individual), que sao os que
    # chegam ao acionista da acao listada. O consolidado soma tambem os
    # pagos a minoritarios das controladas. Sem DFC individual, usa o
    # consolidado; com DFC individual e nenhuma linha de dividendo, e 0.
    ind = ctx.get("ind") or {}
    dpag = ind.get("dpag", 0) if ind.get("dfc") else d.get("dpag")
    return {"lpa": lpa, "ll": ll, "pl": pl, "rec": d.get("rec"), "ativo": d.get("ativo"),
            "ebitda": None if ebit is None else ebit + d.get("da", 0), "nd": nd,
            "dpag": dpag, "shares": shares}


def ler_itr(z):
    """ITR trimestral -> {cnpj: {'con': {dt_refer: dividendos pagos no ano}, 'ind': {...}}}."""
    zf = zipfile.ZipFile(io.BytesIO(z))
    out = {}
    for nm in zf.namelist():
        n = nm.lower()
        if "_dfc_mi_" not in n and "_dfc_md_" not in n:
            continue
        tag = "con" if "_con_" in n else "ind" if "_ind_" in n else None
        if not tag:
            continue
        for r in leitor(zf, nm):
            if norm(r.get("ordem_exerc")) != "ultimo":
                continue
            # Registra a presenca do DFC na data mesmo sem dividendo pago:
            # individual presente com 0 nao pode cair para o consolidado.
            d = out.setdefault(digitos(r.get("cnpj_cia")), {"con": {}, "ind": {}})[tag]
            dt = r.get("dt_refer", "")
            if dt:
                d.setdefault(dt, 0)
            cd, ds = r.get("cd_conta", ""), norm(r.get("ds_conta"))
            if not (cd.startswith("6.03") and cd.count(".") == 2 and
                    ("dividendo" in ds or "juros sobre o capital" in ds)):
                continue
            v = num(r.get("vl_conta"))
            if v is None or v >= 0:
                continue
            if norm(r.get("escala_moeda")) == "mil":
                v *= 1000
            d[dt] = d.get(dt, 0) - v
    return out


def dpag_ltm(itr_cia, dfp_dpag, ref):
    """Dividendos pagos nos 12 meses ate ref (AAAA-MM-DD), ou None sem base.

    LTM = ITR acumulado do ano ate o trimestre mais recente + DFP do ano
    anterior - ITR acumulado do mesmo trimestre do ano anterior.
    Serie individual primeiro (dividendos da controladora); o consolidado,
    que inclui minoritarios das controladas, so como reserva."""
    if not itr_cia:
        return None
    for tag in ("ind", "con"):
        serie = itr_cia.get(tag) or {}
        datas = [d for d in serie if d and d <= ref]
        if not datas:
            continue
        dt = max(datas)
        ano = int(dt[:4])
        anterior = f"{ano - 1}{dt[4:]}"
        if anterior in serie and dfp_dpag.get(ano - 1) is not None:
            return max(0.0, serie[dt] + dfp_dpag[ano - 1] - serie[anterior])
    return None


# ---------------------------------------------------------------- precos B3
def precos_arquivo(z, tickers, acc):
    zf = zipfile.ZipFile(io.BytesIO(z))
    with zf.open(zf.namelist()[0]) as f:
        for b in f:
            l = b.decode("latin-1")
            if l[:2] != "01" or l[24:27] != "010" or l[10:12] not in ("02", "14"):
                continue
            tk = l[12:24].strip()
            if tk not in tickers:
                continue
            dt, px = l[2:10], int(l[108:121]) / 100
            cur = acc.setdefault(tk, {})
            if l[2:8] not in cur or dt > cur[l[2:8]][0]:
                cur[l[2:8]] = (dt, px)


# ---------------------------------------------------------------- calculo
def ano_fiscal(ym):
    a, m = int(ym[:4]), int(ym[4:])
    return a - 1 if m >= 4 else a - 2


def multiplos(px, f, g, F, dpag=None):
    """Indicadores de preco para um preco e um ano fiscal."""
    out = {}
    sh = f["shares"]
    if f["lpa"] and f["lpa"] > 0:
        out["pl"] = px / f["lpa"]
    vpa = f["pl"] / sh if sh else None
    if vpa and vpa > 0:
        out["pvp"] = px / vpa
        roe = f["ll"] / f["pl"] if f["pl"] else None
        if roe and roe > 0:
            out["pvpadj"] = out["pvp"] / max(roe, 0.01)
    dp = f.get("dpag") if dpag is None else dpag
    if sh and dp is not None:
        out["dy"] = dp / sh / px
    eb = f["ebitda"]
    if g == "com":  # lucro medio de ate 5 anos: P/L de pico engana
        hist = [x["ebitda"] for a, x in F.items() if a <= f["ano"] and x["ebitda"] is not None][-5:]
        eb = mean(hist) if hist else None
    if sh and eb and eb > 0 and f["nd"] is not None:
        out["evebitda"] = (px * sh + f["nd"]) / eb
    return out


def barato(x, arr, menor_melhor, minimo=6):
    arr = [a for a in arr if a is not None]
    if x is None or len(arr) < minimo:
        return None
    if menor_melhor:
        r = sum(a > x for a in arr) + 0.5 * sum(a == x for a in arr)
    else:
        r = sum(a < x for a in arr) + 0.5 * sum(a == x for a in arr)
    return 100 * r / len(arr)


def clamp(x):
    return max(0.0, min(1.0, x))


def montar(universo, cnpj_de, setor_de, dfp, precos, spots, hoje=HOJE, itr=None):
    atual, hist_all = {}, {}
    ym_now = f"{hoje.year}{hoje.month:02d}"
    for tk in universo:
        c = cnpj_de.get(tk)
        if not c or tk not in spots or tk.endswith("11"):
            continue
        g = grupo_de(setor_de.get(c, ""))
        F = {}
        for a in sorted(dfp):
            if c in dfp[a]:
                f = derivar(dfp[a][c], tk, banco=(g == "fin"))
                if f:
                    f["ano"] = a
                    F[a] = f
        if not F:
            continue
        serie = {k: [] for k in IND[g]}
        dfp_dpag = {a: x.get("dpag") for a, x in F.items()}
        itr_cia = (itr or {}).get(c)
        pontos = sorted(precos.get(tk, {}).items())[-60:]
        for ym, (_, px) in pontos:
            fy = ano_fiscal(ym)
            ok = [a for a in F if a <= fy]
            if not ok:
                continue
            ref = f"{ym[:4]}-{ym[4:]}-28"
            m = multiplos(px, F[max(ok)], g, F, dpag=dpag_ltm(itr_cia, dfp_dpag, ref))
            for k in serie:
                serie[k].append(m.get(k))
        f0 = F[max(F)]
        cur = multiplos(spots[tk], f0, g, F, dpag=dpag_ltm(itr_cia, dfp_dpag, hoje.isoformat()))
        atual[tk] = {"g": g, "setor": norm(setor_de.get(c, "")), "F": F, "f0": f0, "cur": cur, "hist": serie}

    # pares: setor se houver 4+ papeis, senao o grupo
    por_setor, por_grupo = {}, {}
    for tk, d in atual.items():
        por_setor.setdefault(d["setor"], []).append(tk)
        por_grupo.setdefault(d["g"], []).append(tk)

    saida = {}
    for tk, d in atual.items():
        g, F, f0 = d["g"], d["F"], d["f0"]
        pares = por_setor[d["setor"]] if len(por_setor[d["setor"]]) >= 4 else por_grupo[g]
        pares = [p for p in pares if p != tk]
        sc, desc = [], {}
        for k in IND[g]:
            x = d["cur"].get(k)
            h = barato(x, d["hist"][k], MENOR_MELHOR[k])
            p = barato(x, [atual[q]["cur"].get(k) for q in pares], MENOR_MELHOR[k], minimo=3)
            v = [y for y in (h, p) if y is not None]
            if v:
                sc.append(mean(v))
            hv = [y for y in d["hist"][k] if y is not None]
            if x is not None and len(hv) >= 6 and median(hv):
                desc[k] = (x / median(hv) - 1) * 100
        preco = mean(sc) if sc else None

        anos = sorted(F)[-5:]
        roes = [F[a]["ll"] / F[a]["pl"] for a in anos if F[a]["pl"]]
        roe = roes[-1] if roes else None
        rec, ll = f0.get("rec"), f0["ll"]
        margem = ll / rec if rec else None
        consist = 100 * sum(F[a]["ll"] > 0 for a in anos) / len(anos)
        alvo_roe = 0.15 if g == "util" else 0.20
        partes = [100 * clamp(roe / alvo_roe)] if roe is not None else []
        if g != "fin" and margem is not None:
            partes.append(100 * clamp(margem / 0.15))
        partes.append(consist)
        qual = mean(partes)

        nd_eb = None
        if g == "fin":
            solid = 100 * clamp((f0["pl"] / f0["ativo"] - 0.03) / 0.05) if f0.get("ativo") else None
        else:
            eb, nd = f0["ebitda"], f0["nd"]
            if nd is None:
                solid = None
            elif nd <= 0:
                solid, nd_eb = 100.0, 0.0
            elif eb and eb > 0:
                nd_eb = nd / eb
                solid = 100 * clamp(1 - nd_eb / (6 if g == "util" else 4))
            else:
                solid, nd_eb = 0.0, 99.0

        # travas contra "barata armadilha"
        trav = []
        if any(F[a]["ll"] < 0 for a in sorted(F)[-2:]):
            trav.append("prejuízo recente")
        if g not in ("util", "fin") and nd_eb is not None and nd_eb > 3.5:
            trav.append("dívida líquida/EBITDA " + ("negativo" if nd_eb >= 99 else f"{nd_eb:.1f}x".replace(".", ",")) + " (acima de 3,5x)")
        if len(roes) >= 3 and all(r < 0.05 for r in roes[-3:]):
            trav.append("ROE abaixo de 5% há 3 anos")

        pesos = [(0.5, preco), (0.3, qual), (0.2, solid)]
        usados = [(w, v) for w, v in pesos if v is not None]
        if preco is None or len(usados) < 2:
            continue
        nota = sum(w * v for w, v in usados) / sum(w for w, _ in usados)
        if trav:
            nota = min(nota, 39)  # trava: vai para a faixa vermelha mesmo com preco baixo

        melhor = None
        for k, dif in desc.items():
            bom = dif if not MENOR_MELHOR[k] else -dif
            if bom >= 15 and (melhor is None or bom > melhor[1]):
                melhor = (k, bom, dif)
        frase = None
        if melhor:
            k, bom, _ = melhor
            frase = f"{NOME[k]} {bom:.0f}% " + ("acima" if k == "dy" else "abaixo") + " do histórico"
        if trav:
            mot = (frase + ", mas " if frase else "Atenção: ") + "; ".join(trav)
        elif frase:
            mot = f"{frase}; qualidade {qual:.0f}, solidez {'n/d' if solid is None else format(solid, '.0f')}"
        else:
            mot = f"Múltiplos perto do histórico; qualidade {qual:.0f}, solidez {'n/d' if solid is None else format(solid, '.0f')}"
        saida[tk] = {"n": round(nota), "p": round(preco), "q": round(qual),
                     "s": None if solid is None else round(solid), "g": g, "t": trav, "m": mot,
                     "i": {k: round(v, 2) for k, v in d["cur"].items()}}
    return saida


# ---------------------------------------------------------------- execucao
def main():
    mk = json.loads((RAIZ / "data" / "market.json").read_text())
    spots, universo = mk["spots"], sorted(mk["spots"])
    print(f"{len(universo)} acoes com opcoes")

    z = baixar(CVM + "CAD/DADOS/cad_cia_aberta.csv")
    setor_de = ler_cadastro(z) if z else {}
    cnpj_de = {}
    for ano in (HOJE.year, HOJE.year - 1, HOJE.year - 2):
        z = baixar(f"{CVM}DOC/FCA/DADOS/fca_cia_aberta_{ano}.zip")
        if z:
            for tk, c in ler_tickers(z).items():
                cnpj_de.setdefault(tk, c)
    manual = RAIZ / "data" / "mapa_tickers.json"  # ajustes manuais: {"PETR4": "33000167000101"}
    if manual.exists():
        cnpj_de.update(json.loads(manual.read_text()))
    print(f"cadastro: {len(setor_de)} empresas; tickers mapeados: {len(cnpj_de)}")

    dfp = {}
    for ano in range(HOJE.year - 6, HOJE.year):
        z = baixar(f"{CVM}DOC/DFP/DADOS/dfp_cia_aberta_{ano}.zip")
        if z:
            dfp[ano] = ler_dfp(z)
            print(f"DFP {ano}: {len(dfp[ano])} empresas")

    itr = {}
    for ano in range(HOJE.year - 5, HOJE.year + 1):
        z = baixar(f"{CVM}DOC/ITR/DADOS/itr_cia_aberta_{ano}.zip")
        if z:
            for c, tags in ler_itr(z).items():
                d = itr.setdefault(c, {"con": {}, "ind": {}})
                for tag in ("con", "ind"):
                    d[tag].update(tags.get(tag, {}))
            print(f"ITR {ano} ok")

    precos = {}
    tks = set(universo)
    for ano in range(HOJE.year - 5, HOJE.year):
        z = baixar(f"{B3}COTAHIST_A{ano}.ZIP")
        if z:
            precos_arquivo(z, tks, precos)
            print(f"precos {ano} ok")
    for mes in range(1, HOJE.month):
        z = baixar(f"{B3}COTAHIST_M{mes:02d}{HOJE.year}.ZIP")
        if z:
            precos_arquivo(z, tks, precos)

    saida = montar(universo, cnpj_de, setor_de, dfp, precos, {k: v for k, v in spots.items()}, itr=itr)
    if not saida:
        sys.exit("Nenhuma acao recebeu nota: confira os downloads da CVM/B3 acima.")
    sem = [t for t in universo if t not in saida]
    (RAIZ / "data" / "fundamentos.json").write_text(json.dumps(
        {"date": HOJE.isoformat(), "acoes": saida}, ensure_ascii=False, separators=(",", ":")))
    print(f"{len(saida)} acoes com nota; {len(sem)} sem dados: {', '.join(sem[:40])}")


if __name__ == "__main__":
    main()
