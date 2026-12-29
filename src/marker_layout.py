"""Keep loot symbols readable without changing their saved world positions."""

from math import hypot


def separate_chests(points, size, player, player_radius):
    # Resolve in screen space, before sorting by read/open status. The left
    # and right boxes of a pair must not swap places on opening one.
    items = [[i, p[1], p[2]] for i, p in enumerate(points) if p[3] in ("chest", "opened")]
    gap = 17 * size
    for _ in range(8):
        settled = True
        for n, a in enumerate(items):
            for b in items[:n]:
                dx, dy = a[1] - b[1], a[2] - b[2]
                distance = hypot(dx, dy)
                if distance >= gap - 0.01:
                    continue
                if not distance:
                    dx = 1
                move = (gap - distance) / (2 * (distance or 1))
                a[1] += dx * move
                a[2] += dy * move
                b[1] -= dx * move
                b[2] -= dy * move
                settled = False
            if player is not None:
                dx, dy = a[1] - player[0], a[2] - player[1]
                distance = hypot(dx, dy)
                clearance = player_radius + 8 * size
                if distance < clearance - 0.01:
                    if not distance:
                        dy = -1
                    a[1] = player[0] + dx * clearance / (distance or 1)
                    a[2] = player[1] + dy * clearance / (distance or 1)
                    settled = False
        if settled:
            break
    for i, x, y in items:
        row = points[i]
        points[i] = (row[0], x, y, *row[3:])
