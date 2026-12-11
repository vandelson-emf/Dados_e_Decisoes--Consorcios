"""
Composição de cartas: encontra cartas isoladas ou combinações de cartas
(da MESMA administradora e do MESMO prefixo de código, ex.: "WB") que atendam ao
crédito desejado sem ultrapassar a entrada disponível do cliente.

Regras:
- Soma dos créditos entre o valor desejado e o valor desejado + folga (%).
- Soma das entradas <= entrada disponível + folga de entrada (%; padrão 0 = teto rígido).
- Cartas sem prefixo no código só entram como opção isolada (não dá para garantir a junção).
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
    }


def _chave(m: dict, criterio: str) -> tuple:
    # menor é melhor; desempates: % entrada, nº de cartas, parcela
    return (m[criterio], m["pct_entrada"], m["n_cartas"], m["parcela"])


def compor_cartas(
    df: pd.DataFrame,
    segmento: str,
    entrada_max: float,
    credito_desejado: float,
    folga: float = 0.10,
    folga_entrada: float = 0.0,
    max_cartas: int = 3,
    administradoras: list[str] | None = None,
    criterio: str = "pct_entrada",
    por_grupo: int = 5,
    limite: int = 100,
    pool: int = 60,
) -> pd.DataFrame:
    """Retorna as melhores opções, uma por linha, com a coluna 'ids' (códigos das cartas).

    por_grupo: máx. de opções por administradora+prefixo (para variar os resultados)
    pool: nº máx. de cartas por grupo consideradas nas combinações (as de menor % de
          entrada), para manter a busca rápida mesmo em grupos com centenas de cartas.
    """
    cmin, cmax = credito_desejado, credito_desejado * (1 + folga)
    entrada_max = entrada_max * (1 + folga_entrada)  # teto efetivo da soma das entradas

    d = df[(df["segmento"] == segmento) & df["entrada"].notna() & df["credito"].notna()]
    if administradoras:
        d = d[d["administradora"].isin(administradoras)]
    d = d[(d["credito"] <= cmax) & (d["entrada"] <= entrada_max)]
    d = d.copy()
    d["transferencia_valor"] = d["transferencia_valor"].astype(float)

    opcoes: list[tuple[tuple, list[str], str, str]] = []

    for (adm, pref), g in d.groupby(["administradora", "prefixo"], sort=False):
        heap: list = []  # guarda as 'por_grupo' melhores do grupo
        desempate = count()

        # Vetores do grupo (contas rápidas, sem pandas dentro da busca)
        G_c = g["credito"].to_numpy(float)
        G_e = g["entrada"].to_numpy(float)
        G_p = g["parcela"].fillna(0).to_numpy(float)
        G_s = g["saldo_devedor"].fillna(0).to_numpy(float)
        G_t = g["transferencia_valor"].fillna(0).to_numpy(float)
        G_idx = g.index.to_numpy()

        def registrar(pos):
            sc, se = G_c[pos].sum(), G_e[pos].sum()
            sp = G_p[pos].sum()
            custo = se + G_s[pos].sum() + G_t[pos].sum()
            m = {"pct_entrada": se / sc, "entrada": se, "custo_credito": custo / sc,
                 "parcela": sp, "n_cartas": len(pos)}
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
        if pref and max_cartas >= 2 and len(g) >= 2:
            # pool: as cartas de menor % de entrada do grupo, ordenadas por crédito
            ordem_pct = np.argsort(G_e / G_c, kind="stable")[:pool]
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
                    ok = np.flatnonzero(se + e[lo:hi] <= entrada_max) + lo
                    for j in ok:
                        registrar([P[x] for x in escolhidos] + [P[j]])
                    return
                cauda = maiores[: faltam - 1].sum()
                for i in range(inicio, n - faltam + 1):
                    if sc + c[i] * faltam > cmax:  # ordenado: as próximas são maiores
                        break
                    if sc + c[i] + cauda < cmin or se + e[i] > entrada_max:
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
        linhas.append({
            "administradora": adm, "prefixo": pref, "codigos": ", ".join(g["codigo"]),
            **m, "ids": tuple(ids),
        })
    res = pd.DataFrame(linhas)
    res.insert(0, "opcao", range(1, len(res) + 1))
    return res
