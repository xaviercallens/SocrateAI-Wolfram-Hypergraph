"""Deterministic Discrete Ricci Curvature, 2-Skeleton Hodge Laplacian, and
Maslov-Sneppen Degree-Preserving Null Observables for Hypergraph 2-Sections.

Cross-repository observable module bridging ``SocrateAI-Wolfram-Hypergraph``
and ``SocrateAI-Scientific-OrganonBiosymbolicum``.

Implemented geometric and spectral invariants on any simple undirected graph
or hypergraph 2-section (clique expansion of ``List[Tuple[int, ...]]``):

1. Exact Wasserstein-1 Ollivier-Ricci curvature (Ollivier, 2009) computed via
   POT ``ot.emd2`` with an exact SciPy HiGHS linear-programming fallback.
2. Balanced Forman-Ricci curvature (Topping et al., ICLR 2022).
3. 2-Complex Augmented Forman-Ricci curvature incorporating triangular
   2-simplices (Sreejith et al., 2016; Samal et al., 2018).
4. Simplicial 2-skeleton boundary operators ``B1``, ``B2`` (verifying exact
   chain complex identity ``B1 @ B2 == 0``) and Hodge Laplacians ``L0``, ``L1``.
5. Spectral Inverse Participation Ratio (IPR) eigenvector localization.
6. Maslov-Sneppen degree-preserving rewiring null model (default 200 draws)
   with exact empirical p-value ``p = (1 + k) / (n_draws + 1)``.

Run ``PYTHONHASHSEED=0 python -B -P hypergraph/discrete_ricci_observable.py --selftest``
to execute the full deterministic self-test suite.
"""

from __future__ import annotations

import argparse
import itertools
import json
import math
import sys
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import shortest_path

try:
    import ot  # type: ignore
except ImportError:  # pragma: no cover - optional fallback path
    ot = None


Edge = Tuple[int, int]
Triangle = Tuple[int, int, int]
Hyperedge = Tuple[int, ...]


@dataclass(frozen=True)
class TwoSectionGraph:
    """Canonical simple undirected 2-section (clique expansion) of a hypergraph."""

    nodes: Tuple[int, ...]
    node_to_idx: Dict[int, int]
    edges: Tuple[Edge, ...]
    triangles: Tuple[Triangle, ...]
    adjacency_sets: Tuple[frozenset, ...]

    @property
    def n_nodes(self) -> int:
        return len(self.nodes)

    @property
    def n_edges(self) -> int:
        return len(self.edges)

    @property
    def n_triangles(self) -> int:
        return len(self.triangles)

    def degrees(self) -> np.ndarray:
        return np.array([len(nbrs) for nbrs in self.adjacency_sets], dtype=np.int64)


def hyperedges_to_two_section(
    hyperedges: Sequence[Hyperedge],
    explicit_nodes: Optional[Iterable[int]] = None,
) -> TwoSectionGraph:
    """Convert any edge list or hyperedge list into its canonical 2-section graph.

    Self-loops and duplicate pairs are removed; vertices are deterministically
    indexed in ascending order so all downstream matrices and spectra are
    invariant to input edge ordering.
    """
    node_set = set(explicit_nodes) if explicit_nodes is not None else set()
    raw_edges = set()
    for he in hyperedges:
        unique_verts = sorted(set(int(v) for v in he))
        node_set.update(unique_verts)
        if len(unique_verts) < 2:
            continue
        for u, v in itertools.combinations(unique_verts, 2):
            raw_edges.add((u, v))

    nodes = tuple(sorted(node_set))
    node_to_idx = {node: idx for idx, node in enumerate(nodes)}
    n = len(nodes)

    adj_lists: List[set] = [set() for _ in range(n)]
    indexed_edges = sorted(
        (node_to_idx[u], node_to_idx[v]) for (u, v) in raw_edges
    )
    for u, v in indexed_edges:
        adj_lists[u].add(v)
        adj_lists[v].add(u)

    # Enumerate canonical 2-simplices (triangles u < v < w) in the clique 2-skeleton
    triangles: List[Triangle] = []
    for u, v in indexed_edges:
        common = adj_lists[u].intersection(adj_lists[v])
        for w in sorted(common):
            if w > v:
                triangles.append((u, v, w))

    return TwoSectionGraph(
        nodes=nodes,
        node_to_idx=node_to_idx,
        edges=tuple(indexed_edges),
        triangles=tuple(triangles),
        adjacency_sets=tuple(frozenset(s) for s in adj_lists),
    )


def shortest_path_distance_matrix(graph: TwoSectionGraph) -> np.ndarray:
    """All-pairs unweighted shortest-path distance matrix via SciPy csgraph."""
    n = graph.n_nodes
    if n == 0:
        return np.zeros((0, 0), dtype=np.float64)
    if graph.n_edges == 0:
        dist = np.full((n, n), np.inf, dtype=np.float64)
        np.fill_diagonal(dist, 0.0)
        return dist

    rows = []
    cols = []
    for u, v in graph.edges:
        rows.extend([u, v])
        cols.extend([v, u])
    data = np.ones(len(rows), dtype=np.float64)
    adj = csr_matrix((data, (rows, cols)), shape=(n, n))
    return shortest_path(adj, directed=False, unweighted=True)


def _wasserstein_1_scipy_lp(
    mu: np.ndarray, nu: np.ndarray, cost_matrix: np.ndarray
) -> float:
    """Exact discrete Wasserstein-1 distance via SciPy HiGHS LP solver."""
    m, k = cost_matrix.shape
    c = cost_matrix.reshape(-1)
    # Equality constraints: row sums == mu, col sums == nu (drop last redundant row)
    n_eq = m + k - 1
    a_eq = np.zeros((n_eq, m * k), dtype=np.float64)
    b_eq = np.zeros(n_eq, dtype=np.float64)
    for i in range(m):
        a_eq[i, i * k : (i + 1) * k] = 1.0
        b_eq[i] = mu[i]
    for j in range(k - 1):
        a_eq[m + j, j::k] = 1.0
        b_eq[m + j] = nu[j]

    res = linprog(c, A_eq=a_eq, b_eq=b_eq, bounds=(0.0, None), method="highs")
    if not res.success:
        raise RuntimeError(f"SciPy LP Wasserstein-1 failed: {res.message}")
    return float(res.fun)


def wasserstein_1_exact(
    mu: np.ndarray,
    nu: np.ndarray,
    cost_matrix: np.ndarray,
    force_scipy_lp: bool = False,
) -> float:
    """Exact Wasserstein-1 optimal transport distance using POT ``ot.emd2`` with
    deterministic SciPy HiGHS LP fallback.
    """
    mu_arr = np.asarray(mu, dtype=np.float64)
    nu_arr = np.asarray(nu, dtype=np.float64)
    cost_arr = np.asarray(cost_matrix, dtype=np.float64)

    if (not force_scipy_lp) and (ot is not None):
        val = float(ot.emd2(mu_arr, nu_arr, cost_arr))
        if math.isfinite(val):
            return val
    return _wasserstein_1_scipy_lp(mu_arr, nu_arr, cost_arr)


def compute_ollivier_ricci(
    graph: TwoSectionGraph,
    alpha: float = 0.5,
    dist_matrix: Optional[np.ndarray] = None,
    force_scipy_lp: bool = False,
) -> Dict[Edge, float]:
    """Compute exact Ollivier-Ricci curvature ``kappa(u, v) = 1 - W_1(mu_u, mu_v) / d(u, v)``.

    Uses lazy random walk measure ``mu_u(u) = alpha`` and
    ``mu_u(x) = (1 - alpha) / deg(u)`` for ``x in N(u)`` (Ollivier, 2009).
    """
    if not (0.0 <= alpha < 1.0):
        raise ValueError(f"Lazy parameter alpha must lie in [0, 1), got {alpha}")
    dist = (
        shortest_path_distance_matrix(graph) if dist_matrix is None else dist_matrix
    )
    curvatures: Dict[Edge, float] = {}
    for u, v in graph.edges:
        nbrs_u = sorted(graph.adjacency_sets[u])
        nbrs_v = sorted(graph.adjacency_sets[v])

        supp_u = ([u] if alpha > 0.0 else []) + nbrs_u
        supp_v = ([v] if alpha > 0.0 else []) + nbrs_v

        mu = np.array(
            ([alpha] if alpha > 0.0 else [])
            + [(1.0 - alpha) / len(nbrs_u)] * len(nbrs_u),
            dtype=np.float64,
        )
        nu = np.array(
            ([alpha] if alpha > 0.0 else [])
            + [(1.0 - alpha) / len(nbrs_v)] * len(nbrs_v),
            dtype=np.float64,
        )
        # Normalize exactly to unit sum to avoid floating-point transport slack
        mu /= mu.sum()
        nu /= nu.sum()

        cost = dist[np.ix_(supp_u, supp_v)]
        w1 = wasserstein_1_exact(mu, nu, cost, force_scipy_lp=force_scipy_lp)
        d_uv = float(dist[u, v])
        curvatures[(u, v)] = 1.0 - (w1 / d_uv)
    return curvatures


def compute_balanced_forman(graph: TwoSectionGraph) -> Dict[Edge, float]:
    """Compute Balanced Forman-Ricci curvature (Topping et al., ICLR 2022, Def. 1).

    For an edge ``(i, j)`` with degrees ``d_i, d_j``:
      - If ``min(d_i, d_j) == 1``, returns ``0.0``.
      - Otherwise:
        ``Ric_BF(i, j) = 2/d_i + 2/d_j - 2 + 2*tri/max(d_i,d_j) + tri/min(d_i,d_j)
                         + (gamma_max^{-1} / max(d_i, d_j)) * (sq_i + sq_j)``
        where ``tri`` is the number of triangles containing ``(i, j)``,
        ``sq_i`` (``sq_j``) counts 4-cycle neighbors of ``i`` (``j``) with no
        diagonal to ``j`` (``i``), and ``gamma_max`` is the maximal 4-cycle
        multiplicity through a single neighbor.
    """
    curvatures: Dict[Edge, float] = {}
    adj = graph.adjacency_sets
    for i, j in graph.edges:
        di = len(adj[i])
        dj = len(adj[j])
        d_min = min(di, dj)
        d_max = max(di, dj)
        if d_min <= 1:
            curvatures[(i, j)] = 0.0
            continue

        common = adj[i].intersection(adj[j])
        n_tri = len(common)

        s1_i = adj[i] - common - {j}
        s1_j = adj[j] - common - {i}

        sq_i = 0
        gamma_max = 0
        for k in s1_i:
            c = len(adj[k].intersection(s1_j))
            if c > 0:
                sq_i += 1
                if c > gamma_max:
                    gamma_max = c

        sq_j = 0
        for w in s1_j:
            c = len(adj[w].intersection(s1_i))
            if c > 0:
                sq_j += 1
                if c > gamma_max:
                    gamma_max = c

        base = (
            (2.0 / di)
            + (2.0 / dj)
            - 2.0
            + (2.0 * n_tri / d_max)
            + (n_tri / d_min)
        )
        if gamma_max > 0:
            base += ((sq_i + sq_j) / (gamma_max * d_max))
        curvatures[(i, j)] = float(base)
    return curvatures


def compute_augmented_forman(graph: TwoSectionGraph) -> Dict[Edge, int]:
    """Compute 2-complex Augmented Forman-Ricci curvature (Sreejith et al., 2016;
    Samal et al., 2018): ``F_2(u, v) = 4 - d_u - d_v + 3 * #_tri(u, v)``.
    """
    curvatures: Dict[Edge, int] = {}
    adj = graph.adjacency_sets
    for u, v in graph.edges:
        du = len(adj[u])
        dv = len(adj[v])
        n_tri = len(adj[u].intersection(adj[v]))
        curvatures[(u, v)] = int(4 - du - dv + 3 * n_tri)
    return curvatures


def compute_hodge_operators(graph: TwoSectionGraph) -> Dict[str, Any]:
    """Build 2-skeleton simplicial boundary matrices ``B1``, ``B2`` and Hodge
    Laplacians ``L0 = B1 @ B1.T``, ``L1 = B1.T @ B1 + B2 @ B2.T``.

    Verifies exact chain-complex identity ``B1 @ B2 == 0`` and computes
    spectra, Betti numbers ``beta_0, beta_1``, and eigenvector IPR localization.
    """
    n_v = graph.n_nodes
    n_e = graph.n_edges
    n_t = graph.n_triangles

    edge_to_idx = {e: idx for idx, e in enumerate(graph.edges)}

    b1 = np.zeros((n_v, n_e), dtype=np.float64)
    for e_idx, (u, v) in enumerate(graph.edges):
        b1[u, e_idx] = -1.0
        b1[v, e_idx] = 1.0

    b2 = np.zeros((n_e, n_t), dtype=np.float64)
    for t_idx, (u, v, w) in enumerate(graph.triangles):
        # Oriented boundary: d2(u, v, w) = (v, w) - (u, w) + (u, v)
        b2[edge_to_idx[(u, v)], t_idx] = 1.0
        b2[edge_to_idx[(u, w)], t_idx] = -1.0
        b2[edge_to_idx[(v, w)], t_idx] = 1.0

    b1_b2 = b1 @ b2 if n_t > 0 else np.zeros((n_v, 0), dtype=np.float64)
    chain_norm = float(np.max(np.abs(b1_b2))) if b1_b2.size > 0 else 0.0

    l0 = b1 @ b1.T
    l1_down = b1.T @ b1
    l1_up = b2 @ b2.T if n_t > 0 else np.zeros((n_e, n_e), dtype=np.float64)
    l1 = l1_down + l1_up

    evals_l0, evecs_l0 = np.linalg.eigh(l0) if n_v > 0 else (np.array([]), np.zeros((0, 0)))
    evals_l1, evecs_l1 = np.linalg.eigh(l1) if n_e > 0 else (np.array([]), np.zeros((0, 0)))

    tol = 1e-10
    beta_0 = int(np.sum(np.abs(evals_l0) < tol))
    beta_1 = int(np.sum(np.abs(evals_l1) < tol))
    spectral_gap_l0 = float(evals_l0[1]) if n_v >= 2 else 0.0
    min_eig_l1 = float(np.min(evals_l1)) if n_e > 0 else 0.0

    # Spectral Inverse Participation Ratio (IPR = sum_i |v_i|^4)
    ipr_l0 = np.sum(evecs_l0 ** 4, axis=0) if n_v > 0 else np.array([])
    ipr_l1 = np.sum(evecs_l1 ** 4, axis=0) if n_e > 0 else np.array([])

    return {
        "B1": b1,
        "B2": b2,
        "L0": l0,
        "L1_down": l1_down,
        "L1_up": l1_up,
        "L1": l1,
        "b1_b2_max_abs": chain_norm,
        "evals_L0": evals_l0,
        "evals_L1": evals_l1,
        "beta_0": beta_0,
        "beta_1": beta_1,
        "spectral_gap_L0": spectral_gap_l0,
        "min_eig_L1": min_eig_l1,
        "l1_is_psd": bool(min_eig_l1 >= -1e-12),
        "ipr_L0_mean": float(np.mean(ipr_l0)) if ipr_l0.size > 0 else 0.0,
        "ipr_L0_max": float(np.max(ipr_l0)) if ipr_l0.size > 0 else 0.0,
        "ipr_L0_fiedler": float(ipr_l0[1]) if ipr_l0.size >= 2 else 0.0,
        "ipr_L1_mean": float(np.mean(ipr_l1)) if ipr_l1.size > 0 else 0.0,
        "ipr_L1_max": float(np.max(ipr_l1)) if ipr_l1.size > 0 else 0.0,
    }


def maslov_sneppen_rewire(
    graph: TwoSectionGraph,
    rng: np.random.Generator,
    swaps_per_edge: int = 10,
) -> TwoSectionGraph:
    """Perform Maslov-Sneppen (2002) degree-preserving edge-swap rewiring.

    Preserves the exact per-node degree vector while prohibiting self-loops
    and parallel edges.
    """
    edge_list = list(graph.edges)
    edge_set = set(edge_list)
    m = len(edge_list)
    if m < 2:
        return graph

    n_attempts = max(1, swaps_per_edge * m)
    for _ in range(n_attempts):
        idx1 = int(rng.integers(0, m))
        idx2 = int(rng.integers(0, m - 1))
        if idx2 >= idx1:
            idx2 += 1

        u, v = edge_list[idx1]
        x, y = edge_list[idx2]
        if u == x or u == y or v == x or v == y:
            continue

        # Randomly choose one of the two cross-wiring orientations
        if int(rng.integers(0, 2)) == 0:
            e1 = (u, y) if u < y else (y, u)
            e2 = (x, v) if x < v else (v, x)
        else:
            e1 = (u, x) if u < x else (x, u)
            e2 = (v, y) if v < y else (y, v)

        if e1 == e2 or (e1 in edge_set) or (e2 in edge_set):
            continue

        old1 = edge_list[idx1]
        old2 = edge_list[idx2]
        edge_set.remove(old1)
        edge_set.remove(old2)
        edge_set.add(e1)
        edge_set.add(e2)
        edge_list[idx1] = e1
        edge_list[idx2] = e2

    # Map back to original node labels so TwoSectionGraph preserves node IDs
    labeled_edges = [(graph.nodes[u], graph.nodes[v]) for (u, v) in edge_list]
    return hyperedges_to_two_section(labeled_edges, explicit_nodes=graph.nodes)


def maslov_sneppen_null_test(
    graph: TwoSectionGraph,
    n_draws: int = 200,
    seed: int = 42,
    swaps_per_edge: int = 10,
    alpha: float = 0.5,
) -> Dict[str, Any]:
    """Compare observed curvature & triangle statistics against ``n_draws``
    Maslov-Sneppen degree-preserving null graphs.

    Empirical right-tail p-value follows the exact Phipson-Smyth formula:
    ``p = (1 + #{null >= obs}) / (n_draws + 1)``.
    """
    obs_deg = graph.degrees()
    obs_or = compute_ollivier_ricci(graph, alpha=alpha)
    obs_bf = compute_balanced_forman(graph)
    obs_af = compute_augmented_forman(graph)

    obs_mean_or = float(np.mean(list(obs_or.values()))) if obs_or else 0.0
    obs_mean_bf = float(np.mean(list(obs_bf.values()))) if obs_bf else 0.0
    obs_mean_af = float(np.mean(list(obs_af.values()))) if obs_af else 0.0
    obs_triangles = int(graph.n_triangles)

    rng = np.random.default_rng(seed)
    null_mean_or = np.zeros(n_draws, dtype=np.float64)
    null_mean_bf = np.zeros(n_draws, dtype=np.float64)
    null_mean_af = np.zeros(n_draws, dtype=np.float64)
    null_triangles = np.zeros(n_draws, dtype=np.int64)
    max_deg_diff = 0

    for draw_idx in range(n_draws):
        rewired = maslov_sneppen_rewire(graph, rng=rng, swaps_per_edge=swaps_per_edge)
        deg_diff = int(np.max(np.abs(rewired.degrees() - obs_deg))) if graph.n_nodes > 0 else 0
        if deg_diff > max_deg_diff:
            max_deg_diff = deg_diff

        r_or = compute_ollivier_ricci(rewired, alpha=alpha)
        r_bf = compute_balanced_forman(rewired)
        r_af = compute_augmented_forman(rewired)

        null_mean_or[draw_idx] = float(np.mean(list(r_or.values()))) if r_or else 0.0
        null_mean_bf[draw_idx] = float(np.mean(list(r_bf.values()))) if r_bf else 0.0
        null_mean_af[draw_idx] = float(np.mean(list(r_af.values()))) if r_af else 0.0
        null_triangles[draw_idx] = int(rewired.n_triangles)

    def _emp_p(null_vals: np.ndarray, obs_val: float) -> Tuple[int, float]:
        k = int(np.sum(null_vals >= obs_val - 1e-12))
        return k, float((1 + k) / (n_draws + 1))

    k_or, p_or = _emp_p(null_mean_or, obs_mean_or)
    k_bf, p_bf = _emp_p(null_mean_bf, obs_mean_bf)
    k_af, p_af = _emp_p(null_mean_af, obs_mean_af)
    k_tri, p_tri = _emp_p(null_triangles.astype(np.float64), float(obs_triangles))

    return {
        "n_draws": n_draws,
        "seed": seed,
        "swaps_per_edge": swaps_per_edge,
        "max_degree_sequence_diff": max_deg_diff,
        "observed": {
            "mean_ollivier_ricci": obs_mean_or,
            "mean_balanced_forman": obs_mean_bf,
            "mean_augmented_forman": obs_mean_af,
            "n_triangles": obs_triangles,
        },
        "null_mean": {
            "mean_ollivier_ricci": float(np.mean(null_mean_or)),
            "mean_balanced_forman": float(np.mean(null_mean_bf)),
            "mean_augmented_forman": float(np.mean(null_mean_af)),
            "n_triangles": float(np.mean(null_triangles)),
        },
        "exceedance_counts": {
            "ollivier_ricci": k_or,
            "balanced_forman": k_bf,
            "augmented_forman": k_af,
            "triangles": k_tri,
        },
        "empirical_p_right": {
            "ollivier_ricci": p_or,
            "balanced_forman": p_bf,
            "augmented_forman": p_af,
            "triangles": p_tri,
        },
        "min_attainable_p": float(1.0 / (n_draws + 1)),
    }


def analyze_hypergraph(
    hyperedges: Sequence[Hyperedge],
    alpha: float = 0.5,
    run_null: bool = False,
    n_draws: int = 200,
    seed: int = 42,
) -> Dict[str, Any]:
    """Compute the full Ricci + Hodge + Spectral IPR observable suite on a hypergraph."""
    graph = hyperedges_to_two_section(hyperedges)
    or_curv = compute_ollivier_ricci(graph, alpha=alpha)
    bf_curv = compute_balanced_forman(graph)
    af_curv = compute_augmented_forman(graph)
    hodge = compute_hodge_operators(graph)

    result: Dict[str, Any] = {
        "n_nodes": graph.n_nodes,
        "n_edges": graph.n_edges,
        "n_triangles": graph.n_triangles,
        "ollivier_ricci_mean": float(np.mean(list(or_curv.values()))) if or_curv else 0.0,
        "ollivier_ricci_min": float(np.min(list(or_curv.values()))) if or_curv else 0.0,
        "ollivier_ricci_max": float(np.max(list(or_curv.values()))) if or_curv else 0.0,
        "balanced_forman_mean": float(np.mean(list(bf_curv.values()))) if bf_curv else 0.0,
        "balanced_forman_min": float(np.min(list(bf_curv.values()))) if bf_curv else 0.0,
        "balanced_forman_max": float(np.max(list(bf_curv.values()))) if bf_curv else 0.0,
        "augmented_forman_mean": float(np.mean(list(af_curv.values()))) if af_curv else 0.0,
        "augmented_forman_min": int(np.min(list(af_curv.values()))) if af_curv else 0,
        "augmented_forman_max": int(np.max(list(af_curv.values()))) if af_curv else 0,
        "b1_b2_max_abs": hodge["b1_b2_max_abs"],
        "beta_0": hodge["beta_0"],
        "beta_1": hodge["beta_1"],
        "spectral_gap_L0": hodge["spectral_gap_L0"],
        "min_eig_L1": hodge["min_eig_L1"],
        "l1_is_psd": hodge["l1_is_psd"],
        "ipr_L0_mean": hodge["ipr_L0_mean"],
        "ipr_L0_max": hodge["ipr_L0_max"],
        "ipr_L0_fiedler": hodge["ipr_L0_fiedler"],
        "ipr_L1_mean": hodge["ipr_L1_mean"],
        "ipr_L1_max": hodge["ipr_L1_max"],
    }
    if run_null:
        result["maslov_sneppen_null"] = maslov_sneppen_null_test(
            graph, n_draws=n_draws, seed=seed, alpha=alpha
        )
    return result


def run_selftest() -> Dict[str, Any]:
    """Execute the 5-gate deterministic self-test suite."""
    # Gate 1: K4 seed hypergraph (single 4-ary hyperedge (0, 1, 2, 3))
    k4_hyperedges: List[Hyperedge] = [(0, 1, 2, 3)]
    k4_graph = hyperedges_to_two_section(k4_hyperedges)
    k4_or_pot = compute_ollivier_ricci(k4_graph, alpha=0.5, force_scipy_lp=False)
    k4_or_lp = compute_ollivier_ricci(k4_graph, alpha=0.5, force_scipy_lp=True)
    k4_bf = compute_balanced_forman(k4_graph)
    k4_af = compute_augmented_forman(k4_graph)
    k4_hodge = compute_hodge_operators(k4_graph)

    pot_vs_lp_max_diff = max(
        abs(k4_or_pot[e] - k4_or_lp[e]) for e in k4_graph.edges
    )
    assert pot_vs_lp_max_diff < 1e-12, f"POT vs SciPy LP mismatch: {pot_vs_lp_max_diff}"
    assert k4_graph.n_nodes == 4 and k4_graph.n_edges == 6 and k4_graph.n_triangles == 4
    for e in k4_graph.edges:
        assert abs(k4_or_pot[e] - (2.0 / 3.0)) < 1e-12, f"K4 OR expected 2/3, got {k4_or_pot[e]}"
        assert abs(k4_bf[e] - (4.0 / 3.0)) < 1e-12, f"K4 BF expected 4/3, got {k4_bf[e]}"
        assert k4_af[e] == 4, f"K4 AF expected 4, got {k4_af[e]}"
    assert abs(k4_hodge["spectral_gap_L0"] - 4.0) < 1e-12
    assert k4_hodge["beta_0"] == 1 and k4_hodge["beta_1"] == 0
    assert k4_hodge["b1_b2_max_abs"] == 0.0
    assert k4_hodge["l1_is_psd"]

    # Gate 2: 2-cluster bridge hypergraph (two 5-cliques joined by bridge (4, 5))
    cluster_a: Hyperedge = (0, 1, 2, 3, 4)
    cluster_b: Hyperedge = (5, 6, 7, 8, 9)
    bridge_edge: Hyperedge = (4, 5)
    bridge_hyperedges: List[Hyperedge] = [cluster_a, cluster_b, bridge_edge]
    bridge_graph = hyperedges_to_two_section(bridge_hyperedges)
    b_or = compute_ollivier_ricci(bridge_graph, alpha=0.5)
    b_bf = compute_balanced_forman(bridge_graph)
    b_af = compute_augmented_forman(bridge_graph)
    b_hodge = compute_hodge_operators(bridge_graph)

    bridge_key = (4, 5)
    intra_keys = [e for e in bridge_graph.edges if e != bridge_key]
    bridge_or_val = b_or[bridge_key]
    bridge_bf_val = b_bf[bridge_key]
    bridge_af_val = b_af[bridge_key]
    min_intra_or = min(b_or[e] for e in intra_keys)
    min_intra_bf = min(b_bf[e] for e in intra_keys)
    min_intra_af = min(b_af[e] for e in intra_keys)

    assert bridge_or_val < -0.5, f"Expected negative bridge OR, got {bridge_or_val}"
    assert bridge_bf_val < -1.0, f"Expected negative bridge BF, got {bridge_bf_val}"
    assert bridge_af_val < 0, f"Expected negative bridge AF, got {bridge_af_val}"
    assert min_intra_or > 0.0, f"Expected positive intra-cluster OR, got {min_intra_or}"
    assert min_intra_bf > 0.0, f"Expected positive intra-cluster BF, got {min_intra_bf}"
    assert min_intra_af > 0, f"Expected positive intra-cluster AF, got {min_intra_af}"

    # Gate 3: Exact chain complex identity ||B1 @ B2|| == 0.0 and PSD L1
    assert b_hodge["b1_b2_max_abs"] == 0.0, f"B1@B2 nonzero: {b_hodge['b1_b2_max_abs']}"
    assert b_hodge["l1_is_psd"], f"L1 not PSD: min_eig={b_hodge['min_eig_L1']}"

    # Gate 4: Maslov-Sneppen 200-draw degree-preserving null test
    null_res_1 = maslov_sneppen_null_test(
        bridge_graph, n_draws=200, seed=2026, swaps_per_edge=10, alpha=0.5
    )
    assert null_res_1["max_degree_sequence_diff"] == 0, "Degree sequence not preserved!"
    expected_p_or = (1 + null_res_1["exceedance_counts"]["ollivier_ricci"]) / 201.0
    assert abs(null_res_1["empirical_p_right"]["ollivier_ricci"] - expected_p_or) == 0.0
    assert abs(null_res_1["min_attainable_p"] - (1.0 / 201.0)) < 1e-15
    assert null_res_1["empirical_p_right"]["ollivier_ricci"] < 0.05, (
        f"Structured 2-cluster graph should exceed degree-matched null: "
        f"p={null_res_1['empirical_p_right']['ollivier_ricci']}"
    )

    # Gate 5: End-to-end determinism (max |delta| == 0.0 across repeated runs)
    rep1 = analyze_hypergraph(bridge_hyperedges, alpha=0.5, run_null=True, n_draws=200, seed=2026)
    rep2 = analyze_hypergraph(bridge_hyperedges, alpha=0.5, run_null=True, n_draws=200, seed=2026)

    def _max_abs_diff(a: Any, b: Any) -> float:
        if isinstance(a, dict):
            return max((_max_abs_diff(a[k], b[k]) for k in a), default=0.0)
        if isinstance(a, (int, float)) and not isinstance(a, bool):
            return abs(float(a) - float(b))
        assert a == b
        return 0.0

    determinism_max_delta = _max_abs_diff(rep1, rep2)
    assert determinism_max_delta == 0.0, f"Non-deterministic output: max |delta|={determinism_max_delta}"

    summary = {
        "status": "PASS",
        "gate_1_k4_seed": {
            "ollivier_ricci": k4_or_pot[(0, 1)],
            "pot_vs_scipy_lp_max_diff": pot_vs_lp_max_diff,
            "balanced_forman": k4_bf[(0, 1)],
            "augmented_forman": k4_af[(0, 1)],
            "spectral_gap_L0": k4_hodge["spectral_gap_L0"],
            "beta_0": k4_hodge["beta_0"],
            "beta_1": k4_hodge["beta_1"],
        },
        "gate_2_bridge_contrast": {
            "bridge_ollivier_ricci": bridge_or_val,
            "min_intra_ollivier_ricci": min_intra_or,
            "bridge_balanced_forman": bridge_bf_val,
            "min_intra_balanced_forman": min_intra_bf,
            "bridge_augmented_forman": bridge_af_val,
            "min_intra_augmented_forman": min_intra_af,
        },
        "gate_3_hodge_chain_complex": {
            "k4_b1_b2_max_abs": k4_hodge["b1_b2_max_abs"],
            "bridge_b1_b2_max_abs": b_hodge["b1_b2_max_abs"],
            "bridge_min_eig_L1": b_hodge["min_eig_L1"],
            "bridge_l1_is_psd": b_hodge["l1_is_psd"],
            "bridge_ipr_L0_fiedler": b_hodge["ipr_L0_fiedler"],
            "bridge_ipr_L1_mean": b_hodge["ipr_L1_mean"],
        },
        "gate_4_maslov_sneppen_null": {
            "n_draws": null_res_1["n_draws"],
            "max_degree_sequence_diff": null_res_1["max_degree_sequence_diff"],
            "obs_mean_or": null_res_1["observed"]["mean_ollivier_ricci"],
            "null_mean_or": null_res_1["null_mean"]["mean_ollivier_ricci"],
            "p_or": null_res_1["empirical_p_right"]["ollivier_ricci"],
            "p_bf": null_res_1["empirical_p_right"]["balanced_forman"],
            "p_af": null_res_1["empirical_p_right"]["augmented_forman"],
            "p_triangles": null_res_1["empirical_p_right"]["triangles"],
        },
        "gate_5_determinism": {
            "max_abs_delta": determinism_max_delta,
        },
    }
    return summary


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Discrete Ricci curvature, 2-skeleton Hodge Laplacian, and Maslov-Sneppen null observable for hypergraph 2-sections."
    )
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="Run the 5-gate deterministic self-test suite and print JSON report.",
    )
    args = parser.parse_args(argv)

    if args.selftest:
        report = run_selftest()
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
