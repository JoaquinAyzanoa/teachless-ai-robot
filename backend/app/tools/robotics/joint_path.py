"""Plan joint waypoints in the reference cell under the clearance predicate."""

import numpy as np


def interpolate(a, b, step):
    count = max(1, int(np.ceil(np.max(abs(b - a)) / step)))
    return [a + (b - a) * (i / count) for i in range(1, count + 1)]


def path_between(start, goal, valid, *, seed=42, budget=160):
    if not valid(start) or not valid(goal):
        return None

    def segment(a, b):
        return all(valid(point) for point in interpolate(a, b, .05))

    if segment(start, goal):
        return [goal]
    rng = np.random.default_rng(seed)
    trees = [[(start, -1)], [(goal, -1)]]
    low = np.maximum(np.minimum(start, goal) - .8, -2 * np.pi)
    high = np.minimum(np.maximum(start, goal) + .8, 2 * np.pi)

    def extend(tree, target):
        nearest = min(range(len(tree)), key=lambda index: np.linalg.norm(tree[index][0] - target))
        origin = tree[nearest][0]
        delta = target - origin
        length = np.linalg.norm(delta)
        next_point = target if length <= .25 else origin + delta * (.25 / length)
        if not segment(origin, next_point):
            return None
        tree.append((next_point, nearest))
        return len(tree) - 1

    def trace(tree, index):
        route = []
        while index >= 0:
            value, index = tree[index]
            route.append(value)
        return route

    for iteration in range(budget):
        index = iteration % 2
        a, b = trees[index], trees[1 - index]
        target = b[0][0] if iteration % 5 == 0 else rng.uniform(low, high)
        end = extend(a, target)
        if end is None:
            continue
        tip = a[end][0]
        for _ in range(24):
            link = extend(b, tip)
            if link is None:
                break
            if np.linalg.norm(b[link][0] - tip) < 1e-8:
                route = trace(a, end)[::-1] + trace(b, link)[1:]
                if index:
                    route.reverse()
                reduced = [route[0]]
                for i in range(1, len(route) - 1):
                    if not segment(reduced[-1], route[i + 1]):
                        reduced.append(route[i])
                return [*reduced[1:], goal]
    return None
