# Discrete Ricci Curvature & 2-Skeleton Hodge Observable (`hypergraph/discrete_ricci_observable.py`)

## Cross-Repository Bridge

This module implements deterministic discrete curvature, simplicial Hodge Laplacian, eigenvector localization, and degree-preserving null diagnostics on any hypergraph 2-section (clique expansion of `List[Tuple[int, ...]]`), bridging:

- **`SocrateAI-Wolfram-Hypergraph`**: discrete hypergraph rewrite states ($K_4$ seed pregeometry, multi-cluster topological bottlenecks, and emergent continuum metrics), and
- **`SocrateAI-Scientific-OrganonBiosymbolicum`**: multiscale biological graph/spatial-tissue curvature and simplicial Hodge observables.

All observables operate strictly on finite undirected 2-section simplicial 2-skeletons with deterministic vertex/edge/triangle canonicalization (`PYTHONHASHSEED=0`).

---

## Implemented Mathematical Definitions

Given a hypergraph $\mathcal{H} = (V, \mathcal{E})$, its 2-section simple graph $G = (V, E)$ connects all distinct pairs $\{u, v\} \subseteq e$ for $e \in \mathcal{E}$, with canonical 2-skeleton triangles $T = \{(u, v, w) : u < v < w,\; \{u,v\}, \{u,w\}, \{v,w\} \in E\}$.

### 1. Exact Wasserstein-1 Ollivier-Ricci Curvature (Ollivier, 2009)
For an edge $e = (u, v) \in E$ with lazy random walk parameter $\alpha \in [0, 1)$ (default $\alpha = 0.5$):
$$\mu_u^{\alpha}(x) = \begin{cases} \alpha & x = u, \\ \frac{1-\alpha}{\deg(u)} & x \in N(u), \\ 0 & \text{otherwise}, \end{cases} \qquad \kappa_{\mathrm{OR}}(u, v) = 1 - \frac{W_1(\mu_u^\alpha, \mu_v^\alpha)}{d_G(u, v)}.$$
$W_1$ is computed exactly via POT `ot.emd2` over all-pairs shortest-path distances, with an exact SciPy HiGHS linear-programming fallback (`scipy.optimize.linprog`).

### 2. Balanced Forman-Ricci Curvature (Topping et al., ICLR 2022)
For edge $(i, j) \in E$ with $\min(d_i, d_j) > 1$ ($\mathrm{Ric}_{\mathrm{BF}} = 0$ if $\min(d_i, d_j) = 1$):
$$\mathrm{Ric}_{\mathrm{BF}}(i, j) = \frac{2}{d_i} + \frac{2}{d_j} - 2 + 2\frac{\#_\Delta(i,j)}{\max(d_i, d_j)} + \frac{\#_\Delta(i,j)}{\min(d_i, d_j)} + \frac{\gamma_{\max}^{-1}}{\max(d_i, d_j)}\bigl(\#_\square^i(i,j) + \#_\square^j(i,j)\bigr),$$
where $\#_\Delta(i,j) = |N(i) \cap N(j)|$ is the number of triangles on $(i,j)$, $\#_\square^i, \#_\square^j$ count 4-cycle neighbors without diagonals to the opposite endpoint, and $\gamma_{\max}$ is the maximum 4-cycle multiplicity through a single intermediate neighbor (last term $0$ when $\#_\square^i + \#_\square^j = 0$).

### 3. 2-Complex Augmented Forman-Ricci Curvature (Sreejith et al., 2016; Samal et al., 2018)
For unweighted 2-complexes:
$$F_2(u, v) = 4 - d_u - d_v + 3\,\#_\Delta(u, v).$$

### 4. 2-Skeleton Hodge Laplacian & Spectral IPR Localization
With oriented incidence matrices $B_1 \in \{-1, 0, 1\}^{|V| \times |E|}$ and $B_2 \in \{-1, 0, 1\}^{|E| \times |T|}$:
$$B_1 B_2 = 0, \qquad L_0 = B_1 B_1^\top, \qquad L_1 = B_1^\top B_1 + B_2 B_2^\top \succeq 0.$$
Harmonic dimensions give $\beta_0 = \dim\ker(L_0)$ and $\beta_1 = \dim\ker(L_1)$. For normalized eigenvectors $v_k$ of $L_0$ or $L_1$, the Inverse Participation Ratio is $\mathrm{IPR}(v_k) = \sum_i |v_{k,i}|^4 \in [1/N, 1]$.

### 5. Maslov–Sneppen Degree-Preserving Rewiring Null (`200` Draws)
Preserves the exact per-node degree vector (`max |deg_null - deg_obs| == 0`) via simple-graph edge swaps (no self-loops or multi-edges). Empirical right-tail p-values follow the exact permutation estimator:
$$p = \frac{1 + \#\{\text{null} \ge \text{obs}\}}{B + 1} = \frac{1 + k}{201} \quad (B = 200).$$

---

## Reproduction

```bash
PYTHONHASHSEED=0 python -B -P hypergraph/discrete_ricci_observable.py --selftest
```

The `--selftest` suite verifies:
1. **$K_4$ seed hypergraph**: exact $\kappa_{\mathrm{OR}} = 2/3$ (POT vs SciPy LP agreement `< 1e-12`), $\mathrm{Ric}_{\mathrm{BF}} = 4/3$, $F_2 = +4$, $L_0$ spectral gap $= 4.0$, $\beta_0 = 1$, $\beta_1 = 0$.
2. **2-cluster bridge hypergraph** ($K_5$–$K_5$ linked by bridge `(4, 5)`): strictly negative bridge curvature vs strictly positive intra-cluster curvature across all three Ricci definitions.
3. **Exact simplicial chain complex**: $\|B_1 B_2\|_\infty = 0.0$ and positive semidefinite $L_1$.
4. **Maslov–Sneppen 200-draw null**: exact degree-sequence preservation (`max_degree_sequence_diff == 0`) and exact `p = (1 + k) / 201`.
5. **End-to-end determinism**: `max |delta| == 0.0` across repeated runs.

---

## References

- Ollivier, Y. (2009). Ricci curvature of Markov chains on metric spaces. *Journal of Functional Analysis*, 256(3), 810–864.
- Sreejith, R. P., Mohanraj, K., Jost, J., Saucan, E., & Samal, A. (2016). Forman curvature for complex networks. *Journal of Statistical Mechanics: Theory and Experiment*, 2016(6), 063206.
- Samal, A., Sreejith, R. P., Gu, J., Liu, S., Saucan, E., & Jost, J. (2018). Comparative analysis of two discretizations of Ricci curvature for complex networks. *Scientific Reports*, 8, 8650.
- Topping, J., Di Giovanni, F., Chamberlain, B. P., Dong, X., & Bronstein, M. M. (2022). Understanding over-squashing and bottlenecks on graphs via curvature. *ICLR 2022*.
- Maslov, S., & Sneppen, K. (2002). Specificity and stability in topology of protein networks. *Science*, 296(5569), 910–913.
- Schaub, M. T., Benson, A. R., Horn, P., Lippner, G., & Jadbabaie, A. (2020). Random walks on simplicial complexes and the normalized Hodge 1-Laplacian. *SIAM Review*, 62(2), 353–391.
