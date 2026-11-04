import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
os.environ["NOW_OVERRIDE"] = "2026-02-20T10:00:00"  # a Friday

from emporio import agent as agent_mod, policies, tools  # noqa: E402


def test_policy_retrieval_routes_sections():
    assert policies.search("me arrependi da compra, posso devolver")[0]["section"].startswith("4")
    assert policies.search("horário de sábado")[0]["section"] == "2"
    assert policies.search("aceitam pix?")[0]["section"] == "3"


def test_accessories_are_out_of_scope():
    r = tools.buscar_produtos(consulta="corda de violão")
    assert r["total_encontrado"] == 0 and "ACESSÓRIO" in r["aviso"]
    assert tools.buscar_produtos(consulta="violão 7 cordas")["total_encontrado"] > 0


def test_price_filter_and_availability():
    r = tools.buscar_produtos(categoria="violões", preco_max=1000)
    assert r["total_encontrado"] > 0
    assert all(float(p["preco_tabela"][3:].replace(".", "").replace(",", ".")) <= 1000 or "preco_promocional" in p
               for p in r["produtos"])
    out = tools.detalhes_produto("Giannini GF-3D")
    assert "esgotado" in out["disponibilidade"]
    assert "descontinuado" in tools.detalhes_produto("Shelby SN-7C")["disponibilidade"]


def test_promo_blocks_pix_discount():
    out = tools.detalhes_produto("94")  # product 94 has an active 8% promo
    assert "preco_promocional" in out and "preco_no_pix_5_por_cento" not in out


def test_order_requires_identity():
    assert "erro" in tools.consultar_pedido("8", "outro@email.com")
    ok = tools.consultar_pedido("8", "anacarol.ferreira@coldmail.com")
    assert ok["status"].startswith("enviado") and ok["codigo_rastreamento"]
    assert "erro" in tools.consultar_pedido("8", "")
    assert tools.consultar_pedido("2", "(67) 99654-7821").get("erro")  # phone of another customer


def test_return_window():
    within = tools.avaliar_devolucao("7", "leticia.rocha@jmail.com", "arrependimento")
    assert within["elegivel_pelo_prazo"] is True and within["prazo_dias"] == 7
    late = tools.avaliar_devolucao("4", "lucas.mendes@jmail.com", "arrependimento")
    assert late["elegivel_pelo_prazo"] is False
    assert tools.avaliar_devolucao("8", "anacarol.ferreira@coldmail.com", "arrependimento")["elegivel"] is None


def test_installments_and_shipping():
    assert tools.calcular_parcelamento(5999)["max_parcelas_sem_juros"] == 12
    assert tools.calcular_parcelamento(349.9)["max_parcelas_sem_juros"] == 4
    assert tools.calcular_frete("Campo Grande", 500)["frete"].startswith("R$ 35")
    assert tools.calcular_frete("Campo Grande", 500.01)["frete"] == "grátis"


def test_store_status_open_and_closed():
    assert tools.status_loja()["loja_aberta_agora"] is True  # Friday 10:00
    os.environ["NOW_OVERRIDE"] = "2026-02-22T10:00:00"  # Sunday
    s = tools.status_loja()
    os.environ["NOW_OVERRIDE"] = "2026-02-20T10:00:00"
    assert s["loja_aberta_agora"] is False and "segunda" in s["proxima_abertura"]


def test_dispatch_never_raises():
    assert "erro" in json.loads(tools.dispatch("nao_existe", "{}"))
    assert "erro" in json.loads(tools.dispatch("buscar_produtos", "{bad json"))


class FakeClient:
    """Scripted LLM: first asks for a tool, then answers using its result."""
    def __init__(self):
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        self.calls = 0

    def _create(self, **kw):
        self.calls += 1
        if self.calls == 1:
            call = SimpleNamespace(id="c1", function=SimpleNamespace(
                name="detalhes_produto", arguments=json.dumps({"produto": "Takamine GD20"})))
            msg = SimpleNamespace(content=None, tool_calls=[call])
        else:
            tool_msg = [m for m in kw["messages"] if m["role"] == "tool"][-1]
            msg = SimpleNamespace(content="Preço: " + json.loads(tool_msg["content"])["preco_tabela"], tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])


def test_agent_loop_runs_tools_and_returns_answer():
    a = agent_mod.Agent("t", client=FakeClient(), persist=False)
    out = a.reply("quanto custa o Takamine GD20?")
    assert "2.199,00" in out and a.trace[0]["tool"] == "detalhes_produto"
    assert [m["role"] for m in a.messages] == ["user", "assistant", "tool", "assistant"]
