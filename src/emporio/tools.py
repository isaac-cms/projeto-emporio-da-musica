"""Tools the LLM can call. All business rules live here (deterministic, testable),
so the model only decides *which* tool to call and how to phrase the answer."""
import json
import re
from datetime import date, datetime, timedelta

from . import config, policies
from .data import digits, load, norm

PIX_DISCOUNT = 0.05
STATUS_PT = {
    "delivered": "entregue",
    "shipped": "enviado (em transporte)",
    "confirmed": "confirmado (pagamento aprovado, aguardando despacho)",
    "pending": "pendente (aguardando confirmação de pagamento)",
    "cancelled": "cancelado",
}
PRODUCT_STATUS_PT = {"active": "ativo", "discontinued": "descontinuado", "coming_soon": "em breve"}
HOURS = {0: (9, 18), 1: (9, 18), 2: (9, 18), 3: (9, 18), 4: (9, 18), 5: (9, 13)}  # Mon..Sat
WEEKDAYS = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def brl(v: float) -> str:
    return f"R$ {v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------------------------------------------------------- products
def _price_info(p: dict, promos: dict) -> dict:
    promo = promos.get(p["id"])
    info = {"preco_tabela": brl(p["price"])}
    if promo:
        final = round(p["price"] * (1 - promo["percent"] / 100), 2)
        info.update(
            promocao_ativa=f'{promo["name"]}: {promo["percent"]:g}% de desconto',
            preco_promocional=brl(final),
            observacao_pix="Desconto de 5% do PIX NÃO se aplica a preço promocional (política 6.2).",
            _final=final,
        )
    else:
        pix = round(p["price"] * (1 - PIX_DISCOUNT), 2)
        info.update(preco_no_pix_5_por_cento=brl(pix), _final=p["price"])
    return info


def _availability(p: dict) -> str:
    if p["status"] == "discontinued":
        return "descontinuado (não faz mais parte do catálogo)"
    if p["status"] == "coming_soon":
        return "em breve (ainda não disponível para venda)"
    if p["stock"] <= 0:
        return "esgotado no momento"
    return f"disponível ({p['stock']} em estoque)"


def _sellable(p: dict) -> bool:
    return p["status"] == "active" and p["stock"] > 0


def _view(p: dict, promos: dict, full: bool = False) -> dict:
    info = _price_info(p, promos)
    info.pop("_final")
    out = {"id": p["id"], "nome": p["name"], "categoria": p["category"],
           "disponibilidade": _availability(p), **info}
    if full:
        out["descricao"] = p["description"]
        out["especificacoes"] = p["specs"]
    return out


def _haystack(p: dict) -> str:
    return norm(" ".join([p["name"], p["category"], p["description"],
                          " ".join(str(v) for v in p["specs"].values())]))


def _match_score(query_tokens: list[str], p: dict) -> float:
    hay = _haystack(p)
    name = norm(p["name"])
    hits = sum(1 for t in query_tokens if t in hay)
    name_hits = sum(1 for t in query_tokens if t in name)
    return hits + name_hits  # name matches weigh double


def _tokenize(q: str) -> list[str]:
    stop = {"de", "da", "do", "um", "uma", "o", "a", "e", "para", "com", "que", "quero", "tem", "voces", "algum"}
    toks = [t for t in norm(q).replace("-", " ").split() if t not in stop and len(t) > 1]
    # crude singularisation so "violoes"/"violao" and "guitarras"/"guitarra" match
    return [t[:-3] + "o" if t.endswith("oes") else t.rstrip("s") if len(t) > 4 else t for t in toks]


ACCESSORY = re.compile(r"\b(palhetas?|cabos?|pedais|pedal|amplificador(es)?|amp|cases?|capas?|afinador(es)?|"
                       r"pedestal|suporte|correia)\b|(?<!\d )(?<!\d)\bcordas?\b")


def buscar_produtos(consulta: str = "", categoria: str = "", preco_min: float | None = None,
                    preco_max: float | None = None, apenas_disponiveis: bool = True,
                    limite: int = 8) -> dict:
    d = load()
    if ACCESSORY.search(norm(consulta)):
        return {"total_encontrado": 0, "produtos": [],
                "aviso": "Parece um pedido de ACESSÓRIO (cordas, cabos, palhetas, pedais, amplificadores, cases...). "
                         "A loja vende exclusivamente instrumentos musicais (política 7.1): redirecione com educação e "
                         "ofereça instrumentos; sugerir lojas parceiras só se souber de alguma (não invente nomes)."}
    toks = _tokenize(consulta)
    cat = norm(categoria).rstrip("s") if categoria else ""
    cat = cat[:-2] + "o" if cat.endswith("oe") else cat
    matches = []
    for p in d["products"].values():
        if cat and cat not in norm(p["category"]):
            continue
        if toks:
            score = _match_score(toks, p)
            need = len(toks) if len(toks) <= 2 else max(2, round(len(toks) * 0.6))
            if sum(1 for t in toks if t in _haystack(p)) < need:
                continue
        else:
            score = 0
        final = _price_info(p, d["promos"])["_final"]
        if preco_min is not None and final < preco_min:
            continue
        if preco_max is not None and final > preco_max:
            continue
        matches.append((score, final, p))
    matches.sort(key=lambda x: (-x[0], x[1]))
    sellable = [m for m in matches if _sellable(m[2])]
    others = [m for m in matches if not _sellable(m[2])]
    shown = sellable if apenas_disponiveis else sellable + others
    result = {
        "total_encontrado": len(shown),
        "produtos": [_view(p, d["promos"]) for _, _, p in shown[: max(1, min(limite, 15))]],
        "nota_preco": "Filtros de preço usam o preço final (promocional, se houver).",
    }
    if apenas_disponiveis and others:
        result["correspondencias_indisponiveis"] = [
            {"nome": p["name"], "disponibilidade": _availability(p)} for _, _, p in others[:5]
        ]
    if not shown and not others:
        result["aviso"] = ("Nenhum produto encontrado. Lembre: a loja vende só instrumentos; "
                           "o catálogo atual tem guitarras, baixos, baterias/percussão, teclados, violões e ukuleles.")
    return result


def detalhes_produto(produto: str) -> dict:
    d = load()
    if str(produto).strip().isdigit() and int(produto) in d["products"]:
        return _view(d["products"][int(produto)], d["promos"], full=True)
    toks = _tokenize(produto)
    ranked = sorted(((_match_score(toks, p), p) for p in d["products"].values()), key=lambda x: -x[0])
    ranked = [(s, p) for s, p in ranked if s >= max(1, len(toks))]
    if not ranked:
        return {"erro": "Produto não encontrado no catálogo.", "sugestao": "Use buscar_produtos para opções parecidas."}
    top = ranked[0][0]
    best = [p for s, p in ranked if s == top][:3]
    if len(best) > 1:
        return {"ambiguo": True, "candidatos": [_view(p, d["promos"]) for p in best]}
    return _view(best[0], d["promos"], full=True)


# ------------------------------------------------------------------ orders
def _verify(order_id, contato: str):
    d = load()
    try:
        order = d["orders"].get(int(str(order_id).strip().lstrip("#")))
    except (ValueError, TypeError):
        return None, None
    if not order:
        return None, None
    cust = d["customers"][int(order["customer_id"])]
    c = (contato or "").strip().lower()
    ok = bool(c) and (c == cust["email"].lower() or
                      (len(digits(c)) >= 8 and digits(cust["phone"]).endswith(digits(c)[-11:])))
    return (order, cust) if ok else (None, None)


NOT_VERIFIED = {"erro": "Não foi possível localizar um pedido com esses dados. "
                        "Peça ao cliente para conferir o número do pedido e o e-mail ou telefone do cadastro. "
                        "Não revele qual dos dados falhou nem detalhes de outros pedidos."}


def consultar_pedido(numero_pedido: str, email_ou_telefone: str) -> dict:
    order, cust = _verify(numero_pedido, email_ou_telefone)
    if not order:
        return NOT_VERIFIED
    d = load()
    itens = [{"produto": d["products"][i["product_id"]]["name"], "quantidade": i["quantity"]}
             for i in d["items"].get(int(order["order_id"]), [])]
    out = {
        "cliente_primeiro_nome": cust["name"].split()[0],
        "pedido": int(order["order_id"]),
        "data_pedido": order["order_date"],
        "status": STATUS_PT.get(order["status"], order["status"]),
        "itens": itens,
        "total": brl(float(order["total_brl"])),
        "pagamento": order["payment_method"].replace("_", " "),
    }
    if order["tracking_code"]:
        out["codigo_rastreamento"] = order["tracking_code"]
    if order["estimated_delivery"]:
        out["previsao_entrega"] = order["estimated_delivery"]
    if order["notes"]:
        out["observacoes"] = order["notes"]
    if order["status"] in ("pending", "confirmed") :
        out["aviso"] = "Ainda sem código de rastreamento: ele é enviado por e-mail/WhatsApp quando o pedido é despachado."
    return out


def avaliar_devolucao(numero_pedido: str, email_ou_telefone: str, tipo: str) -> dict:
    """tipo: arrependimento | defeito | preferencia"""
    order, cust = _verify(numero_pedido, email_ou_telefone)
    if not order:
        return NOT_VERIFIED
    tipo = norm(tipo)
    janela = {"arrependimento": 7, "preferencia": 7, "defeito": 30}.get(tipo)
    if janela is None:
        return {"erro": "tipo deve ser: arrependimento, defeito ou preferencia"}
    status = order["status"]
    base = {"pedido": int(order["order_id"]), "tipo": tipo, "status_pedido": STATUS_PT.get(status, status)}
    if status != "delivered":
        base["elegivel"] = None
        base["explicacao"] = ("Pedido ainda não foi entregue/está cancelado: o prazo de devolução só conta a partir do "
                              "recebimento. Não prometa cancelamento; oriente e, se necessário, encaminhe à equipe.")
        return base
    # The dataset has no real delivery date: we use estimated_delivery as a proxy (documented assumption).
    entrega = date.fromisoformat(order["estimated_delivery"])
    dias = (config.now().date() - entrega).days
    limite = entrega + timedelta(days=janela)
    base.update(
        data_entrega_considerada=order["estimated_delivery"],
        aviso_dados="A data real de recebimento não consta no sistema; foi usada a previsão de entrega como aproximação.",
        dias_desde_entrega=dias,
        prazo_dias=janela,
        prazo_final=limite.isoformat(),
        elegivel_pelo_prazo=dias <= janela,
        condicoes=["Embalagem original, sem sinais de uso, com acessórios e manuais"] if tipo != "defeito"
        else ["Defeito de fabricação (mau uso, queda, umidade e modificações não são cobertos)"],
    )
    if tipo == "arrependimento":
        base["beneficios"] = "Reembolso na forma de pagamento original em até 10 dias úteis; frete de devolução por conta da loja."
    if not base["elegivel_pelo_prazo"]:
        if tipo == "defeito":
            base["alternativa"] = ("Após 30 dias da compra, acionar a garantia do fabricante (a loja pode intermediar). "
                                   "O manual também cita garantia legal de 90 dias contra defeitos (seção 8.1): "
                                   "há inconsistência entre 4.2 e 8.1 — encaminhe à equipe para confirmar.")
        else:
            base["alternativa"] = "Fora do prazo de 7 dias; se houver defeito de fabricação, vale a regra de defeito."
    return base


# ------------------------------------------------------------- store/policy
def buscar_politicas(consulta: str) -> dict:
    res = policies.search(consulta, k=3)
    if not res:
        return {"resultados": [], "aviso": "Nada encontrado no manual. Não invente: diga que vai confirmar com a equipe."}
    return {"resultados": res}


def status_loja() -> dict:
    n = config.now()
    wd = n.weekday()
    hours = HOURS.get(wd)
    aberto = bool(hours and hours[0] <= n.hour + n.minute / 60 < hours[1])
    # next opening
    probe = n
    for _ in range(8):
        h = HOURS.get(probe.weekday())
        if h:
            opening = probe.replace(hour=h[0], minute=0, second=0, microsecond=0)
            if opening > n:
                break
        probe = (probe + timedelta(days=1)).replace(hour=0, minute=0)
    return {
        "agora": f"{WEEKDAYS[wd]}, {n:%d/%m/%Y %H:%M} (horário de Campo Grande)",
        "loja_aberta_agora": aberto,
        "proxima_abertura": f"{WEEKDAYS[opening.weekday()]}, {opening:%d/%m} às {opening:%H:%M}" if not aberto else None,
        "horarios": "Seg–Sex 09:00–18:00; Sáb 09:00–13:00; Dom e feriados fechado (feriados nacionais/locais não são verificados automaticamente).",
        "endereco": "Rua 14 de Maio, 3200 — Centro, Campo Grande/MS, CEP 79202-333",
        "contato": "Telefone/WhatsApp (67) 3341-4444 e e-mail contato@emporiodamusica.com.br (o manual cita também (67) 3321-4500 para WhatsApp — divergência a confirmar).",
    }


def calcular_parcelamento(valor: float) -> dict:
    valor = float(valor)
    opcoes = []
    for n in range(1, 13):
        minimo = 0 if n == 1 else 50 if n <= 3 else 80 if n <= 6 else 100
        if n == 1 or valor / n >= minimo:
            opcoes.append({"parcelas": n, "valor_parcela": brl(valor / n)})
    return {
        "valor": brl(valor),
        "max_parcelas_sem_juros": opcoes[-1]["parcelas"],
        "opcoes": [opcoes[0], opcoes[-1]] if len(opcoes) > 2 else opcoes,
        "pix_5_por_cento": brl(round(valor * (1 - PIX_DISCOUNT), 2)),
        "regras": "2–3x: parcela ≥ R$50; 4–6x: ≥ R$80; 7–12x: ≥ R$100; PIX 5% só em preço de tabela (não promocional). "
                  "Obs.: a tabela da seção 3 cita parcela mínima de R$100 para todo crédito — a seção 3.1 (mais específica) foi usada.",
    }


def calcular_frete(cidade: str, valor_pedido: float) -> dict:
    if norm(cidade) in {"campo grande", "campo grande ms"}:
        gratis = float(valor_pedido) > 500
        return {"modalidade": "motoboy próprio (região metropolitana)", "prazo": "1 a 3 dias úteis",
                "frete": "grátis" if gratis else "R$ 35,00 (taxa fixa)",
                "regra": "Frete grátis para pedidos acima de R$ 500,00"}
    return {"modalidade": "Correios (PAC/SEDEX) ou Jadlog (.package)",
            "prazos": "PAC 5–12 dias úteis; SEDEX 2–5; Jadlog 3–8",
            "frete": "calculado pelo CEP, peso e dimensões no fechamento do pedido — não há valor fixo no manual",
            "observacao": "Instrumentos de grande porte podem ter cotação individual. Só Campo Grande está confirmada como "
                          "região metropolitana de entrega por motoboy."}


# ---------------------------------------------------------------- registry
def _fn(name, desc, props, required=()):
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props, "required": list(required)}}}


S = lambda d: {"type": "string", "description": d}
N = lambda d: {"type": "number", "description": d}

SCHEMAS = [
    _fn("buscar_produtos", "Busca produtos no catálogo (preço, estoque, promoções). Use SEMPRE antes de falar de preço ou disponibilidade.",
        {"consulta": S("Texto livre: marca, modelo, tipo (ex: 'violão aço', 'Yamaha')"),
         "categoria": S("Categoria: guitarras, baixos, baterias, teclados, violões, ukuleles, sopro, cordas"),
         "preco_min": N("Preço final mínimo em R$"), "preco_max": N("Preço final máximo em R$"),
         "apenas_disponiveis": {"type": "boolean", "description": "Padrão true: só itens à venda com estoque"}}),
    _fn("detalhes_produto", "Detalhes completos de UM produto (nome ou id): preço, promoção, estoque, especificações.",
        {"produto": S("Nome (ex: 'Takamine GD20') ou id")}, ["produto"]),
    _fn("consultar_pedido", "Status, itens, rastreio e previsão de um pedido. Exige número do pedido E e-mail ou telefone do cadastro (verificação de identidade/LGPD).",
        {"numero_pedido": S("Número do pedido"), "email_ou_telefone": S("E-mail ou telefone do cliente cadastrado")},
        ["numero_pedido", "email_ou_telefone"]),
    _fn("avaliar_devolucao", "Verifica elegibilidade de devolução/troca de um pedido segundo as políticas (prazos calculados).",
        {"numero_pedido": S("Número do pedido"), "email_ou_telefone": S("E-mail ou telefone do cadastro"),
         "tipo": {"type": "string", "enum": ["arrependimento", "defeito", "preferencia"]}},
        ["numero_pedido", "email_ou_telefone", "tipo"]),
    _fn("buscar_politicas", "Busca no manual de políticas: trocas, devoluções, pagamento, frete, garantia, promoções, escopo, tom de atendimento.",
        {"consulta": S("Pergunta ou palavras-chave")}, ["consulta"]),
    _fn("status_loja", "Horário atual, se a loja está aberta, próximo horário de abertura, endereço e contatos.", {}),
    _fn("calcular_parcelamento", "Calcula parcelamento máximo sem juros e preço no PIX para um valor.",
        {"valor": N("Valor em R$")}, ["valor"]),
    _fn("calcular_frete", "Regra de frete/prazo para uma cidade e valor de pedido.",
        {"cidade": S("Cidade de entrega"), "valor_pedido": N("Valor do pedido em R$")}, ["cidade", "valor_pedido"]),
]

REGISTRY = {f.__name__: f for f in (buscar_produtos, detalhes_produto, consultar_pedido, avaliar_devolucao,
                                    buscar_politicas, status_loja, calcular_parcelamento, calcular_frete)}


def dispatch(name: str, arguments: str | dict) -> str:
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else arguments
        fn = REGISTRY[name]
        return json.dumps(fn(**(args or {})), ensure_ascii=False)
    except KeyError:
        return json.dumps({"erro": f"ferramenta desconhecida: {name}"})
    except Exception as e:  # never crash the chat loop because of a bad tool call
        return json.dumps({"erro": f"falha ao executar {name}: {type(e).__name__}: {e}"}, ensure_ascii=False)
