"""Build the desktop pet's 3D model from the handheld's print files.

    python -m scripts.build_pet_model

Each print file lies flat for the printer. This turns every piece the right way up, puts it where the 3D design has it, drops
what cannot be seen from outside, smooths the shading, and writes one small file. Run it again when the print files change.
"""
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
PIECES = ROOT / 'hardware' / 'print-files' / 'stl'
TARGET = ROOT / 'apps' / 'figgy-desktop' / 'renderer' / 'figgy-cube.bin'
CREASE = np.cos(np.radians(38))  # Faces that meet at a sharper angle keep their edge.
STEP = .005  # Millimetres to one unit of a stored position.
X, Y, Z = np.eye(3)

# In the design x is right, y is back and z is up, in millimetres. For each piece: the group that moves with it, its material,
# the design directions that the file's x and z point to, and the design's middle of the piece's bounding box.
PLACES = {
    '01-front-shell': ('body', 'shell', X, Y, (0, -.65, 34.5)),
    '02-back-cover': ('body', 'shell', X, -Y, (0, 34.5, 34.5)),
    '03-face-frame': ('body', 'shell', X, -Y, (0, -35.1, 32.5 + 2)),
    '20-front-plate': ('body', 'plate', X, -Y, (0, -34.4, 32.5)),
    '08-headphones': ('headphones', 'black', X, -Z, (0, 3 - .7, 39.65)),
    '09-speaker-grille': ('headphones', 'black', Y, -X, (38.5, 2.3, 34.5)),
    '10-ear-badge': ('headphones', 'black', -Y, -X, (-39.1, 2.3, 34.5)),
    '12-badge-fig': ('headphones', 'lime', -Z, -X, (-40.4, 2.3, 34.25)),
    '06-hang-loop': ('body', 'black', X, Y, (0, 5.4, 73.4)),
    '13-talk-button': ('button', 'lime', X, -Z, (0, -14.5, 64.35)),
    '15-foot-right': ('feet', 'black', -Y, -Z, (14.25, -2.9, 2)),
    '16-foot-left': ('feet', 'black', -Y, -Z, (-14.25, -2.9, 2)),
    '19-sprout': ('sprout', 'lime', X, Z, (2.6, -14.5, 73.95)),
    '11-top-hat': ('top hat', 'black', X, Z, (0, -14.5 - 2.2, 77.8)),
    '14-beanie': ('beanie', 'lime', -Z, -Y, (0, -16.75, 83.5)),
}


def read_stl(path):
    data = path.read_bytes()
    count = int.from_bytes(data[80:84], 'little')
    record = np.dtype([('normal', '<f4', 3), ('corners', '<f4', (3, 3)), ('rest', '<u2')])
    return np.frombuffer(data, record, count, 84)['corners'].astype('f8')


def place(corners, right, up, middle):
    """Turn a flat piece into the design's directions and centre it where the design has it."""
    turned = corners @ np.array([right, np.cross(up, right), up])
    points = turned.reshape(-1, 3)
    return turned + np.array(middle) - (points.min(0) + points.max(0)) / 2


def outside(corners):
    """Leave out the inside of the hollow body, which is a block with soft corners."""
    low, high, soft = np.array([-32, -35, 4]), np.array([32, 38, 65]), 7
    past = np.abs(corners - (low + high) / 2) - ((high - low) / 2 - soft)
    beyond = np.linalg.norm(np.maximum(past, 0), axis=2) + np.minimum(past.max(2), 0) - soft
    return corners[~(beyond < -1.7).all(1)]


def shade(corners):
    """One normal for each corner, smooth across soft edges and sharp at hard ones."""
    across = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    size = np.linalg.norm(across, axis=1)
    keep = size > 1e-9
    corners, across, size = corners[keep], across[keep], size[keep]
    faces = across / size[:, None]
    _, spot = np.unique(np.round(corners.reshape(-1, 3), 3), axis=0, return_inverse=True)
    order = np.argsort(spot.ravel(), kind='stable')
    owner = np.repeat(np.arange(len(faces)), 3)
    normals = np.zeros((len(owner), 3))
    for group in np.split(order, np.flatnonzero(np.diff(spot.ravel()[order])) + 1):
        near = faces[owner[group]]
        weight = (near @ near.T > CREASE) * size[owner[group]]
        normals[group] = weight @ near
    return corners, normals / np.linalg.norm(normals, axis=1, keepdims=True)


def pack(corners, normals):
    """Share equal corners, and store them as small whole numbers with y up and z toward the viewer."""
    turn = np.array([X, Z, -Y]).T
    points = np.round(corners.reshape(-1, 3) @ turn / STEP).astype('<i2')
    ways = np.round(normals @ turn * 127).astype('i1')
    rows, index = np.unique(np.hstack([points, ways]), axis=0, return_inverse=True)
    index = index.ravel().reshape(-1, 3)
    index = index[(index[:, 0] != index[:, 1]) & (index[:, 1] != index[:, 2]) & (index[:, 0] != index[:, 2])]
    return rows[:, :3].astype('<i2'), rows[:, 3:].astype('i1'), index.ravel().astype('<u4')


def build():
    parts, blob = [], b''

    def store(values):
        nonlocal blob
        start = len(blob)
        blob += values.tobytes()
        blob += b'\0' * (-len(blob) % 4)
        return [start, values.size]

    for name, (group, material, right, up, middle) in PLACES.items():
        [path] = PIECES.glob(name + '*.stl')
        corners = place(read_stl(path), right, up, middle)
        if material == 'shell':
            corners = outside(corners)
        points, ways, index = pack(*shade(corners))
        parts.append({'name': name, 'group': group, 'material': material, 'position': store(points), 'normal': store(ways),
                      'index': store(index)})
        low, high = corners.reshape(-1, 3).min(0), corners.reshape(-1, 3).max(0)
        print(f'{name:20} {len(index) // 3:6} faces  x {low[0]:6.1f} {high[0]:5.1f}  y {low[1]:6.1f} {high[1]:5.1f}  '
              f'z {low[2]:5.1f} {high[2]:5.1f}')
    head = json.dumps({'step': STEP, 'parts': parts}, separators=(',', ':')).encode()
    head += b' ' * (-len(head) % 4)
    TARGET.write_bytes(len(head).to_bytes(4, 'little') + head + blob)
    print(f'{TARGET.relative_to(ROOT)}: {TARGET.stat().st_size / 1024:.0f} KB')


if __name__ == '__main__':
    build()
