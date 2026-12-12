"""
Composição de cartas: encontra cartas isoladas ou combinações de cartas
(da MESMA administradora e do MESMO prefixo de código, ex.: "WB") que atendam ao
crédito desejado sem ultrapassar a entrada disponível do cliente.

Regras:
- Soma dos créditos entre o valor desejado e o valor desejado + folga (%).
- Soma das entradas <= entrada disponível + folga de entrada (%; padrão 0 = teto rígido).
  Com entrada_max=None não há teto de entrada: só o crédito é considerado.
- Cartas novas: a entrada de cada opção é o valor informado pelo usuário (entrada_fixa), e o
  teto vale para a soma dos LANCES MÍNIMOS das cartas (coluna_entrada="lance_min"): a
  entrada informada precisa ser igual ou maior que essa soma (salvo folga de entrada).
- Cartas sem prefixo no código só entram como opção isolada (não dá para garantir a junção),
  a menos que combinar_sem_prefixo=True (cartas novas: junção dentro da administradora).
"""
from __future__ import annotations

import heapq
from itertools import count

import numpy as np
import pandas as pd

CRITERIOS = {
    "Menor % de entrada": "pct_entrada",
    "Menor entrada total": "entrada",
    "Menor custo total / crédito": "custo_credito",
    "Menor parcela total": "parcela",
    "Menos cartas": "n_cartas",
}


def _metricas(g: pd.DataFrame) -> dict:
    cred = g["credito"].sum()
    ent = g["entrada"].sum()
    saldo = g["saldo_devedor"].sum()
    transf = g["transferencia_valor"].sum()
    custo = ent + saldo + transf
    pmin, pmax = g["prazo"].min(), g["prazo"].max()
    extras = {}
    if "lance_min" in g:
        extras["lance_min"] = g["lance_min"].sum(min_count=1)
    return {
        "n_cartas": len(g),
        "credito": cred,
        "entrada": ent,
        "pct_entrada": ent / cred,
        "parcela": g["parcela"].sum(),
        "prazo": f"{pmin}" if pmin == pmax else f"{pmin} a {pmax}",
        "saldo_devedor": saldo,
        "transferencia": transf,
        "transf_a_consultar": bool(g["transferencia_valor"].isna().any()),
        "custo_total": custo,
        "custo_credito": custo / cred,
        **extras,
    }


def _chave(m: dict, criterio: str) -> tuple:
    # menor é melhor; desempates: % entrada, nº de cartas, parcela
    # (nas cartas novas a entrada é a mesma em todas as opções, então a % de entrada é
    # entrada informada / crédito: desempata favorecendo as opções com mais crédito)
    return (m[criterio], m["pct_entrada"], m["n_cartas"], m["parcela"])


def compor_cartas(
    df: pd.DataFrame,
    segmento: str,
    entrada_max: float | None,
    credito_desejado: float,
    folga: float = 0.10,
    folga_entrada: float = 0.0,
    max_cartas: int = 3,
    administradoras: list[str] | None = None,
    criterio: str = "pct_entrada",
    por_grupo: int = 5,
    limite: int = 100,
    pool: int = 60,
    combinar_sem_prefixo: bool = False,
    entrada_fixa: float | None = None,
    coluna_entrada: str = "entrada",
) -> pd.DataFrame:
    """Retorna as melhores opções, uma por linha, com a coluna 'ids' (códigos das cartas).

    por_grupo: máx. de opções por administradora+prefixo (para variar os resultados)
    pool: nº máx. de cartas por grupo consideradas nas combinações (as de menor % de
          entrada, ou de menor custo/crédito quando não há entrada), para manter a busca
          rápida mesmo em grupos com centenas de cartas.
    entrada_max: None = sem teto de entrada (cartas novas); a entrada é ignorada.
    combinar_sem_prefixo: permite juntar cartas sem prefixo da mesma administradora.
    entrada_fixa: entrada de TODA opção (cartas novas: o lance informado pelo usuário), em
          vez da soma das entradas das cartas; define "entrada" e "% entrada" das opções.
    coluna_entrada: coluna por carta somada e comparada com o teto de entrada
          (cartas novas: "lance_min").
    """
    cmin, cmax = credito_desejado, credito_desejado * (1 + folga)
    usa_entrada = entrada_max is not None
    # teto efetivo da soma das entradas (infinito quando a entrada não conta)
    teto_entrada = entrada_max * (1 + folga_entrada) if usa_entrada else np.inf

    d = df[(df["segmento"] == segmento) & df["credito"].notna()]
    if usa_entrada:
        d = d[d[coluna_entrada].notna()]
    if administradoras:
        d = d[d["administradora"].isin(administradoras)]
    d = d[d["credito"] <= cmax]
    if usa_entrada:
        d = d[d[coluna_entrada] <= teto_entrada]
    d = d.copy()
    d["transferencia_valor"] = d["transferencia_valor"].astype(float)

    opcoes: list[tuple[tuple, list[str], str, str]] = []

    for (adm, pref), g in d.groupby(["administradora", "prefixo"], sort=False):
        heap: list = []  # guarda as 'por_grupo' melhores do grupo
        desempate = count()

        # Vetores do grupo (contas rápidas, sem pandas dentro da busca)
        G_c = g["credito"].to_numpy(float)
        G_e = (g[coluna_entrada].to_numpy(float) if usa_entrada
               else np.zeros(len(g)))
        G_p = g["parcela"].fillna(0).to_numpy(float)
        G_s = g["saldo_devedor"].fillna(0).to_numpy(float)
        G_t = g["transferencia_valor"].fillna(0).to_numpy(float)
        G_idx = g.index.to_numpy()

        def registrar(pos):
            sc, se = G_c[pos].sum(), G_e[pos].sum()
            sp = G_p[pos].sum()
            if entrada_fixa is not None:
                # cartas novas: G_e é o lance mínimo (só teto), não entra no custo
                custo = G_s[pos].sum() + G_t[pos].sum()
                se = entrada_fixa
            else:
                custo = se + G_s[pos].sum() + G_t[pos].sum()
            m = {"pct_entrada": se / sc, "entrada": se, "custo_credito": custo / sc,
                 "parcela": sp, "n_cartas": len(pos), "credito": sc}
            k = _chave(m, criterio)
            item = (tuple(-x for x in k), next(desempate), [G_idx[i] for i in pos])
            if len(heap) < por_grupo:
                heapq.heappush(heap, item)
            elif item > heap[0]:
                heapq.heapreplace(heap, item)

        # 1) Cartas isoladas
        for i in np.flatnonzero(G_c >= cmin):
            registrar([i])

        # 2) Combinações (só com prefixo definido)
        if (pref or combinar_sem_prefixo) and max_cartas >= 2 and len(g) >= 2:
            # pool: as cartas de menor % de entrada do grupo (ou de menor custo/crédito,
            # quando não há entrada), ordenadas por crédito
            peso = G_e / G_c if usa_entrada else (G_s + G_t) / G_c
            ordem_pct = np.argsort(peso, kind="stable")[:pool]
            P = ordem_pct[np.argsort(G_c[ordem_pct], kind="stable")]
            c, e = G_c[P], G_e[P]
            n = len(P)
            maiores = np.sort(c)[::-1]
            passos = [0]
            TETO = 200_000  # proteção contra explosão combinatória por grupo

            def busca(inicio, faltam, sc, se, escolhidos):
                passos[0] += 1
                if passos[0] > TETO:
                    return
                if faltam == 1:
                    lo = max(int(np.searchsorted(c, cmin - sc, "left")), inicio)
                    hi = int(np.searchsorted(c, cmax - sc, "right"))
                    if hi <= lo:
                        return
                    ok = np.flatnonzero(se + e[lo:hi] <= teto_entrada) + lo
                    for j in ok:
                        registrar([P[x] for x in escolhidos] + [P[j]])
                    return
                cauda = maiores[: faltam - 1].sum()
                for i in range(inicio, n - faltam + 1):
                    if sc + c[i] * faltam > cmax:  # ordenado: as próximas são maiores
                        break
                    if sc + c[i] + cauda < cmin or se + e[i] > teto_entrada:
                        continue
                    busca(i + 1, faltam - 1, sc + c[i], se + e[i], escolhidos + [i])

            for k in range(2, max_cartas + 1):
                busca(0, k, 0.0, 0.0, [])

        for neg, _, ids in heap:
            opcoes.append((tuple(-x for x in neg), ids, adm, pref))

    if not opcoes:
        return pd.DataFrame()

    opcoes.sort(key=lambda o: o[0])
    linhas = []
    for chave, ids, adm, pref in opcoes[:limite]:
        g = d.loc[ids].sort_values("codigo")
        ids = list(g.index)
        m = _metricas(g)
        if entrada_fixa is not None:
            m["entrada"] = entrada_fixa
            m["pct_entrada"] = entrada_fixa / m["credito"]
        linhas.append({
            "administradora": adm, "prefixo": pref, "codigos": ", ".join(g["codigo"]),
            **m, "ids": tuple(ids),
        })
    res = pd.DataFrame(linhas)
    res.insert(0, "opcao", range(1, len(res) + 1))
    return res
