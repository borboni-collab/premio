"""Baixa o COTAHIST diario da B3 (gratis, fechamento) e gera data/market.json."""
import io, json, re, sys, zipfile, urllib.request, urllib.error
from datetime import date, datetime, timedelta
from pathlib import Path

BASE = "https://bvmf.bmfbovespa.com.br/InstDados/SerHist/"
OUT = Path(__file__).resolve().parent.parent / "data" / "market.json"
MIN_NEGOCIOS, MAX_DIAS = 10, 75

def baixar(d):
    url = f"{BASE}COTAHIST_D{d:%d%m%Y}.ZIP"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return None
        raise

def _estilos_do_dia(d, codigos):
    """Estilo de exercicio (A=americana, E=europeia) de cada opcao, do
    cadastro de instrumentos da B3 (IN{aammdd}.zip, BVBG.028). O COTAHIST
    nao traz essa informacao. Se o arquivo nao vier, devolve {} e o app
    segue sem estilo (nao quebra a atualizacao de precos)."""
    url = f"https://www.b3.com.br/pesquisapregao/download?filelist=IN{d:%y%m%d}.zip"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            bruto = r.read()
    except Exception as e:
        print(f"aviso: sem cadastro de instrumentos ({e})")
        return {}
    pat = re.compile(rb"<TckrSymb>([^<]+)</TckrSymb>\s*<ExrcPric[^>]*>[^<]*</ExrcPric>\s*<OptnStyle>(AMER|EURO)</OptnStyle>")
    achados = {}
    try:
        with zipfile.ZipFile(io.BytesIO(bruto)) as z1:
            interno = z1.read(z1.namelist()[0])  # zip dentro de zip
        with zipfile.ZipFile(io.BytesIO(interno)) as z2:
            nome = sorted(z2.namelist())[-1]  # snapshot mais recente do pregao
            with z2.open(nome) as fh:
                buf = b""
                while True:
                    pedaco = fh.read(1 << 20)
                    if not pedaco:
                        break
                    buf += pedaco
                    for cod, estilo in pat.findall(buf):
                        cod = cod.decode()
                        if cod in codigos:
                            achados[cod] = "A" if estilo == b"AMER" else "E"
                    buf = buf[-500:]
    except Exception as e:
        print(f"aviso: nao consegui ler o cadastro de instrumentos ({e})")
        return {}
    return achados

def f(l, a, b):  # posicoes do layout oficial (base 1, inclusivas)
    return l[a - 1:b]

def parse(texto, hoje):
    acoes, ops = {}, []
    for l in texto.splitlines():
        if not l.startswith("01") or len(l) < 210:
            continue
        cod, mercado, bdi = f(l, 13, 24).strip(), f(l, 25, 27), f(l, 11, 12)
        ult, vol_fin = int(f(l, 109, 121)) / 100, int(f(l, 171, 188)) / 100
        neg = int(f(l, 148, 152))
        if mercado == "010" and bdi in ("02", "14") and ult > 0:
            acoes[cod] = (ult, vol_fin)
        elif mercado in ("070", "080") and ult > 0 and neg >= MIN_NEGOCIOS:
            venc = datetime.strptime(f(l, 203, 210), "%Y%m%d").date()
            if 0 < (venc - hoje).days <= MAX_DIAS:
                ops.append((cod, "C" if mercado == "070" else "P", int(f(l, 189, 201)) / 100, venc.isoformat(), ult, neg))
    base = {}  # prefixo de 4 letras -> acao mais negociada
    for c, (_, v) in acoes.items():
        if c[:4] not in base or v > acoes[base[c[:4]]][1]:
            base[c[:4]] = c
    chain, usados = [], set()
    for cod, t, k, venc, prem, neg in ops:
        u = base.get(cod[:4])
        if u:
            chain.append([cod, u, t, k, venc, prem, neg]); usados.add(u)
    return {"spots": {u: acoes[u][0] for u in sorted(usados)}, "chain": chain}

def estilos(d, codigos):
    """Trava: se o cadastro do dia falhar ou vier quase vazio, tenta de
    novo e depois usa o cadastro dos pregoes anteriores (o estilo de uma
    serie nao muda de um dia para o outro), preenchendo so o que falta.
    Sem isso, uma falha da B3 publica o mapa vazio e os cartoes voltam a
    "A confirmar". Precos nunca sao afetados."""
    achados = {}
    dia, tentativas = d, 0
    while tentativas < 5 and len(achados) < 0.95 * len(codigos):
        if dia.weekday() <= 4:
            novos = _estilos_do_dia(dia, codigos - set(achados))
            if novos:
                achados.update(novos)
                print(f"estilos: {len(novos)} do cadastro de {dia} "
                      f"(total {len(achados)}/{len(codigos)})")
                tentativas += 1
                dia -= timedelta(days=1)
            elif dia == d and tentativas == 0:
                tentativas += 1  # uma nova tentativa no cadastro do dia
            else:
                tentativas += 1
                dia -= timedelta(days=1)
        else:
            dia -= timedelta(days=1)
    return achados


if __name__ == "__main__":
    hoje = date.today()
    for i in range(0, 12):
        d = hoje - timedelta(days=i)
        if d.weekday() > 4:
            continue
        z = baixar(d)
        if z:
            break
    else:
        sys.exit("Nao encontrei o arquivo COTAHIST dos ultimos dias (a B3 pode ter mudado a URL).")
    with zipfile.ZipFile(io.BytesIO(z)) as zf:
        texto = zf.read(zf.namelist()[0]).decode("latin-1")
    m = parse(texto, d)
    if not m["chain"]:
        sys.exit("Arquivo lido, mas sem opcoes: confira o layout.")
    m["styles"] = estilos(d, {o[0] for o in m["chain"]})
    m["date"] = d.isoformat()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(m, separators=(",", ":")))
    print(f"{d}: {len(m['spots'])} ativos, {len(m['chain'])} opcoes, {len(m['styles'])} estilos")

