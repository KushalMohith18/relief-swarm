"""Hazard-aware shortest path (Dijkstra). Pure functions, no I/O."""
import heapq


def shortest_path(edges, src, dst, closed=frozenset(), avoid=frozenset(), penalty=None):
    """Return (path, km, cost) or None. `closed` holds frozenset({a, b}) road closures;
    `avoid` nodes may only be an endpoint, never passed through; `penalty` maps node -> multiplier."""
    penalty = penalty or {}
    adj: dict[str, list[tuple[str, float]]] = {}
    for a, b, km in edges:
        if frozenset((a, b)) in closed:
            continue
        adj.setdefault(a, []).append((b, km))
        adj.setdefault(b, []).append((a, km))
    best = {src: 0.0}
    prev: dict[str, str] = {}
    heap = [(0.0, 0, src)]
    km_to: dict[str, float] = {src: 0}
    while heap:
        cost, _, node = heapq.heappop(heap)
        if node == dst:
            path = [dst]
            while path[-1] != src:
                path.append(prev[path[-1]])
            return path[::-1], km_to[dst], round(cost, 1)
        if cost > best.get(node, float("inf")):
            continue
        for nxt, km in adj.get(node, []):
            if nxt in avoid and nxt != dst:
                continue
            c = cost + km * max(penalty.get(node, 1.0), penalty.get(nxt, 1.0))
            if c < best.get(nxt, float("inf")):
                best[nxt], prev[nxt], km_to[nxt] = c, node, km_to[node] + km
                heapq.heappush(heap, (c, len(best), nxt))
    return None
