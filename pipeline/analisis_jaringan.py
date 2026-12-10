#!/usr/bin/env python
"""Analisis jaringan sesuai Bab III (3.4, 3.5, 3.7) dari processed/edges_events.csv.

Jaringan agregat seluruh periode; analisis temporal per fase sengaja tidak dilakukan.

Lapis (3.4): gabungan (semua interaksi), reply_quote_mention (lapis utama), retweet.
Self-loop dibuang. Bobot edge = jumlah interaksi dari satu akun ke akun lain.

Output (processed/):
  statistik_lapis.csv            - 3.7.1 ukuran global per lapis + modularitas/skor z + tipe Himelboim
  node_metrik_<utama>.csv        - per akun: komunitas Leiden, degree, strength, PageRank,
                                   betweenness, jangkauan Independent Cascade, pembanding lapis retweet
  komunitas_<utama>.csv          - per komunitas: ukuran, edge internal/eksternal, E-I index
  stabilitas_komunitas_<utama>.csv - Leiden 10 seed lain + Louvain: Q, jumlah komunitas, NMI
  nmi_pasangan_<utama>.csv       - NMI setiap pasangan pembagian (matriks)
  akun_penghubung_<utama>.csv    - 10 akun betweenness tertinggi + komunitas lain (>= 10 akun) yang terhubung
  baseline_acak_<utama>.csv      - modularitas Leiden pada 20 jaringan acak configuration model
  pengaruh_top10_<utama>.csv     - top-10 tiap ukuran posisi vs top-10 jangkauan IC (irisan, rata-rata jangkauan)
  edges_gephi_<utama>.csv        - edge berbobot untuk Gephi (node file = node_metrik_<utama>.csv)
  sebaran_harian.csv             - deskripsi data: tweet, interaksi per jenis, akun aktif per hari (WIB)

Catatan metode:
  - Leiden (leidenalg, ModularityVertexPartition = modularitas resolusi 1), n_iterations=-1
    (diulang sampai tidak ada perbaikan), seed tetap. Komunitas dideteksi pada graf tak berarah
    berbobot (bobot A->B + B->A).
  - Skor z (2.10): Q Leiden TANPA bobot pada jaringan asli vs 20 configuration model (sebaran degree
    tak berarah dipertahankan; multi-edge digabung dan self-loop dibuang). Tidak diubah ke nilai p.
  - Panjang lintasan rata-rata & diameter: graf tak berarah, hanya pasangan node yang terhubung.
  - Sentralisasi degree (3.1): sum(d_max - d_i) / ((n-1)(n-2)) pada graf tak berarah sederhana;
    in/out: penyebut (n-1)^2 pada graf berarah sederhana.
  - Isolate: penulis tweet yang tidak punya interaksi jenis lapis tersebut dengan akun LAIN
    (akun yang hanya membalas dirinya sendiri ikut dihitung isolate). Proporsi = isolate / (node + isolate).
  - Independent Cascade (3.7.2): edge lapis utama dibalik (A menanggapi B => informasi B -> A),
    satu edge per pasangan akun. Skema p = 1%, 10%, dan weighted cascade (p = 1/d_v, d_v = in-degree v
    pada graf terbalik). Untuk setiap simulasi ditarik satu "live-edge graph" (setiap edge hidup dengan
    peluang p), lalu jumlah node yang terjangkau dihitung untuk SEMUA akun sekaligus. Ini setara dengan
    menjalankan IC dari tiap akun (Kempe dkk., 2003, Claim 2.3); setiap akun tetap mendapat 10.000
    realisasi independen. Jangkauan mencakup akun awal itu sendiri.
"""
from __future__ import annotations

import sys
import time
from itertools import combinations
from pathlib import Path

import igraph as ig
import leidenalg as la
import networkx as nx
import numpy as np
import pandas as pd
import yaml
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, shortest_path

ROOT = Path(__file__).resolve().parent
PROC = ROOT / "processed"
LAYERS = {
    "gabungan": {"reply", "quote", "mention", "retweet"},
    "reply_quote_mention": {"reply", "quote", "mention"},
    "retweet": {"retweet"},
}
# Ambang Himelboim dkk. (2017)
TH_CENTRAL, TH_DENSITY, TH_MOD, TH_ISOLATE = 0.59, 0.12, 0.29, 0.19
TOP = 10

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


# ----------------------------------------------------------------------------- graf
def build_graph(ev: pd.DataFrame) -> nx.DiGraph:
    ev = ev[ev["source"] != ev["target"]]
    G = nx.DiGraph()
    for (s, t), n in ev.groupby(["source", "target"]).size().items():
        G.add_edge(s, t, weight=int(n))
    return G


def undirected(G: nx.DiGraph) -> nx.Graph:
    """Graf tak berarah berbobot: bobot A->B + B->A."""
    U = nx.Graph()
    U.add_nodes_from(G)
    for s, t, d in G.edges(data=True):
        if U.has_edge(s, t):
            U[s][t]["weight"] += d["weight"]
        else:
            U.add_edge(s, t, weight=d["weight"])
    return U


def to_igraph(U: nx.Graph, nodes: list) -> ig.Graph:
    idx = {n: i for i, n in enumerate(nodes)}
    g = ig.Graph(n=len(nodes), edges=[(idx[s], idx[t]) for s, t in U.edges()])
    g.es["weight"] = [d.get("weight", 1) for *_, d in U.edges(data=True)]
    return g


# ----------------------------------------------------------------------------- komunitas
def leiden(U: nx.Graph, seed: int, weighted: bool = True) -> list[set]:
    nodes = list(U.nodes())
    if U.number_of_edges() == 0:
        return [{n} for n in nodes]
    g = to_igraph(U, nodes)
    p = la.find_partition(g, la.ModularityVertexPartition,
                          weights="weight" if weighted else None,
                          n_iterations=-1, seed=seed)
    return [{nodes[i] for i in c} for c in p]


def modularity(U: nx.Graph, comms: list[set], weighted: bool = True) -> float:
    if U.number_of_edges() == 0:
        return float("nan")
    return nx.community.modularity(U, comms, weight="weight" if weighted else None)


def sort_comms(comms: list[set]) -> list[set]:
    return sorted(comms, key=lambda c: (-len(c), min(c)))


def labels(comms: list[set], nodes: list) -> list[int]:
    m = {n: i for i, c in enumerate(comms) for n in c}
    return [m[n] for n in nodes]


def nmi(a: list, b: list) -> float:
    """NMI (2.11)-(2.14): 2 I(X,Y) / (H(X) + H(Y))."""
    ct = pd.crosstab(pd.Series(a), pd.Series(b)).to_numpy().astype(float)
    pij = ct / ct.sum()
    pi, pj = pij.sum(1), pij.sum(0)
    nz = pij > 0
    mi = (pij[nz] * np.log(pij[nz] / np.outer(pi, pj)[nz])).sum()
    h = lambda p: -(p[p > 0] * np.log(p[p > 0])).sum()
    d = h(pi) + h(pj)
    return float(2 * mi / d) if d > 0 else 1.0


def random_baseline(U: nx.Graph, reps: int, seed: int) -> list[float]:
    """Q Leiden (tanpa bobot) pada configuration model dengan sebaran degree U."""
    degs = [d for _, d in U.degree()]
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(reps):
        C = nx.Graph(nx.configuration_model(degs, seed=int(rng.integers(1 << 31))))
        C.remove_edges_from(nx.selfloop_edges(C))
        out.append(modularity(C, leiden(C, seed, weighted=False), weighted=False))
    return out


# ----------------------------------------------------------------------------- ukuran global
def path_stats(U: nx.Graph) -> tuple[float, int]:
    """Rata-rata panjang lintasan & diameter atas pasangan node yang terhubung saja."""
    n = U.number_of_nodes()
    if n < 2:
        return float("nan"), 0
    A = nx.to_scipy_sparse_array(U, weight=None, format="csr")
    D = shortest_path(A, method="D", directed=False, unweighted=True)
    iu = np.triu_indices(n, k=1)
    d = D[iu]
    d = d[np.isfinite(d)]
    return (float(d.mean()), int(d.max())) if len(d) else (float("nan"), 0)


def centralization(values: list[int], denom: float) -> float:
    if not values or denom <= 0:
        return float("nan")
    mx = max(values)
    return sum(mx - v for v in values) / denom


def himelboim(c: float, c_in: float, c_out: float, dens: float, q: float, iso: float) -> str:
    """Gambar 2.1 (Himelboim dkk., 2017)."""
    if c >= TH_CENTRAL:
        return ("inward hub-and-spoke (broadcast)" if c_in >= c_out
                else "outward hub-and-spoke (support)")
    if dens >= TH_DENSITY:
        return "divided (polarized crowds)" if q >= TH_MOD else "unified (in-group)"
    return "fragmented (brand)" if iso >= TH_ISOLATE else "clustered (communities)"


def global_stats(ev: pd.DataFrame, authors: set, seed: int, reps: int) -> tuple[dict, list[float]]:
    G = build_graph(ev)
    U = undirected(G)
    n = G.number_of_nodes()
    comps = list(nx.weakly_connected_components(G))
    gc = max((len(c) for c in comps), default=0)
    apl, diam = path_stats(U)

    comms_w = leiden(U, seed)
    q_w = modularity(U, comms_w)
    q_unw = modularity(U, leiden(U, seed, weighted=False), weighted=False)
    base = random_baseline(U, reps, seed)
    mu, sd = float(np.mean(base)), float(np.std(base, ddof=1))

    c_deg = centralization([d for _, d in U.degree()], (n - 1) * (n - 2))
    c_in = centralization([d for _, d in G.in_degree()], (n - 1) ** 2)
    c_out = centralization([d for _, d in G.out_degree()], (n - 1) ** 2)
    n_iso = len(authors - set(G.nodes()))
    p_iso = n_iso / (n + n_iso) if n + n_iso else float("nan")
    dens = nx.density(G) if n > 1 else float("nan")

    row = {
        "n_interaksi_tanpa_selfloop": int((ev["source"] != ev["target"]).sum()),
        "n_selfloop_dibuang": int((ev["source"] == ev["target"]).sum()),
        "node": n, "edge_berarah": G.number_of_edges(), "edge_tak_berarah": U.number_of_edges(),
        "densitas_berarah": dens,
        "clustering_global": nx.transitivity(U),
        "clustering_lokal_rata2": nx.average_clustering(U),
        "panjang_lintasan_rata2_terhubung": apl, "diameter_terhubung": diam,
        "n_komponen_lemah": len(comps), "giant_component": gc,
        "giant_component_pct": 100 * gc / n if n else float("nan"),
        "modularitas_leiden": q_w, "jumlah_komunitas": len(comms_w),
        "jumlah_komunitas_>=10": sum(1 for c in comms_w if len(c) >= 10),
        "modularitas_leiden_tanpa_bobot": q_unw,
        "baseline_config_mean": mu, "baseline_config_sd": sd,
        "baseline_config_min": min(base), "baseline_config_max": max(base),
        "z_modularitas": (q_unw - mu) / sd if sd > 0 else float("nan"),
        "sentralisasi_degree": c_deg, "sentralisasi_in": c_in, "sentralisasi_out": c_out,
        "n_isolate": n_iso, "proporsi_isolate": p_iso,
    }
    row["tipe_himelboim"] = himelboim(c_deg, c_in, c_out, dens, q_w, p_iso)
    return row, base


# ----------------------------------------------------------------------------- Independent Cascade
def _reach_counts(n: int, s: np.ndarray, d: np.ndarray) -> np.ndarray:
    """Jumlah node terjangkau (termasuk diri sendiri) dari setiap node pada graf live-edge s->d."""
    out = np.ones(n, dtype=np.int64)
    if len(s) == 0:
        return out
    inv_nodes, loc = np.unique(np.concatenate([s, d]), return_inverse=True)
    k = len(inv_nodes)
    ls, ld = loc[: len(s)], loc[len(s):]
    A = csr_matrix((np.ones(len(ls), dtype=np.int8), (ls, ld)), shape=(k, k))
    nc, lab = connected_components(A, directed=True, connection="strong")
    bits = [0] * nc
    for i, c in enumerate(lab.tolist()):
        bits[c] |= 1 << i
    cs, cd = lab[ls], lab[ld]
    keep = cs != cd
    pairs = set(zip(cs[keep].tolist(), cd[keep].tolist()))
    succ = [[] for _ in range(nc)]
    indeg = [0] * nc
    for a, b in pairs:
        succ[a].append(b)
        indeg[b] += 1
    order, stack = [], [c for c in range(nc) if indeg[c] == 0]
    while stack:
        c = stack.pop()
        order.append(c)
        for b in succ[c]:
            indeg[b] -= 1
            if indeg[b] == 0:
                stack.append(b)
    reach = [0] * nc
    for c in reversed(order):
        r = bits[c]
        for b in succ[c]:
            r |= reach[b]
        reach[c] = r
    cnt = np.array([r.bit_count() for r in reach], dtype=np.int64)
    out[inv_nodes] = cnt[lab]
    return out


def independent_cascade(G: nx.DiGraph, nodes: list, sims: int, seed: int) -> dict[str, np.ndarray]:
    """Rata-rata jangkauan (2.16) untuk setiap akun sebagai himpunan awal tunggal."""
    idx = {v: i for i, v in enumerate(nodes)}
    # Edge dibalik: interaksi A -> B berarti informasi mengalir B -> A
    src = np.array([idx[t] for s, t in G.edges()], dtype=np.int64)
    dst = np.array([idx[s] for s, t in G.edges()], dtype=np.int64)
    indeg_rev = np.bincount(dst, minlength=len(nodes))
    schemes = {"ic_p01": np.full(len(src), 0.01), "ic_p10": np.full(len(src), 0.10),
               "ic_wc": 1.0 / indeg_rev[dst]}
    res = {}
    for name, p in schemes.items():
        rng = np.random.default_rng(seed)
        acc = np.zeros(len(nodes), dtype=np.float64)
        t0 = time.time()
        for _ in range(sims):
            live = rng.random(len(src)) < p
            acc += _reach_counts(len(nodes), src[live], dst[live])
        res[name] = acc / sims
        print(f"[IC] {name}: {sims} simulasi, {time.time() - t0:.0f} dtk, "
              f"jangkauan maks {res[name].max():.2f}")
    return res


# ----------------------------------------------------------------------------- analisis lapis utama
def top_ids(df: pd.DataFrame, col: str, k: int = TOP) -> list:
    s = df.sort_values([col, "Id"], ascending=[False, True])
    if len(s) > k and s[col].iloc[k - 1] == s[col].iloc[k]:
        print(f"  [peringatan] nilai seri di batas top-{k} untuk {col}; urutan seri memakai Id")
    return s["Id"].head(k).tolist()


def main_layer(ev_main: pd.DataFrame, ev_rt: pd.DataFrame, users: pd.DataFrame, cfg: dict, layer: str):
    a = cfg["analysis"]
    seed, min_kom = a["seed"], a.get("min_community_size", 10)
    G = build_graph(ev_main)
    U = undirected(G)
    nodes = sorted(G.nodes())
    label = dict(zip(users["id"], users["username"].fillna("")))

    # --- Komunitas Leiden (3.5)
    comms = sort_comms(leiden(U, seed))
    cid = {n: i + 1 for i, c in enumerate(comms) for n in c}
    size = {i + 1: len(c) for i, c in enumerate(comms)}
    besar = {k for k, v in size.items() if v >= min_kom}
    q_main = modularity(U, comms)
    assert all(nx.is_connected(U.subgraph(c)) for c in comms), "komunitas Leiden tidak terhubung"

    # --- Stabilitas: Leiden 10 seed lain + Louvain, NMI
    parts = {f"leiden_seed{seed}": comms}
    for s in range(1, a.get("extra_seeds", 10) + 1):
        parts[f"leiden_seed{seed + s}"] = leiden(U, seed + s)
    parts[f"louvain_seed{seed}"] = nx.community.louvain_communities(U, weight="weight", seed=seed)
    lab = {k: labels(v, nodes) for k, v in parts.items()}
    base_lab = lab[f"leiden_seed{seed}"]
    st = pd.DataFrame([{
        "pembagian": k, "modularitas": modularity(U, v), "jumlah_komunitas": len(v),
        f"komunitas_>={min_kom}": sum(1 for c in v if len(c) >= min_kom),
        "nmi_vs_leiden_utama": nmi(base_lab, lab[k])} for k, v in parts.items()])
    st.to_csv(PROC / f"stabilitas_komunitas_{layer}.csv", index=False)
    keys = list(parts)
    M = pd.DataFrame(1.0, index=keys, columns=keys)
    for x, y in combinations(keys, 2):
        M.loc[x, y] = M.loc[y, x] = nmi(lab[x], lab[y])
    M.to_csv(PROC / f"nmi_pasangan_{layer}.csv")
    lk = [k for k in keys if k.startswith("leiden")]
    nmi_ld = [M.loc[x, y] for x, y in combinations(lk, 2)]
    print(f"[stabilitas] Leiden 11 seed: Q {st['modularitas'][:len(lk)].min():.4f}-"
          f"{st['modularitas'][:len(lk)].max():.4f}, NMI antar-seed rata2 {np.mean(nmi_ld):.3f} "
          f"(min {np.min(nmi_ld):.3f}); NMI Leiden vs Louvain {st['nmi_vs_leiden_utama'].iloc[-1]:.3f}")

    # --- Ukuran per akun (3.5 & 3.7.2)
    pr = nx.pagerank(G, alpha=0.85, weight="weight")
    btw = nx.betweenness_centrality(U, normalized=True, weight=None)
    Grt = build_graph(ev_rt)
    pr_rt = nx.pagerank(Grt, alpha=0.85, weight="weight") if Grt.number_of_edges() else {}
    ic = independent_cascade(G, nodes, a.get("ic_simulations", 10000), seed)

    rows = []
    for i, n in enumerate(nodes):
        lain = {cid[nb] for nb in U[n] if cid[nb] != cid[n]}
        rows.append({
            "Id": n, "Label": label.get(n) or n, "akun_publik": bool(label.get(n)),
            "komunitas": cid[n], "ukuran_komunitas": size[cid[n]],
            "in_degree": G.in_degree(n), "strength_masuk": G.in_degree(n, weight="weight"),
            "out_degree": G.out_degree(n), "strength_keluar": G.out_degree(n, weight="weight"),
            "degree_tak_berarah": U.degree(n),
            "pagerank": pr[n], "betweenness": btw[n],
            "n_komunitas_lain_terhubung": len(lain),
            f"n_komunitas_lain_>={min_kom}_terhubung": len(lain & besar),
            "jangkauan_ic_p01": ic["ic_p01"][i], "jangkauan_ic_p10": ic["ic_p10"][i],
            "jangkauan_ic_wc": ic["ic_wc"][i],
            "rt_in_degree": Grt.in_degree(n) if n in Grt else 0,
            "rt_strength_masuk": Grt.in_degree(n, weight="weight") if n in Grt else 0,
            "rt_pagerank": pr_rt.get(n, 0.0),
        })
    nd = pd.DataFrame(rows).sort_values("pagerank", ascending=False)
    nd.to_csv(PROC / f"node_metrik_{layer}.csv", index=False)

    # --- Komunitas + E-I index (2.15): edge tak berarah tanpa bobot; versi berbobot sebagai pelengkap
    krows = []
    for i, c in enumerate(comms, 1):
        I = E = Iw = Ew = 0
        for s, t, d in U.edges(c, data=True):
            if s in c and t in c:
                I += 1; Iw += d["weight"]
            else:
                E += 1; Ew += d["weight"]
        top = nd[nd["komunitas"] == i].head(5)
        krows.append({"komunitas": i, "n_akun": len(c), "pct_akun": 100 * len(c) / len(nodes),
                      "dibahas": len(c) >= min_kom,
                      "edge_internal_I": I, "edge_eksternal_E": E,
                      "ei_index": (E - I) / (E + I) if E + I else float("nan"),
                      "ei_index_bobot": (Ew - Iw) / (Ew + Iw) if Ew + Iw else float("nan"),
                      "top5_pagerank": "; ".join(top["Label"])})
    kom = pd.DataFrame(krows)
    kom.to_csv(PROC / f"komunitas_{layer}.csv", index=False)
    kecil = kom[~kom["dibahas"]]
    print(f"[komunitas] Leiden Q={q_main:.4f}: {len(comms)} komunitas, {len(besar)} berisi >= {min_kom} akun "
          f"({kom[kom['dibahas']]['pct_akun'].sum():.1f}% akun); {len(kecil)} komunitas kecil "
          f"berisi {kecil['n_akun'].sum()} akun")

    # --- Akun penghubung (3.5)
    pg = nd.loc[nd["Id"].isin(top_ids(nd, "betweenness"))].sort_values("betweenness", ascending=False)
    brows = []
    for _, r in pg.iterrows():
        lain = sorted({cid[nb] for nb in U[r["Id"]] if cid[nb] != r["komunitas"]} & besar)
        brows.append({"Id": r["Id"], "Label": r["Label"], "betweenness": r["betweenness"],
                      "komunitas": r["komunitas"], "ukuran_komunitas": r["ukuran_komunitas"],
                      f"n_komunitas_lain_>={min_kom}": len(lain),
                      "komunitas_lain_terhubung": "; ".join(map(str, lain)),
                      "akun_penghubung": len(lain) >= 1})
    pd.DataFrame(brows).to_csv(PROC / f"akun_penghubung_{layer}.csv", index=False)

    # --- Perbandingan top-10 posisi vs jangkauan IC (3.7.2)
    measures = ["in_degree", "strength_masuk", "pagerank", "betweenness"]
    reach_of = nd.set_index("Id")
    prow = []
    for sch in ("jangkauan_ic_p01", "jangkauan_ic_p10", "jangkauan_ic_wc"):
        top_reach = top_ids(nd, sch)
        prow.append({"skema": sch, "ukuran": "(top-10 jangkauan)", "irisan_dengan_top10_jangkauan": TOP,
                     "rata2_jangkauan_top10": reach_of.loc[top_reach, sch].mean()})
        for m in measures:
            t = top_ids(nd, m)
            prow.append({"skema": sch, "ukuran": m,
                         "irisan_dengan_top10_jangkauan": len(set(t) & set(top_reach)),
                         "rata2_jangkauan_top10": reach_of.loc[t, sch].mean()})
    # Pembanding lapis retweet: irisan top-10 lapis utama vs lapis retweet
    for m, mrt in (("in_degree", "rt_in_degree"), ("strength_masuk", "rt_strength_masuk"),
                   ("pagerank", "rt_pagerank")):
        prow.append({"skema": "pembanding_retweet", "ukuran": f"{m} vs {mrt}",
                     "irisan_dengan_top10_jangkauan": len(set(top_ids(nd, m)) & set(top_ids(nd, mrt))),
                     "rata2_jangkauan_top10": float("nan")})
    pd.DataFrame(prow).to_csv(PROC / f"pengaruh_top10_{layer}.csv", index=False)

    with open(PROC / f"edges_gephi_{layer}.csv", "w", newline="", encoding="utf-8") as f:
        f.write("Source,Target,Type,Weight\n")
        for s, t, d in G.edges(data=True):
            f.write(f"{s},{t},Directed,{d['weight']}\n")
    return nd


def main():
    cfg = yaml.safe_load(open(ROOT / "config.yaml", encoding="utf-8"))
    a = cfg["analysis"]
    a.setdefault("seed", a.get("louvain_seed", 42))
    tzname = cfg.get("timezone", "Asia/Jakarta")
    seed, reps = a["seed"], a["baseline_reps"]
    ev = pd.read_csv(PROC / "edges_events.csv", dtype=str)
    ev["ts"] = pd.to_datetime(ev["timestamp_utc"], utc=True, errors="coerce")
    ev["date_wib"] = ev["ts"].dt.tz_convert(tzname).dt.date
    tw = pd.read_csv(PROC / "tweets.csv", dtype=str)
    authors = set(tw["author_id"].dropna())
    layer = a.get("node_layer", "reply_quote_mention")

    rows = []
    for name, types in LAYERS.items():
        t0 = time.time()
        r, base = global_stats(ev[ev["type"].isin(types)], authors, seed, reps)
        rows.append({"lapis": name, **r})
        if name == layer:
            pd.DataFrame({"jaringan_acak": range(1, len(base) + 1), "modularitas_leiden": base}) \
                .to_csv(PROC / f"baseline_acak_{layer}.csv", index=False)
        print(f"[lapis] {name}: {r['node']} node, {r['edge_berarah']} edge, density {r['densitas_berarah']:.4f}, "
              f"Q={r['modularitas_leiden']:.3f} (tanpa bobot {r['modularitas_leiden_tanpa_bobot']:.3f}, "
              f"acak {r['baseline_config_mean']:.3f}±{r['baseline_config_sd']:.4f}, z={r['z_modularitas']:.1f}), "
              f"Cdeg={r['sentralisasi_degree']:.3f}, isolate {r['n_isolate']} ({r['proporsi_isolate']:.3f}) "
              f"-> {r['tipe_himelboim']} [{time.time() - t0:.0f} dtk]")
    pd.DataFrame(rows).to_csv(PROC / "statistik_lapis.csv", index=False)

    users = pd.read_csv(PROC / "users.csv", dtype=str)
    nd = main_layer(ev[ev["type"].isin(LAYERS[layer])], ev[ev["type"] == "retweet"], users, cfg, layer)
    for col in ("in_degree", "strength_masuk", "pagerank", "betweenness", "jangkauan_ic_wc"):
        top = nd.nlargest(5, col)
        print(f"[top {col}] " + ", ".join(f"{l} ({v:.4g})" for l, v in zip(top["Label"], top[col])))

    # Deskripsi data harian (bukan analisis temporal)
    tw["date_wib"] = pd.to_datetime(tw["created_at_wib"], errors="coerce").dt.date
    s, e = (pd.Timestamp(cfg["search"][k]).date() for k in ("start", "end"))
    tw = tw[(tw["date_wib"] >= s) & (tw["date_wib"] < e)]
    daily = tw.groupby("date_wib").agg(tweet=("tweet_id", "size"), akun_aktif=("author_id", "nunique"))
    et = ev[ev["ts"].notna()].pivot_table(index="date_wib", columns="type", values="tweet_id",
                                          aggfunc="size", fill_value=0)
    daily = daily.join(et, how="outer").fillna(0).astype(int)
    daily.index.name = "tanggal_wib"
    daily.to_csv(PROC / "sebaran_harian.csv")


if __name__ == "__main__":
    main()
